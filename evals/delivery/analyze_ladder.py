#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""判读通道分辨率标尺 · 读数与拟合（v1.15.0）。

要判的只有一件事：**通道会不会按画布大小把图缩掉**，以及缩到多大。
判法：同一把字号尺（40..8px）放在不同画布上，看「还能读出几行」。

若通道不归一化（H2：原图多大就多大），六张图读数应当一样；
若归一化（H1：等比缩到某个上限），读数会随画布变大而单调变差，
且「2 倍字号 + 2 倍画布」那张（L3）应当回到与基准相同的读数。
"""
from __future__ import annotations

import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
SIZES = [40, 32, 24, 20, 16, 12, 10, 8]

# 单次判读（同一通道，一次，无重复）。行数=还能读出的行，从第 1 行起连续计。
READINGS = {
    "L1": {"canvas": 1024, "scale": 1.0, "readable": 8, "note": "8 行全读出（LAMP/FORK/BEAD/MINT/WIND/GUST/PELT/KILN），第 8 行 8px 仍可辨"},
    "L6": {"canvas": 1280, "scale": 1.0, "readable": 8, "note": "8 行全读出，第 8 行发虚但可辨"},
    "L5": {"canvas": 1536, "scale": 1.0, "readable": 5, "note": "1–4 清楚，第 5 行 WIND 发虚，6–8 成模糊色块"},
    "L2": {"canvas": 2048, "scale": 1.0, "readable": 5, "note": "1–4 清楚，第 5 行勉强，6–8 不可辨"},
    "L4": {"canvas": 3072, "scale": 1.0, "readable": 5, "note": "1–4 清楚，第 5 行勉强，6–8 不可辨"},
    "L3": {"canvas": 2048, "scale": 2.0, "readable": 8, "note": "8 行全读出，与 L1 逐行一致 —— 归一化对照组"},
}


def predict(canvas: int, scale: float, cap: int | None, thresh: float) -> int:
    factor = 1.0 if cap is None else min(1.0, cap / canvas)
    return sum(1 for s in SIZES if s * scale * factor >= thresh)


def main() -> int:
    cands = [None, 3072, 2048, 1536, 1280, 1024, 768]
    grid = []
    for cap in cands:
        for thresh in (6, 7, 8, 9, 10, 11, 12, 13, 14):
            err = sum(abs(predict(r["canvas"], r["scale"], cap, thresh) - r["readable"])
                      for r in READINGS.values())
            grid.append({"cap": cap, "thresh": thresh, "l1_error": err})
    grid.sort(key=lambda x: x["l1_error"])
    best = grid[0]

    # 三个候选上限各自的预测，用来看「谁解释不了哪一行」
    table = {}
    for cap, thresh in ((None, 8), (1536, 8), (1024, 8), (768, 8)):
        table[f"{cap}"] = {k: {"pred": predict(r["canvas"], r["scale"], cap, thresh), "obs": r["readable"]}
                           for k, r in READINGS.items()}

    out = {
        "what": "判读通道分辨率标尺",
        "why": ("v1.14.0 把「750/1200/1500 三档判读无差别」归因为「通道把 >768px 输入等比缩到画布」。"
                "该归因从未被单独测过，且与一个更朴素的解释同解：源图只有 1024 宽，放大只是插值，没有新信息。"
                "本实验用同字号不同画布，把两个解释分开。"),
        "method": "Arial 单一字体，8 行 4 字单词，字号 40/32/24/20/16/12/10/8 px，行号固定大字号保证可读；同一通道单次判读，无重复。",
        "readings": READINGS,
        "hypotheses": {
            "H1_通道归一化": "读数随画布增大单调变差；L3（2 倍字号+2 倍画布）回到与 L1 相同读数",
            "H2_不归一化": "六张图读数全部相同",
        },
        "observed": ("读数随画布单调变差（1024/1280 均为 8 行 → 1536/2048/3072 掉到 5 行），"
                     "且 L3 与 L1 逐行一致 —— **H1 成立，H2 被推翻**。"),
        "cap_bracket": {
            "fits_best": best,
            "conclusion": "归一化上限落在 1024–1280 之间；v1.14.0 写的 768 偏低（明显低于观测）。",
            "note": "读数只有「连续可读行数」这一个粗刻度，且单次判读，故只能给区间，不给定值。",
        },
        "candidate_tables": table,
        "consequence": [
            "「通道把 >768px 缩到 768」这句要改成「≈1024」，v1.14.0 的数字错、但方向对。",
            "**但通道上限解释不了 1200 档**：1200 < 上限，通道拿到的是 1.17× 原生脸宽（127px vs 750 档 93px），"
            "判读却仍无差别。所以 750/1200/1500 打平的主因是「源图只有 1024 宽，放大是插值」，不是通道。",
            "因此「2 倍图有没有用」这个命题**至今没有被检验过**：要检验得用原生 ≥2048 的渲染素材，本仓库没有。",
        ],
        "limitations": [
            "单次判读、单一通道、无重复；换模型/换后端读数会变。",
            "字号阶梯 40→8px 跨度粗，上限只能夹到 1024–1280 区间。",
            "标尺量的是「能不能认字」，不是「人像五官可辨」；后者阈值可能不同，不能直接换算。",
        ],
    }
    (HERE / "result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"best_fit": best, "top5": grid[:5]}, ensure_ascii=False, indent=1))
    for cap in table:
        print(f"cap={cap:>5} ", {k: f"{v['pred']}/{v['obs']}" for k, v in table[cap].items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
