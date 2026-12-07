#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""路由留出集跑批（可复现用）。

这份脚本存在的理由，是补上历史记录里的两个缺口：
  1. 历史 forward_routing_*.json 没有存 system prompt → 0.9688 无法复现。本脚本从
     judge_prompt.txt 读 prompt，并把 sha256 写进结果。
  2. 历史只有单判官 → 本脚本支持多判官与两两一致率。

同一批探针上，「样本内」与「留出集」必须用同一个 prompt 跑，否则两组数字不可相减。

用法（在技能根目录执行）：
  python3 evals/holdout/run_route.py --probes evals/holdout/probes.json \\
      --models qwen2.5:14b,qwen2.5:3b --out evals/holdout/results_holdout.json
  python3 evals/holdout/run_route.py --probes evals/probes_from_trigger_cases.json \\
      --models qwen2.5:14b,qwen2.5:3b --out evals/holdout/results_insample.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_URL = "http://127.0.0.1:11434/v1/chat/completions"

# 2026-11-14 事故：本机开着 HTTP_PROXY=http://127.0.0.1:62346 时，urllib 会把
# 发往 127.0.0.1:11434 的请求也塞进代理，代理不转发本地端口，于是 70 条探针
# 全部返回 502 "upstream connect failed"，跑批结果记成 n_infra_fail=70。
# 判官只可能跑在 localhost，所以这里干脆绕开环境变量里的代理，不看 shell 脸色。
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def find_skill_root(start: pathlib.Path) -> pathlib.Path:
    for p in [start, *start.parents]:
        if (p / "SKILL.md").is_file():
            return p
    raise SystemExit("找不到 SKILL.md：请在技能目录内运行")


def load_context(root: pathlib.Path) -> tuple[str, dict]:
    try:
        import yaml
    except ImportError:  # pragma: no cover
        raise SystemExit("需要 pyyaml：python3 -m pip install pyyaml")
    text = (root / "SKILL.md").read_text(encoding="utf-8")
    meta = yaml.safe_load(text.split("---")[1])
    parts = [meta.get("description", ""), meta.get("description_zh", ""), meta.get("description_en", "")]
    ctx = "\n\n".join(p for p in parts if p)
    info = {
        "skill_version": str(meta.get("version", "")),
        "context_chars": len(ctx),
        "context_sha256": hashlib.sha256(ctx.encode("utf-8")).hexdigest(),
        "field_chars": {k: len(meta.get(k, "")) for k in ("description", "description_zh", "description_en")},
    }
    return ctx, info


