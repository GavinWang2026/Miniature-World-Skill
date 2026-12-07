#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""判读通道分辨率标尺（v1.15.0 新增）。

要回答的问题只有一个：**判读通道会不会按画布大小把图缩掉，从而抹平绝对像素？**

背景：v1.14.0 把「750 / 1200 / 1500 三档判读无差别」归因为「通道把 >768px 输入等比缩到画布」。
那个归因有个更朴素的替代解释：这批源图全是 1024×1536，放大到 1200/1500 只是插值，**没有新信息**，
判不出来是应该的，跟通道无关。两个解释对同一组观测都给得出，所以原实验不可能分清。

本脚本造一把尺子：同样的绝对字号，放在 1024 / 2048 / 3072 三种画布上。
  - 若通道按画布归一化（H1）：2048 画布上的 12px 字，到模型眼里只剩 6px，可读行数明显变少。
  - 若通道不归一化（H2）：三张同字号画布的可读行数一样。
L3 是对照组：2048 画布 + 2 倍字号。若 H1 成立，它应当读得跟 L1 一样多。

只有 L1 与 L2 的读数差，才能把 H1 与 H2 分开。
"""
from __future__ import annotations

import json
import pathlib

from PIL import Image, ImageDraw, ImageFont

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "charts"
OUT.mkdir(exist_ok=True)
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"

SIZES = [40, 32, 24, 20, 16, 12, 10, 8]
WORDS = ["LAMP", "FORK", "BEAD", "MINT", "WIND", "GUST", "PELT", "KILN"]


def build(canvas: int, scale: float) -> Image.Image:
    im = Image.new("RGB", (canvas, canvas), "white")
    d = ImageDraw.Draw(im)
    y = int(20 * scale)
    for i, (size, word) in enumerate(zip(SIZES, WORDS), start=1):
        px = max(5, round(size * scale))
        f = ImageFont.truetype(FONT, px)
        # 行号用固定大字号，保证「行号」永远可读，测的是单词不是数字
        lab = ImageFont.truetype(FONT, min(48, max(18, round(28 * scale))))
        d.text((int(20 * scale), y), f"{i}.", font=lab, fill="black")
        d.text((int(80 * scale), y), word, font=f, fill="black")
        y += int(px * 2.4) + int(6 * scale)
    return im


def main() -> int:
    specs = [
        ("L1", 1024, 1.0, "1024 画布 / 1 倍字号（基准）"),
        ("L2", 2048, 1.0, "2048 画布 / 1 倍字号（同绝对像素，画布翻倍）"),
        ("L3", 2048, 2.0, "2048 画布 / 2 倍字号（归一化对照组）"),
        ("L4", 3072, 1.0, "3072 画布 / 1 倍字号（画布三倍）"),
    ]
    meta = []
    for code, canvas, scale, note in specs:
        p = OUT / f"{code}.png"
        build(canvas, scale).save(p)
        meta.append({"code": code, "canvas": canvas, "scale": scale,
                     "type_px": [round(s * scale) for s in SIZES], "note": note,
                     "file": str(p.relative_to(HERE))})
        print(code, canvas, scale, p.stat().st_size)
    (HERE / "charts_manifest.json").write_text(
        json.dumps({"sizes": SIZES, "words": WORDS, "charts": meta}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
