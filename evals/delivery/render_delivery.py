#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""投放尺寸实验：渲染与量测。

要回答的问题：
  face_box_px 是在 1024×1536 原图上量的。客户实际看到的图不是这个尺寸。
  同样的图投放到详情页 750 宽、手机 375 宽之后，那张脸还剩多少像素？

三组判读卡：
  A 组  详情页 750×1125，1:1，整图不裁不缩放
  B 组  手机首屏 375×563，1:1，整图
  C 组  从 A 组图里裁脸周区域，抬到 600px 显示 —— 检验「放大能不能救回来」

卡上不放任何标记、不放原文件名，判读员只看图。
输出：cards/、delivery_measure.json
"""
from __future__ import annotations

import json
import pathlib
import random

from PIL import Image, ImageDraw, ImageFont

SRC = pathlib.Path("../figure-pass/第九批")
DET = SRC / "统一口径检测B.json"
OUT = pathlib.Path("cards")
if not OUT.exists():
    OUT.mkdir(parents=True)

SPECS = {
    "A_detail750": {"w": 750, "h": 1125, "note": "详情页主图，宽度按 750（淘宝/天猫/京东详情页常见宽度）"},
    "B_mobile375": {"w": 375, "h": 563, "note": "手机首屏，按 375 CSS px（iPhone 逻辑宽）"},
}
ZOOM_PX = 600


def main() -> None:
    det = json.loads(DET.read_text(encoding="utf-8"))
    tags = sorted(det)
    table = []

    for tag in tags:
        rec = det[tag]
        src = SRC / rec["source"]
        im = Image.open(src).convert("RGB")
        W, H = im.size
        box = rec["faces"][0]
        fx, fy, fw, fh = box["x"], box["y"], box["w"], box["h"]

        row = {"tag": tag, "native_size": [W, H], "native_face_px": round(fw, 1), "cards": {}}

        for name, spec in SPECS.items():
            scale = spec["w"] / W
            eff = fw * scale
            out = im.resize((spec["w"], spec["h"]), Image.LANCZOS)
            p = OUT / f"{name}-{tag}.png"
            out.save(p)
            row["cards"][name] = {
                "file": p.name, "scale": round(scale, 4),
                "effective_face_px": round(eff, 1),
                "effective_face_ratio": round(eff / spec["w"], 4),
            }

        # C 组：从 750 图裁脸周，抬到 600 显示（放大的只是显示倍率，信息量仍是 750 的）
        a_img = Image.open(OUT / f"A_detail750-{tag}.png")
        s = 750 / W
        cx, cy = (fx + fw / 2) * s, (fy + fh / 2) * s
        efw = fw * s
        side = max(efw * 2.5, 64)
        x0 = min(max(0, cx - side / 2), 750 - side)
        y0 = min(max(0, cy - side / 2), 1125 - side)
        crop = a_img.crop((int(x0), int(y0), int(x0 + side), int(y0 + side)))
        crop = crop.resize((ZOOM_PX, ZOOM_PX), Image.LANCZOS)
        p = OUT / f"C_zoom750-{tag}.png"
        crop.save(p)
        row["cards"]["C_zoom750"] = {
            "file": p.name, "crop_side_750": round(side, 1),
            "effective_face_px": round(efw, 1),
            "display_face_px": round(efw * ZOOM_PX / side, 1),
            "info_source": "A_detail750（放大显示倍率，不恢复信息）",
        }

        # Z 组：从原图裁脸周，抬到 600 显示 —— 仪器校准卡（信息量 = 原图）
        zside = max(fw * 2.5, 64)
        zx0 = min(max(0, fx + fw / 2 - zside / 2), W - zside)
        zy0 = min(max(0, fy + fh / 2 - zside / 2), H - zside)
        zcrop = im.crop((int(zx0), int(zy0), int(zx0 + zside), int(zy0 + zside)))
        zcrop = zcrop.resize((ZOOM_PX, ZOOM_PX), Image.LANCZOS)
        p = OUT / f"Z_native600-{tag}.png"
        zcrop.save(p)
        row["cards"]["Z_native600"] = {
            "file": p.name, "crop_side_native": round(zside, 1),
            "display_face_px": round(fw * ZOOM_PX / zside, 1),
            "info_source": "原图 1024（100% 裁切后放大显示）",
        }

        table.append(row)
    # 汇总
    summary = {
        "batch": "投放尺寸实验",
        "date": "2026-11-14",
        "question": "把 1024 宽原图上量到的 face_box_px 换算到真实投放尺寸后，那张脸还剩多少像素；判读档位跟的是原图 px 还是投放 px",
        "specs": SPECS,
        "rules": [
            "A/B 组为 1:1 整图，不裁不缩放；判读员看不到文件名、看不到 px。",
            "C 组由 A 组裁出后抬到 600px 显示，信息量等于 A 组，只放大显示倍率。",
            "有效脸宽 = 原图 face_box_px × (投放宽度 / 原图宽度)，全部为方框边长。",
        ],
        "rows": table,
    }
    pathlib.Path("delivery_measure.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"{'tag':<5}{'原生px':>8}{'750投放':>9}{'375投放':>9}{'C组显示':>9}")
    for r in table:
        a = r["cards"]["A_detail750"]["effective_face_px"]
        b = r["cards"]["B_mobile375"]["effective_face_px"]
        c = r["cards"]["C_zoom750"]["display_face_px"]
        print(f"{r['tag']:<5}{r['native_face_px']:>8}{a:>9}{b:>9}{c:>9}")
    print(f"\n共 {len(table) * 3} 张判读卡，写入 cards/")


IMG_CACHE_A: dict = {}

if __name__ == "__main__":
    main()
