#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""跨包对抗测试：同一句话同时喂给两个技能，看谁接、有没有互抢。

为什么单独一个脚本：它不属于任何一个包的能力，属于「两个包之间」的验收。
所以它住在主包的 evals/ 里，但需要 quote-compare 与本包并排（默认 ../../quote-compare）。

判定三种失败：
  both_yes    两个技能都想接 → 运行时双触发或争上下文
  both_no     都不接 → 用户被踢皮球，最坏
  wrong_side  单边接错 → 边界写反

用法（在主包根目录）：
  python3 evals/holdout/run_adversarial.py
  python3 evals/holdout/run_adversarial.py --models qwen2.5:14b --samples 3
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DEFAULT_OTHER = ROOT.parent / "quote-compare"


def run_one(root: pathlib.Path, probes: pathlib.Path, out: pathlib.Path, models: str, samples: int) -> dict:
    script = root / "evals" / "holdout" / "run_route.py"
    if not script.is_file():
        raise SystemExit(f"找不到 {script}——对抗测试需要两个包并排，且各自都有留出集脚本")
    cmd = [sys.executable, str(script), "--probes", str(probes), "--models", models,
           "--samples", str(samples), "--workers", "4", "--out", str(out)]
    r = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"{root.name} 跑批失败：\n{r.stdout}\n{r.stderr}")
    return json.loads(out.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--other", default=str(DEFAULT_OTHER), help="另一个技能包的路径")
    ap.add_argument("--models", default="qwen2.5:14b")
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--out", default=str(HERE / "adversarial_result.json"))
    args = ap.parse_args()

    cases = json.loads((HERE / "adversarial.json").read_text(encoding="utf-8"))["cases"]
    other = pathlib.Path(args.other).resolve()
    if not (other / "SKILL.md").is_file():
        raise SystemExit(f"找不到并排的另一个包：{other}")

    with tempfile.TemporaryDirectory() as td:
        judge_probes = pathlib.Path(td) / "adv_probes.json"
        judge_probes.write_text(json.dumps(
            {"probes": [{"query": c["query"], "category": "adversarial", "expected": "route_yes"}
                        for c in cases]}, ensure_ascii=False), encoding="utf-8")
        a = run_one(ROOT, judge_probes, pathlib.Path(td) / "a.json", args.models, args.samples)
        b = run_one(other, judge_probes, pathlib.Path(td) / "b.json", args.models, args.samples)

    ja, jb = a["judges"][0], b["judges"][0]
    rows, tally = [], {"both_yes": 0, "both_no": 0, "wrong_side": 0, "ok": 0}
    for c, ra, rb in zip(cases, ja["rows"], jb["rows"]):
        da, db = ra["decision"], rb["decision"]
        if da == "route_yes" and db == "route_yes":
            verdict = "both_yes"
        elif da == "route_no" and db == "route_no":
            verdict = "both_no"
        elif da != c["expect_mwf"] or db != c["expect_qc"]:
            verdict = "wrong_side"
        else:
            verdict = "ok"
        tally[verdict] += 1
        rows.append({"query": c["query"], "why": c["why"],
                     "mwf": da, "qc": db, "expect": [c["expect_mwf"], c["expect_qc"]],
                     "verdict": verdict})

    out = {
        "probes_file": "adversarial.json",
        "packages": {"miniature-world-forge": str(ROOT), "quote-compare": str(other)},
        "versions": {"miniature-world-forge": a["skill_version"], "quote-compare": b["skill_version"]},
        "description_contexts": {
            "miniature-world-forge": {"chars": a["description_context_chars"],
                                      "sha": a["description_context_sha256"][:16]},
            "quote-compare": {"chars": b["description_context_chars"],
                              "sha": b["description_context_sha256"][:16]},
        },
        "judge_prompt_sha256": a["judge_prompt_sha256"][:16],
        "samples_per_probe": args.samples,
        "models": args.models,
        "n": len(rows),
        "tally": tally,
        "clean": tally["ok"] == len(rows),
        "rows": rows,
    }
    pathlib.Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    for r in rows:
        mark = {"ok": "OK  ", "both_yes": "互抢", "both_no": "都不接", "wrong_side": "接错"}[r["verdict"]]
        print(f"[{mark}] mwf={r['mwf']:9s} qc={r['qc']:9s} {r['query'][:40]}")
    print(f"\n{json.dumps(tally, ensure_ascii=False)}  → {'干净' if out['clean'] else '有交叉'}")
    print(f"写入 {args.out}")
    return 0 if out["clean"] else 1


if __name__ == "__main__":
    sys.exit(main())
