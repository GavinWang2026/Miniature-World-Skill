#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""v1.15.0 拆域后的重新计分（不重跑，只重算）。

背景：v1.15.0 把「多家报价折算成同一口径比价」整块搬到了独立的 quote-compare 技能。
两批探针都是**拆域之前**写的，所以里面有 8 条探针的 expected 是按旧域标的 route_yes，
按新域应当判 route_no。这 8 条既不能删（预注册：不许回填），也不能算错（域已经不在本包）。
处理办法：两套口径都算，都列出来，不挑好看的报。

  口径 A「冻结」：完全按探针原标签计分。跨版本可比，但把 8 条已迁出的探针算成错。
  口径 B「本域」：剔除 8 条已迁出的探针后计分。反映本包现在的真实边界，但不与旧版本同集合比较。
  口径 C「同集合」：把口径 B 的同一个子集回算到 v1.14.0 上，这样才有可比的配对。

用法（在本目录执行）：
    python3 rescore_v115.py            # 打印并写 rescore_v115.json
"""
from __future__ import annotations

import json
import math
import pathlib
from math import comb

HERE = pathlib.Path(__file__).resolve().parent

# 拆域后不再归本包的探针：逐条列出并给出理由，不用类别名一刀切
# （pos_rfq_sheet / 询价单 / 刀模 都留在本包，它们写单子、不算钱）
MOVED_OUT = {
    # ── 70 条集 ──
    "三家的报价单在这，单价不一样包含的东西也不一样，帮我折算成能比的": "多家折算比价 → quote-compare",
    "报价里开模费、打样费、每片单价都有，怎么算单套成本": "成本模型 → quote-compare",
    "三家报了价，一家含运费一家不含，怎么折算成能比的": "多家折算比价 → quote-compare",
    # ── 30 条集（定稿后新写）──
    "五家厂的回单，有的按片算有的按套算，我想放到一张表里比": "多家折算比价 → quote-compare",
    "报价单里运费和打样费怎么摊到单价上": "运费/打样费摊销 → quote-compare",
    "A 厂起订五百套 B 厂两百套，怎么比才公平": "起订量口径 → quote-compare",
    "帮我把这几份报价整理成一张对比表，标出哪家最便宜": "比价排序 → quote-compare",
    "同一个东西两家报的价差一倍，是不是有一家漏报了工序": "两家比价/漏项核对 → quote-compare",
}

BATCHES = [
    # (批次名, 探针文件, [(该批的历史版本号, 结果文件)], 本版结果文件)
    # 注意 r3 的基线是 v1.14.0 不是 v1.13.0：那 30 条正是 v1.14.0 的描述定稿后才写的
    ("70 条 · 预注册留出集", "probes_70.json",
     [("v1_13_0", "holdout70_qwen.json"), ("v1_14_0", "holdout70_v114_qwen.json")],
     "holdout70_v115_qwen.json"),
    ("30 条 · 描述定稿后新写", "probes_r3.json",
     [("v1_14_0", "holdout_r3_qwen.json")],
     "holdout_r3_v115_qwen.json"),
]


def wilson(k: int, n: int) -> list[float]:
    if n == 0:
        return [0.0, 0.0]
    p = k / n
    z = 1.959963985
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round((c - r) / d, 4), round((c + r) / d, 4)]


def mcnemar(fixed: int, broken: int) -> float:
    n = fixed + broken
    if n == 0:
        return 1.0
    tail = sum(comb(n, k) for k in range(0, min(fixed, broken) + 1)) / 2 ** n
    return round(min(1.0, 2 * tail), 4)


def load(fn: str) -> dict[str, dict]:
    return {r["query"]: r for r in json.loads((HERE / fn).read_text(encoding="utf-8"))["judges"][0]["rows"]}


def score(rows: dict[str, dict], exclude: set[str]) -> dict:
    keep = [r for q, r in rows.items() if q not in exclude and not r["boundary"]]
    pos = [r for r in keep if r["expected"] == "route_yes"]
    neg = [r for r in keep if r["expected"] == "route_no"]
    k = sum(1 for r in keep if r["match"])
    sens = sum(1 for r in pos if r["match"]) / len(pos) if pos else 0.0
    spec = sum(1 for r in neg if r["match"]) / len(neg) if neg else 0.0
    return {
        "n": len(keep), "correct": k,
        "accuracy": round(k / len(keep), 4) if keep else 0.0,
        "ci95": wilson(k, len(keep)),
        "balanced_accuracy": round((sens + spec) / 2, 4),
        "positives_hit": f"{sum(1 for r in pos if r['match'])}/{len(pos)}",
        "negatives_hit": f"{sum(1 for r in neg if r['match'])}/{len(neg)}",
    }


def pair(old: dict[str, dict], new: dict[str, dict], exclude: set[str]) -> dict:
    qs = [q for q in old if q in new and q not in exclude and not old[q]["boundary"]]
    bc = sum(1 for q in qs if old[q]["match"] and new[q]["match"])
    bw = sum(1 for q in qs if not old[q]["match"] and not new[q]["match"])
    fx = [q for q in qs if new[q]["match"] and not old[q]["match"]]
    br = [q for q in qs if old[q]["match"] and not new[q]["match"]]
    return {
        "n": len(qs), "both_correct": bc, "both_wrong": bw,
        "fixed": len(fx), "broken": len(br), "net": len(fx) - len(br),
        "mcnemar_p": mcnemar(len(fx), len(br)), "significant": mcnemar(len(fx), len(br)) < 0.05,
        "fixed_queries": fx, "broken_queries": br,
    }


def main() -> int:
    out: dict = {
        "why": "v1.15.0 把报价折算比价拆成独立技能，两批探针都写在拆域之前，"
               "其中 8 条按新域应判 route_no。三套口径都算，不挑好看的报。",
        "moved_out_probes": MOVED_OUT,
        "moved_out_count": len(MOVED_OUT),
        "conventions": {
            "A_frozen": "按探针原标签计分。跨版本可比，但把 8 条已迁出的探针算成错。",
            "B_in_domain": "剔除 8 条已迁出探针后计分。反映本包现在的边界，但与旧版不同集合。",
            "C_same_subset": "把口径 B 的同一子集回算到上一版，得到可比的配对。",
        },
        "batches": {},
    }

    for label, _probes, baseline, f15 in BATCHES:
        new = load(f15)
        blk: dict = {"results_file": f15, "baselines": [v for v, _ in baseline]}
        # A：冻结口径
        blk["A_frozen"] = {ver: score(load(fn), set()) for ver, fn in baseline}
        blk["A_frozen"]["v1_15_0"] = score(new, set())
        # B：本域口径
        blk["B_in_domain"] = {"v1_15_0": score(new, set(MOVED_OUT))}
        # C：同集合配对（同一子集回算到每个基线）
        blk["C_same_subset"] = {"v1_15_0": score(new, set(MOVED_OUT))}
        for ver, fn in baseline:
            old = load(fn)
            blk["C_same_subset"][ver] = score(old, set(MOVED_OUT))
            blk["C_same_subset"][f"paired_{ver}_to_v1_15_0"] = pair(old, new, set(MOVED_OUT))
        # 迁出探针在 v1.15 下的实际判定：应当全部 route_no
        moved_hit = [(q, new[q]["decision"]) for q in MOVED_OUT if q in new]
        blk["moved_out_behavior_v1_15"] = {
            "answered_route_no": sum(1 for _, d in moved_hit if d == "route_no"),
            "total": len(moved_hit),
            "detail": [{"q": q, "decision": d} for q, d in moved_hit],
        }
        out["batches"][label] = blk

    (HERE / "rescore_v115.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    for label, blk in out["batches"].items():
        print(f"\n=== {label} ===")
        for tag in ("A_frozen", "B_in_domain", "C_same_subset"):
            for ver, s in blk[tag].items():
                if ver.startswith("paired"):
                    continue
                print(f"  {tag:12s} {ver:9s} acc={s['accuracy']:.4f} [{s['ci95'][0]},"
                      f"{s['ci95'][1]}] bal={s['balanced_accuracy']:.4f} "
                      f"pos={s['positives_hit']} neg={s['negatives_hit']} n={s['n']}")
        for k, p in blk["C_same_subset"].items():
            if k.startswith("paired"):
                print(f"  {k}: 同对 {p['both_correct']} 同错 {p['both_wrong']} "
                      f"修好 {p['fixed']} 弄坏 {p['broken']} 净 {p['net']:+d} p={p['mcnemar_p']}")
        m = blk["moved_out_behavior_v1_15"]
        print(f"  迁出探针在 v1.15 下判 route_no：{m['answered_route_no']}/{m['total']}")
    print("\n写入 rescore_v115.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
