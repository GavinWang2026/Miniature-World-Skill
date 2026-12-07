#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""投放尺寸实验：把判读结果与量测表对齐，出结论。

四组卡的关系：
  A  750 投放、1:1 整图       信息=750    显示=投放尺寸（客户不点开时看到的）
  B  375 投放、1:1 整图       信息=375    显示=手机首屏
  C  750 投放后裁脸放大到 600  信息=750    显示=放大（客户点开后看到的最好情况）
  Z  原图裁脸放大到 600       信息=1024   显示=放大（= 之前各批判读的条件）

三个可分离的效应：
  A → B         投放宽度更小时掉多少档（尺寸效应）
  A → C         显示放大能不能把信息补回来（若 C≈A，说明瓶颈是信息量不是显示）
  C → Z         下采样损失（同样显示尺寸，信息量 750 vs 1024 的差）
"""
from __future__ import annotations

import json
import pathlib
from collections import defaultdict

HERE = pathlib.Path(__file__).resolve().parent
ORDER = {"A": 0, "B": 1, "C": 2, "D": 3, "N": 99, "?": -1}
GROUP_OF = {"A_detail750": "A", "B_mobile375": "B", "C_zoom750": "C", "Z_native600": "Z"}


def load(name: str) -> dict | None:
    p = HERE / name
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def build(measure: dict, judges: list[dict]) -> dict:
    by_card = {}
    for j in judges:
        for r in j["rows"]:
            by_card.setdefault(r["card"], {})[j["model"]] = r["level"]

    rows = []
    for rec in measure["rows"]:
        tag = rec["tag"]
        for gname, card in rec["cards"].items():
            g = GROUP_OF[gname]
            levels = by_card.get(card["file"], {})
            if not levels:
                continue
            eff = card.get("effective_face_px")
            rows.append({
                "tag": tag,
                "group": g,
                "card": card["file"],
                "native_face_px": rec["native_face_px"],
                "effective_face_px": eff,
                "display_face_px": card.get("display_face_px") or eff,
                "info_source_px": card.get("effective_face_px") or rec["native_face_px"],
                "levels": levels,
                "level": max(levels.values(), key=lambda l: ORDER.get(l, -1)),
            })
    return {"rows": rows}


def summarize(rows: list[dict], model: str) -> dict:
    def lv(r):
        return r["levels"].get(model, "?")

    out = {"model": model, "by_group": {}}
    for g in ("A", "B", "C", "Z"):
        sel = [r for r in rows if r["group"] == g and model in r["levels"]]
        if not sel:
            continue
        px = sorted(r["info_source_px"] if g in ("C", "Z") else r["effective_face_px"] for r in sel)
        dist = defaultdict(int)
        for r in sel:
            dist[lv(r)] += 1
        out["by_group"][g] = {
            "n": len(sel),
            "px_range": [round(px[0], 1), round(px[-1], 1)],
            "level_counts": dict(sorted(dist.items())),
            "mean_level_rank": round(sum(ORDER.get(lv(r), 3.5) for r in sel) / len(sel), 3),
        }

    # 配对差
    idx = {(r["tag"], r["group"]): lv(r) for r in rows}
    pairs = {}
    for a, b, label in (("A", "B", "投放750→手机375"), ("A", "C", "整图→放大显示"), ("C", "Z", "投放信息→原图信息"), ("A", "Z", "整图→原图裁放")):
        diffs = []
        for tag in {t for t, _ in idx}:
            la, lb = idx.get((tag, a)), idx.get((tag, b))
            if la in ORDER and lb in ORDER and ORDER[la] < 90 and ORDER[lb] < 90:
                diffs.append(ORDER[lb] - ORDER[la])
        if diffs:
            pairs[label] = {
                "n": len(diffs),
                "mean_delta": round(sum(diffs) / len(diffs), 2),
                "up": sum(1 for d in diffs if d > 0),
                "same": sum(1 for d in diffs if d == 0),
                "down": sum(1 for d in diffs if d < 0),
            }
    out["paired"] = pairs

    # 逐格
    out["cells"] = [
        {"tag": r["tag"], "group": r["group"],
         "info_px": round(r["info_source_px"], 1),
         "display_px": round(r["display_face_px"], 1),
         "level": lv(r)} for r in sorted(rows, key=lambda r: (r["group"], r["info_source_px"]))
    ]
    return out


def main() -> None:
    measure = load("delivery_measure.json")
    if measure is None:
        raise SystemExit("缺 delivery_measure.json")
    judges = [j for j in (load("judge_round1.json"), load("judge_round2.json"), load("judge_local.json")) if j]
    if not judges:
        raise SystemExit("缺判读结果")

    built = build(measure, judges)
    report = {
        "question": measure["question"],
        "specs": measure["specs"],
        "judges": [j["model"] for j in judges],
        "results": [],
    }
    for j in judges:
        report["results"].append(summarize(built["rows"], j["model"]))

    # 判读员间一致率
    if len(judges) > 1:
        a, b = judges[0]["model"], judges[1]["model"]
        both = [r for r in built["rows"] if a in r["levels"] and b in r["levels"]]
        same = sum(1 for r in both if r["levels"][a] == r["levels"][b])
        by_group = {}
        for g in ("A", "B"):
            sel = [r for r in both if r["group"] == g]
            if sel:
                by_group[g] = {
                    "agree": sum(1 for r in sel if r["levels"][a] == r["levels"][b]),
                    "n": len(sel),
                }
        report["inter_rater_agreement"] = {
            "pair": f"{a} vs {b}",
            "agree": same,
            "n": len(both),
            "rate": round(same / len(both), 4) if both else None,
            "by_group": by_group,
            "disagreements": [
                {"card": r["card"], "group": r["group"],
                 "px": round(r["info_source_px"], 1),
                 f"{a}": r["levels"][a], f"{b}": r["levels"][b]}
                for r in both if r["levels"][a] != r["levels"][b]
            ],
        }

    (HERE / "delivery_result.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    for res in report["results"]:
        print(f"\n=== {res['model']} ===")
        for g, s in res["by_group"].items():
            print(f"  {g}: n={s['n']:>2} px={s['px_range']} 档位={s['level_counts']} 均档={s['mean_level_rank']}")
        for k, v in res["paired"].items():
            print(f"  {k}: 均差 {v['mean_delta']:+.2f}（升 {v['up']} 平 {v['same']} 降 {v['down']}）")
    if "inter_rater_agreement" in report:
        ir = report["inter_rater_agreement"]
        print(f"\n判读员一致：{ir['agree']}/{ir['n']} = {ir['rate']}")


if __name__ == "__main__":
    main()