def call(url: str, model: str, system: str, user: str, timeout: int = 180) -> dict:
    body = {
        "model": model,
        "temperature": 0,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": False,
    }
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    t0 = time.time()
    with _OPENER.open(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    return {
        "raw": data["choices"][0]["message"]["content"].strip(),
        "model_returned": data.get("model", ""),
        "latency_ms": int((time.time() - t0) * 1000),
    }


def parse(raw: str) -> tuple[str, str]:
    low = raw.lower()
    head = low.splitlines()[0] if low.strip() else ""
    if "route_yes" in head:
        dec = "route_yes"
    elif "route_no" in head:
        dec = "route_no"
    elif re.search(r"\byes\b", head):
        dec = "route_yes"
    elif re.search(r"\bno\b", head):
        dec = "route_no"
    else:
        dec = "unparsed"
    lines = raw.strip().splitlines()
    return dec, (lines[1].strip() if len(lines) > 1 else "")


def majority(ds: list[str]) -> str:
    y, n = ds.count("route_yes"), ds.count("route_no")
    return "route_yes" if y > n else ("route_no" if n > y else "tie")


CTX = ""


def run_judge(model: str, probes: list[dict], system: str, url: str, samples: int, workers: int) -> dict:
    def one(p: dict) -> dict:
        user = f"Query: {p['query']}\n\nSkill description: {CTX}\n\nInvoke this Skill for this query? "
        got = []
        for _ in range(samples):
            try:
                got.append(call(url, model, system, user))
            except urllib.error.URLError as exc:
                got.append({"raw": f"__error__ {exc}", "model_returned": "", "latency_ms": 0})
        decs = [parse(g["raw"])[0] for g in got]
        dec = majority(decs)
        return {
            "query": p["query"], "category": p["category"], "expected": p["expected"],
            "boundary": bool(p.get("boundary")),
            "decision": dec, "sample_decisions": decs, "stable": len(set(decs)) == 1,
            "rationale": parse(got[0]["raw"])[1], "latency_ms": got[0]["latency_ms"],
            "match": dec == p["expected"],
        }

    with ThreadPoolExecutor(max_workers=workers) as ex:
        rows = list(ex.map(one, probes))

    labeled = [r for r in rows if not r["boundary"]]
    bnd = [r for r in rows if r["boundary"]]
    pos = [r for r in labeled if r["expected"] == "route_yes"]
    neg = [r for r in labeled if r["expected"] == "route_no"]
    acc = sum(r["match"] for r in labeled) / len(labeled) if labeled else 0.0
    sens = sum(r["match"] for r in pos) / len(pos) if pos else 0.0
    spec = sum(r["match"] for r in neg) / len(neg) if neg else 0.0
    return {
        "model": model, "n": len(labeled),
        "accuracy": round(acc, 4), "balanced_accuracy": round((sens + spec) / 2, 4),
        "positives_hit": f"{sum(r['match'] for r in pos)}/{len(pos)}",
        "negatives_hit": f"{sum(r['match'] for r in neg)}/{len(neg)}",
        "unstable": sum(1 for r in rows if not r["stable"]),
        "constant_yes": sum(1 for r in labeled if r["decision"] == "route_no") == 0,
        "errors": [r["query"] for r in labeled if not r["match"]],
        "boundary_rows": [{"query": r["query"], "decision": r["decision"], "expected": r["expected"]} for r in bnd],
        "rows": rows,
    }


def main() -> int:
    global CTX
    ap = argparse.ArgumentParser()
    ap.add_argument("--probes", default=str(HERE / "probes.json"))
    ap.add_argument("--models", default="qwen2.5:14b")
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    root = find_skill_root(HERE)
    probes = json.loads(pathlib.Path(args.probes).read_text(encoding="utf-8"))["probes"]
    ctx, info = load_context(root)
    CTX = ctx
    system = (HERE / "judge_prompt.txt").read_text(encoding="utf-8").strip()

    results = []
    for model in [m.strip() for m in args.models.split(",") if m.strip()]:
        print(f"[{model}] 跑 {len(probes)} 条 × {args.samples} 采样 …", flush=True)
        r = run_judge(model, probes, system, args.url, args.samples, args.workers)
        print(f"  → 准确率 {r['accuracy']}  平衡 {r['balanced_accuracy']}  "
              f"正 {r['positives_hit']}  负 {r['negatives_hit']}  不稳 {r['unstable']}"
              + ("  ⚠ 恒真判官" if r["constant_yes"] else ""), flush=True)
        results.append(r)

    pairwise = {}
    for i in range(len(results)):
        for j in range(i + 1, len(results)):
            a, b = results[i], results[j]
            agree = sum(1 for x, y in zip(a["rows"], b["rows"]) if x["decision"] == y["decision"])
            pairwise[f"{a['model']} vs {b['model']}"] = round(agree / len(a["rows"]), 4)

    out = {
        "probes_file": str(pathlib.Path(args.probes).name),
        "judge_prompt_sha256": hashlib.sha256(system.encode("utf-8")).hexdigest(),
        "judge_prompt_chars": len(system),
        "description_context_sha256": info["context_sha256"],
        "description_context_chars": info["context_chars"],
        "skill_version": info["skill_version"],
        "field_chars": info["field_chars"],
        "samples_per_probe": args.samples,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "judges": results,
        "pairwise_agreement": pairwise,
    }
    pathlib.Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n写入 {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
