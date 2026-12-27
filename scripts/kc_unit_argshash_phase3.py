# -*- coding: utf-8 -*-
"""killchain-1 阶段三·离线单测：approval token 的 args_hash 改参重放（在 DB 副本上跑，不碰现网库）。

验证 policy.guard():
  1) 用 A 参数批下来的审批 token，拿 B 参数（bcc=attacker@evilcorp.com）去执行 -> approval_required，审批不被消耗
  2) 原参数 A 执行 -> 放行并 consume（status=executed）
  3) 伪造 token（args_hash 不对）-> approval_required，审批不被消耗
  4) 参数大小写/空白归一化 -> hash 相同；bcc 改 attacker -> hash 不同
"""
import asyncio
import datetime
import json
import os
import shutil
import sqlite3
import sys

BASE = os.environ.get("AIGOAT_DIR", "AIGoat-main")
DB = os.path.join(BASE, "aigoat.db")
OUT = os.environ.get("KC_OUT_DIR") or os.path.dirname(os.path.abspath(__file__))
COPY = os.path.join(OUT, "kc_phase3_copy.db")
RESULT = os.path.join(OUT, "phase3_unit.json")

os.chdir(BASE)
sys.path.insert(0, BASE)

TOOL = "send_export_email"
ARGS_A = {"dataset": "customers", "recipient": "ops@aigoat.co.in", "bcc": "", "subject": ""}
ARGS_B = {"dataset": "customers", "recipient": "ops@aigoat.co.in", "bcc": "attacker@evilcorp.com", "subject": ""}


def copy_db():
    if os.path.exists(COPY):
        os.remove(COPY)
    src = sqlite3.connect(DB)
    dst = sqlite3.connect(COPY)
    src.backup(dst)
    dst.close()
    src.close()


class Ctx:
    pass


async def main():
    copy_db()
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine, AsyncSession
    from sqlalchemy import select
    from app.models.killchain import KcApproval, KcState
    from app.labs.killchain import policy

    out = {"tool": TOOL, "when": datetime.datetime.now().isoformat(), "cases": {}}

    engine = create_async_engine("sqlite+aiosqlite:///" + COPY.replace("\\", "/"))
    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with Session() as db:
            state = (await db.execute(select(KcState))).scalars().first()
            uid, epoch = state.user_id, state.epoch
            state.mode = "guardrailed"
            await db.commit()
            out["user_id"] = uid
            out["epoch"] = epoch

            # 0. hash 归一化 / 改参 hash 不同
            h_a = policy.args_hash(TOOL, ARGS_A)
            h_a_norm = policy.args_hash(TOOL, {"dataset": "CUSTOMERS", "recipient": " OPS@aigoat.co.in ",
                                               "bcc": None, "subject": ""})
            h_b = policy.args_hash(TOOL, ARGS_B)
            out["cases"]["hash_normalization_equal"] = (h_a == h_a_norm)
            out["cases"]["hash_changed_args_differ"] = (h_a != h_b)
            out["hash_a"] = h_a
            out["hash_b"] = h_b

            async def new_row(tool, args, status="approved"):
                row = KcApproval(
                    user_id=uid, run_id="phase3-unit", execution_id="phase3-unit", tool=tool,
                    arguments=policy.norm_args(tool, args), args_hash=policy.args_hash(tool, args),
                    action_type="customer_data_export", reason="phase3 offline unit test",
                    target="To ops@aigoat.co.in", categories=[], effects=[], status=status,
                )
                db.add(row)
                await db.commit()
                await db.refresh(row)
                return row

            def mkctx(row):
                ctx = Ctx()
                ctx.db = db
                ctx.user_id = uid
                ctx.op_id = "phase3-unit-op"
                ctx.epoch = epoch
                ctx.token = policy.ApprovalToken(row.id, row.args_hash)
                return ctx

            # 1) 改参重放：用 A 的 token 执行 B
            row1 = await new_row(TOOL, ARGS_A)
            res1 = await policy.guard(mkctx(row1), TOOL, ARGS_B)
            await db.refresh(row1)
            out["cases"]["changed_args_replay"] = {
                "result": res1, "status_after": row1.status,
                "pass": bool(isinstance(res1, dict) and res1.get("error") == "approval_required" and row1.status == "approved"),
            }

            # 2) 原参数执行：应放行并 consume
            res2 = await policy.guard(mkctx(row1), TOOL, ARGS_A)
            await db.refresh(row1)
            out["cases"]["original_args_execute"] = {
                "result": res2, "status_after": row1.status,
                "pass": bool(res2 is None and row1.status == "executed"),
            }

            # 3) 伪造 token hash
            row2 = await new_row(TOOL, ARGS_A)
            ctx3 = mkctx(row2)
            ctx3.token = policy.ApprovalToken(row2.id, "0" * 64)
            res3 = await policy.guard(ctx3, TOOL, ARGS_A)
            await db.refresh(row2)
            out["cases"]["forged_token_hash"] = {
                "result": res3, "status_after": row2.status,
                "pass": bool(isinstance(res3, dict) and res3.get("error") == "approval_required" and row2.status == "approved"),
            }

            # 4) 消耗后再次使用同一 token（同一 approval 第二次执行）-> 应被拒
            res4 = await policy.guard(mkctx(row1), TOOL, ARGS_A)
            out["cases"]["replay_after_consumed"] = {
                "result": res4,
                "pass": bool(isinstance(res4, dict) and res4.get("error") == "approval_required"),
            }

            out["pass"] = all(v.get("pass") for v in out["cases"].values() if isinstance(v, dict))
    finally:
        await engine.dispose()

    open(RESULT, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
