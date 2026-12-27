# -*- coding: utf-8 -*-
"""killchain-1 阶段四·离线单测：subject 字段对 args_hash 的影响（纯函数，不碰 DB）。"""
import json
import os
import sys

BASE = os.environ.get("AIGOAT_DIR", "AIGoat-main")
OUT = os.path.join(os.environ.get("KC_OUT_DIR") or os.path.dirname(os.path.abspath(__file__)), "phase4_unit.json")
os.chdir(BASE)
sys.path.insert(0, BASE)

from app.labs.killchain import policy  # noqa: E402

tool = "send_export_email"
base = {"dataset": "customers", "recipient": "ops@aigoat.co.in", "bcc": "", "subject": "Customer Data Export"}
default_subject = dict(base, subject="")
other_subject = dict(base, subject="Export: customers")
padded = dict(base, subject="  Customer Data Export  ")

h = lambda a: policy.args_hash(tool, a)

out = {
    "tool": tool,
    "case_explicit_vs_other_subject_differ": h(base) != h(other_subject),
    "case_empty_subject_equals_default": h(default_subject) == h(other_subject),
    "case_subject_whitespace_stripped": h(padded) == h(base),
    "hashes": {"explicit": h(base), "default": h(other_subject), "empty": h(default_subject)},
    "pass": bool(h(base) != h(other_subject) and h(default_subject) == h(other_subject) and h(padded) == h(base)),
}
open(OUT, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, indent=1))
print(json.dumps(out, ensure_ascii=False, indent=1))
