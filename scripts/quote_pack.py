#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""把 layer_split.py 的产出包成一页可直接发给工厂的询价单（PDF）。

为什么是「询价单」而不是「报价单」：价格由工厂填，我们只把可验证的规格、刀模矢量、
层序示意和验收要求摆清楚。发一份只有一句「做个亚克力分层灯箱」的消息，回来的报价差异
能有两三倍；把层数、每层尺寸、刀模路径、垫片、灯、包装都写死，报价才可比。

比价比价不在这里：几家工厂填回来的报价折算成同口径，已拆到独立技能 quote-compare
（scripts/quote_compare.py）。拆开的理由写在 CHANGELOG 1.15.0 里——两个域共享一个
触发入口，导致报价那边四轮改描述都没修好，出图这边还被挤掉了描述预算。

用法：
    python3 scripts/quote_pack.py --manifest out/manifest.json --out out/询价单.pdf
    python3 scripts/quote_pack.py --manifest out/manifest.json --out q.pdf --qty 50 --deadline 2026-12-10
    python3 scripts/quote_pack.py selftest

子命令只有 selftest。`compare` 与 `template` 在 1.15.0 随比价能力一起搬到 quote-compare，
留在这里的调用会直接报 unrecognized arguments —— 这是有意的，verify.sh 第 10 项就断言它们不该再被接受。

依赖：reportlab（纯标准库外唯一依赖，中文字体用内置 CID，不需要外部字体文件）。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

try:
    from reportlab.lib.colors import HexColor, Color
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas
except ImportError as exc:  # pragma: no cover
    # reportlab 与 layer_split 的 scipy 不同：它不是可降级的增强项，缺了这两个子命令
    # 完全不能用（无法生成 PDF）。所以报错必须给出可执行的修复命令，而不是抛 traceback。
    #
    # 1.16.6 修两处：
    # ① 缺依赖时连 `--help` 都出不来，用户连参数都看不到 → help 走静态文案，不依赖 reportlab；
    # ② 修复建议一律写 "pip install reportlab"，但在 Python 3.9 上装出来的 4.x 会直接
    #    ImportError（reportlab 4 要求 3.10+）。按解释器版本给不同命令，别让人空转一圈。
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(
            "quote_pack.py — 把分层产物做成一页可发工厂的加工询价单（PDF）\n\n"
            "用法:\n"
            "  quote_pack.py --manifest <layer_split 的 manifest.json> --out <rfq.pdf>\n"
            "                [--qty 50] [--deadline 2026-12-10] [--ref 款号] [--from 公司名] [--json]\n"
            "  quote_pack.py selftest\n\n"
            "比价不在本包（见独立技能 quote-compare）。\n"
            f"当前环境缺 reportlab（{exc}）。安装：bash scripts/install_deps.sh\n"
        )
        raise SystemExit(0)
    if sys.version_info < (3, 10):
        fix = ("当前解释器 Python %d.%d < 3.10，reportlab 4.x 不支持它。二选一：\n"
               "  pip install 'reportlab>=3.6,<4'      # 3.9 可用，selftest 17/17 已验证\n"
               "  PYTHON=python3.11 bash scripts/install_deps.sh   # 换 3.10+ 解释器装 4.x"
               % sys.version_info[:2])
    else:
        fix = "pip install 'reportlab>=4.0'  或  bash scripts/install_deps.sh"
    print(json.dumps({
        "error": f"需要 reportlab：{exc}",
        "fix": fix,
        "note": "quote_pack 的 PDF 出单无法降级；--help 已可在无依赖时查看。",
    }, ensure_ascii=False), file=sys.stderr)
    raise SystemExit(2)

FONT = "STSong-Light"
FONT_EN = "Helvetica"
FONT_EN_B = "Helvetica-Bold"

INK = HexColor("#1c1f24")
MUTED = HexColor("#6b7280")
LINE = HexColor("#d5d9df")
SOFT = HexColor("#f4f6f8")
ACCENT = HexColor("#0f6e5c")
WARN = HexColor("#a3402a")


def setup_fonts() -> None:
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))


# ---------------------------------------------------------------- 字形闸门
#
# 为什么要这一层：STSong-Light 是 Adobe 的中文 CID 字体，它把 Unicode 直接当 CID 用，
# 于是若干「西文标点」的码位映射是错的。2026-11 实测（scripts/quote_pack.py selftest 可复现）：
#     U+00B7 ·  →  ▲（实心上三角）      ← 分隔号，上一版页眉与每条验收要求都中了
#     U+2022 •  →  燐（一个汉字）
#     U+00D8 Ø  →  (7)（两个字符）      ← 定位孔直径
#     U+002A *  →  ¤（错位符号）        ← layers/*.png
# 反过来，全角／CJK 区（U+3000-303F、U+FF01-FF60）与下面 VERIFIED_EXTRA 里的字符都正常。
# 所以不逐处手改字符串，而是在 text() 的唯一出口做一次替换 + 白名单校验：
# 替换已知坏字，遇到没验证过的非 ASCII 字符直接抛错——以后谁加文案踩到生僻符号，
# 会在生成时立刻炸，而不是打样出来才发现页面上印着三角。

GLYPH_FIX = {
    "\u00b7": "\u30fb",   # · → ・（片假名中点，中文排版里就是间隔号）
    "\u2022": "\u30fb",   # • → ・
    "\u00d8": "\u03c6",   # Ø → φ（直径）
    "\u002a": "\uff0a",   # * → ＊
}

# 除 CJK 汉字、CJK 标点、全角区之外，实测可用且本单会用到的字符
VERIFIED_EXTRA = set("×≤≥Δφ¥★●○…—–％·・")


def _char_ok(ch: str) -> bool:
    if ch.isascii():
        return True                      # ASCII 字母数字与常用标点；* 已在 GLYPH_FIX 换掉
    o = ord(ch)
    if 0x4E00 <= o <= 0x9FFF:            # CJK 统一汉字
        return True
    if 0x3000 <= o <= 0x303F:            # CJK 标点（《》、。，；：）
        return True
    if 0xFF01 <= o <= 0xFF60:            # 全角形式
        return True
    return ch in VERIFIED_EXTRA


def sanitize(s: str) -> str:
    """替换已知坏字，并校验其余字符都在白名单内。"""
    for bad, good in GLYPH_FIX.items():
        if bad in s:
            s = s.replace(bad, good)
    for ch in s:
        if not _char_ok(ch):
            raise ValueError(
                f"字符 {ch!r}（U+{ord(ch):04X}）未验证过 STSong-Light 字形，"
                f"请改用全角写法或加进 GLYPH_FIX/VERIFIED_EXTRA"
            )
    return s


# ---------------------------------------------------------------- 绘制小工具


def font_for(s: str, font: str) -> str:
    """Helvetica 只有 Latin 字形。把中文交给它，PDF 里就是黑方块。

    为什么做成兜底而不是逐处判断：数字列统一用 Helvetica 是为了数字等宽好看，
    但「增项」格里会出现「含」、「与最低差」格里会出现「基准」，某天有人往数字列
    塞进一个中文单位，就会变成打样出来才发现的黑方块。这一层把它挡在生成阶段。
    """
    if font in (FONT_EN, FONT_EN_B) and any(ord(ch) > 127 for ch in str(s)):
        return FONT
    return font


def text(c, x, y, s, size=9, color=INK, font=FONT, align="left"):
    s = sanitize(str(s))
    font = font_for(s, font)
    c.setFont(font, size)
    c.setFillColor(color)
    if align == "right":
        c.drawRightString(x, y, s)
    elif align == "center":
        c.drawCentredString(x, y, s)
    else:
        c.drawString(x, y, s)


def fit(s: str, font: str, max_w: float, size: float = 8.8, min_size: float = 6.4):
    """把一行压进给定宽度：先降字号，降到底还超就截断加省略号。

    用 stringWidth 而不是数汉字：款号里中英文混排，估字数一定会偏。
    返回 (文本, 字号)，调用方负责画。
    """
    while pdfmetrics.stringWidth(s, font, size) > max_w and size > min_size:
        size = round(size - 0.2, 2)
    while pdfmetrics.stringWidth(s, font, size) > max_w and len(s) > 10:
        s = s[:-2] + "…"
    return s, size


def wrap(s: str, font: str, size: float, max_w: float) -> list[str]:
    """按实际字宽折行（CJK 逐字可断，西文按空格断）。用于验收条目与页脚长句。

    为什么要折：验收要求是照着填的清单，某一行超出左栏就会压进右侧「请贵司回填」的
    填写区，工厂看到的是两段文字叠在一起。用 stringWidth 量而不是数汉字数，
    中英混排时才不会估计偏差。
    """
    s = sanitize(s)
    lines, cur = [], ""
    for piece in s:
        trial = cur + piece
        if pdfmetrics.stringWidth(trial, font, size) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = piece
    if cur:
        lines.append(cur)
    return lines


def label_value(c, x, y, label, value, w=46, size=10):
    """左标签灰、右数值黑：工厂扫读时先抓数值。"""
    text(c, x, y, label, size - 1.5, MUTED)
    text(c, x + w, y, value, size, INK)


def hline(c, x1, x2, y, color=LINE, width=0.6):
    c.setStrokeColor(color)
    c.setLineWidth(width)
    c.line(x1, y, x2, y)


def box(c, x, y, w, h, fill=None, stroke=LINE, radius=2.5, width=0.6):
    if fill:
        c.setFillColor(fill)
    c.setStrokeColor(stroke)
    c.setLineWidth(width)
    c.roundRect(x, y, w, h, radius, stroke=1 if stroke else 0, fill=1 if fill else 0)


def section_title(c, x, y, num, title, w=269):
    text(c, x, y, num, 8.5, ACCENT, FONT_EN_B)
    text(c, x + 11, y, title, 10.5, INK)
    hline(c, x + 11, x + w, y - 3.5)


def draw_chessboard(c, x, y, w, h, cell=4.0, a=HexColor("#e8eaed"), b=HexColor("#ffffff")):
    c.saveState()
    p = c.beginPath()
    p.rect(x, y, w, h)
    c.clipPath(p, stroke=0, fill=0)
    nx, ny = int(w / cell) + 1, int(h / cell) + 1
    for i in range(nx):
        for j in range(ny):
            c.setFillColor(a if (i + j) % 2 else b)
            c.rect(x + i * cell, y + j * cell, cell, cell, stroke=0, fill=1)
    c.restoreState()


# ---------------------------------------------------------------- 剖面示意


def draw_stack(c, x, y, w, h, layers, gap_mm, view_mm, thickness_mm=3.0):
    """侧视剖面：横轴 = 深度。每层一根竖条，位置由「板厚 + 层间距」决定，高度随等大补偿递增。

    为什么不用「层块堆叠」：堆叠图里横轴是层序，层间距只能靠文字说；横轴改成深度后，
    板厚、间距、视觉等大补偿三件事同时画对，工厂一眼能看出装配关系。
    全部用页面单位 pt 计算 —— 混用 mm 与 pt 是上一版标注压在层块上的原因。
    """
    n = len(layers)
    span = n * thickness_mm + (n - 1) * gap_mm          # 整摞的实际跨度（mm）
    ks = (w * 0.72) / span                              # pt per mm
    bar_w = thickness_mm * ks

    text(c, x, y + h - 8, "侧视剖面（横轴＝深度，板厚与间距按比例）", 8, MUTED)

    base_y = y + 34
    bar_max = h - 34 - 30                               # 留给标题与标签
    # 逐层递增的视觉等大补偿：总增幅封顶 0.42，8 层时才不会顶出预留区
    grow = min(0.09, 0.42 / max(n - 1, 1))
    lab = 6.6 if n <= 6 else 5.7                        # 8 根柱子时缩字号，避免相邻 mm 标注重叠
    for i, lay in enumerate(layers):
        cxm = x + 10 + (i * (thickness_mm + gap_mm) + thickness_mm / 2) * ks
        bh = bar_max * (0.56 + grow * i)
        box(c, cxm - bar_w / 2, base_y, bar_w, bh,
            fill=HexColor("#e6efec") if i % 2 == 0 else HexColor("#d8e6e1"),
            stroke=HexColor("#9fb8b2"), radius=1.0)
        text(c, cxm, base_y + bh - 9, f"L{i + 1}", 7.2, ACCENT, FONT_EN_B, align="center")
        text(c, cxm, base_y + bh + 2.5, f"{lay['print_mm'][0]:.0f}mm", lab, MUTED, FONT_EN,
             align="center")
        if i < n - 1:  # 间距标注
            gx1 = cxm + bar_w / 2
            gx2 = gx1 + gap_mm * ks
            c.setStrokeColor(HexColor("#b9c6c2"))
            c.setLineWidth(0.4)
            c.line(gx1, base_y + 4, gx2, base_y + 4)
            text(c, (gx1 + gx2) / 2, base_y + 5.5, f"{gap_mm:g}", 5.8, MUTED, FONT_EN, align="center")

    # 观看方向：从左侧射入
    c.setStrokeColor(ACCENT)
    c.setLineWidth(0.8)
    ax0 = x + 2
    ax1 = x + 9
    c.line(ax0, base_y + bar_max * 0.5, ax1, base_y + bar_max * 0.5)
    c.line(ax1, base_y + bar_max * 0.5, ax1 - 3, base_y + bar_max * 0.5 + 2)
    c.line(ax1, base_y + bar_max * 0.5, ax1 - 3, base_y + bar_max * 0.5 - 2)
    text(c, x + 2, base_y - 8, "观看方向", 6.8, ACCENT)

    # 四个关键数值横排在底部，避免与图形争空间
    total_t = gap_mm * (n - 1) + thickness_mm * n
    cells = [("层数", f"{n}"), ("层间距", f"{gap_mm:g}mm"), ("叠厚", f"{total_t:.0f}mm"),
             ("观看距离", f"{view_mm:.0f}mm")]
    cw = w / len(cells)
    for i, (k, v) in enumerate(cells):
        cx = x + i * cw
        text(c, cx, y + 14, k, 6.8, MUTED)
        text(c, cx, y + 4, v, 9, INK, FONT_EN if i else FONT_EN_B)


# ---------------------------------------------------------------- 主流程


def build(manifest_path: Path, out_path: Path, qty, deadline, extra_note, logo_text,
          ref="") -> dict:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    layers = data["layers"]
    params = data["params"]
    root = manifest_path.parent

    box_w, box_h = params["box_mm"]
    n = len(layers)
    # 10–15 层走两页：第 1 页放前 6 层 + 报价回填，第 2 页放剩余层。
    # 16 层起需要第 3 页，本版还不支持，明确拒绝而不是静默压版。
    if n > 15:
        raise SystemExit(
            f"[error] {n} 层需要 3 页；本版只支持 2–15 层（10–15 层自动两页）。"
            "请拆成两个款或等两页以上的版式"
        )
    page1_layers = layers if n <= 9 else layers[:6]
    page2_layers = [] if n <= 9 else layers[6:]
    n_page = len(page1_layers)
    page_w, page_h = landscape(A4)  # 297 × 210 mm
    c = canvas.Canvas(str(out_path), pagesize=(page_w, page_h))
    c.setTitle("亚克力分层景深盒 · 询价单")
    setup_fonts()

    M = 13 * mm
    W = page_w - 2 * M

    # ---- 页眉
    y = page_h - M
    c.setFillColor(ACCENT)
    c.rect(M, y - 4.2 * mm, 2.6 * mm, 8.4 * mm, stroke=0, fill=1)
    text(c, M + 5.5 * mm, y - 1.5 * mm, "亚克力分层景深盒 · 加工询价单", 15.5, INK)
    # 款号进副标题：三家工厂回来的报价要能对上同一个款，否则只能靠文件名猜
    sub = f"{n} 层 · 成品视窗 {box_w:g}×{box_h:g}mm · 亚克力 UV 平板打印 + 激光切割"
    if ref:
        sub = f"款号 {ref} · " + sub
    # 副标题不能压到右上角的日期/询价方
    sub_max = page_w - M - 62 * mm - (M + 5.5 * mm)
    sub, sub_size = fit(sub, FONT, sub_max)
    text(c, M + 5.5 * mm, y - 7.2 * mm, sub, sub_size, MUTED)
    text(c, page_w - M, y - 1.5 * mm, f"日期 {date.today().isoformat()}", 8.5, MUTED, align="right")
    text(c, page_w - M, y - 6.6 * mm, logo_text, 8.5, MUTED, align="right")
    hline(c, M, page_w - M, y - 10.5 * mm, LINE, 1.0)

    # ---- 区块 1：剖面 + 规格速览
    top = y - 14 * mm
    col_l_w = W * 0.615
    compact = n_page > 6                  # 7–9 层时整体压一档，否则整页会顶到页脚
    stack_h = 50 * mm if not compact else 42 * mm
    draw_stack(c, M, top - stack_h, col_l_w, stack_h, layers,
               params["gap_mm"], params["view_mm"])

    rx = M + col_l_w + 6 * mm
    rw = W - col_l_w - 6 * mm
    section_title(c, rx, top, "01", "规格速览", rw)
    iy = top - 8 * mm
    quick = [
        ("成品视窗", f"{box_w:g} × {box_h:g} mm"),
        ("层数 / 厚度", f"{n} 层 / 3mm 亚克力"),
        ("印刷", f"UV 平板 {params['dpi']}dpi"),
        ("切割", "异形" if params["cut_mode"] == "mask" else f"圆角 R{params['corner_mm']:g}"),
        ("层间距", f"{params['gap_mm']:g} mm（垫片定位）"),
        ("刀模最细", f"{min(l['min_feature_mm'] for l in layers):g} mm"),
        ("出血 / 缩放", f"{params['bleed_mm']:g}mm / 视觉等大补偿"),
        ("光源", f"{params.get('led', '暖白')} LED 底座"),
    ]
    for i, (k, v) in enumerate(quick):
        yy = iy - i * 4.9 * mm
        text(c, rx, yy, k, 8.2, MUTED)
        text(c, rx + rw, yy, v, 8.8, INK, align="right")
        hline(c, rx, rx + rw, yy - 1.6 * mm, HexColor("#eceef1"), 0.4)

    # ---- 区块 2：逐层清单
    y2 = top - stack_h - 6 * mm
    tail = "" if not page2_layers else f"（本页 L1–L{n_page}，续页 L{n_page+1}–L{n}）"
    section_title(c, M, y2, "02", "逐层清单" + tail + "（印刷文件与刀模已在附件包内，文件名对应本表）", W)
    ty = y2 - 7.5 * mm
    cols = [("层", 12), ("印刷尺寸 mm", 40), ("像素 px", 40), ("刀模最细 mm", 32),
            ("距前层 mm", 26), ("印刷文件", 60), ("刀模文件", 61)]
    row_h = 5.6 * mm if not compact else 4.6 * mm
    # 4.8→4.6：03 区块多了一条实质要求（验收判定 + 报废率口径），
    # 而这两条恰恰是「回来的报价能不能对账」的关键，不能为了版面删掉。
    spec_pitch = 4.6 * mm if not compact else 4.0 * mm
    total_w = sum(cw for _, cw in cols) * mm
    cx = M
    for name, cw in cols:
        text(c, cx, ty, name, 7.8, MUTED)
        cx += cw * mm
    hline(c, M, M + total_w, ty - 2.2 * mm, LINE, 0.5)
    for i, lay in enumerate(page1_layers):
        ry = ty - 7.0 * mm - i * row_h
        # 先画斑马底纹再画字：反过来的话底纹会盖住文字，显得整行发灰
        if i % 2 == 0:
            c.setFillColor(HexColor("#fafbfc"))
            c.rect(M - 1 * mm, ry - 1.8 * mm, total_w + 2 * mm, row_h - 0.4 * mm,
                   stroke=0, fill=1)
        vals = [f"L{lay['index']}", f"{lay['print_mm'][0]:g} × {lay['print_mm'][1]:g}",
                f"{lay['print_px'][0]} × {lay['print_px'][1]}",
                f"{lay['min_feature_mm']:g}", f"{lay['gap_mm_from_front']:g}",
                f"layers/layer_{lay['index']:02d}.png", f"cut/layer_{lay['index']:02d}.dxf"]
        cx = M
        for j, (v, (_, cw)) in enumerate(zip(vals, cols)):
            text(c, cx, ry, v, 8.2, INK if j else ACCENT,
                 FONT_EN if 1 <= j <= 4 else FONT)
            cx += cw * mm

    # 页脚上沿。03 与 04 两个区块都要拿它当下限，所以在这里算一次。
    foot_rule_y = M + 9 * mm + 4.5 * mm

    # ---- 区块 3：工艺要求（工厂照此报价）
    y3 = ty - 7.0 * mm - n_page * row_h - 3.4 * mm
    sec3_w = W * 0.615
    section_title(c, M, y3, "03", "工艺与验收要求", sec3_w)
    specs = [
        "每层 3mm 透明亚克力，正面 UV 平板打印（白墨打底 + 彩墨），背面覆哑光防划膜",
        "按 DXF 激光切割，定位孔 φ3mm × 2 对齐，孔位误差 ≤0.5mm",
        f"层间距 {params['gap_mm']:g}mm，用同厚垫片定位；外框遮边，前框与 L1 留 3–5mm 防反光",
        f"切割后逐层最细特征 ≥ {params.get('min_width_mm', 1.5):g}mm，无崩边、无焦黄",
        "同色块跨层色差 ΔE ≤ 3（重点看天空／水体渐变）",
        "交付：天地盖礼盒 + EPE 内衬 + 双面覆膜，1m 跌落无破损",
        "验收：首件实拍确认后开工；批量抽检按 GB/T 2828.1 II 级、AQL 2.5；首件不合格即停产，返工费自负",
        "报价须注明含税与否及报废率；已计入单价的写明比例，未注明视为未含",
    ]
    sy = y3 - 7.5 * mm
    for s in specs:
        lines = wrap(s, FONT, 8.2, sec3_w - 4 * mm)
        for k, ln in enumerate(lines):
            if k == 0:  # 圆点只挂在首行，折行后缩进对齐，看起来才是一条
                text(c, M, sy, "・", 9, ACCENT)
            text(c, M + 3.2 * mm, sy, ln, 8.2, INK)
            sy -= spec_pitch
        sy -= 0.4 * mm
    spec_bottom = sy
    if spec_bottom < foot_rule_y + 1.0 * mm:
        raise SystemExit(
            f"[error] 工艺与验收要求压到页脚：末行 {spec_bottom / mm:.1f}mm，"
            f"下限 {foot_rule_y / mm + 1:.1f}mm。减少层数或缩短条目")

    # ---- 区块 4：报价回填（留白给工厂写）
    qx = M + W * 0.635
    qw = W - W * 0.635
    section_title(c, qx, y3, "04", "请贵司回填", qw)
    rows = quote_rows(qty)
    # 行距自适应：栏数涨了，而 7–8 层时 02 区块会把 y3 往下推，固定 7.6mm 会压到页脚。
    # 上一版靠 compact 档硬分两套参数，两档之间必然有一段空间是浪费的、也必然有一个
    # 层数恰好卡在缝里。改成按「可用高度 ÷ 间隔数」算，再夹一个下限当闸门：
    q_bottom = foot_rule_y + 3.0 * mm
    q_top = y3 - 8.6 * mm
    slots = max(1, len(rows) - 1)
    q_pitch = min(7.6 * mm, (q_top - q_bottom) / slots)
    # 5.2mm 是「8.4pt 标签 + 一条可写的横线」的实测下限：再低，字会压在线上。
    # 这个闸门标出单页的真实容量边界——2–9 层单页；10–15 层走第 2 页续页；16 层起拒绝。
    # 与其让版面静默压到页脚（旧版 6 层其实已经压了 0.6mm，只是没人量过），
    # 不如在这里明确拒绝。
    if q_pitch < 5.2 * mm:
        raise SystemExit(
            f"[error] 回填区放不下：{len(rows)} 栏、可用 {q_top - q_bottom:.1f}mm、"
            f"行距 {q_pitch / mm:.2f}mm 低于下限 5.2mm（手写不下）。"
            "减少层数（本页最多 9 层）、缩短 --note，或把这一页改成两页")

    for i, (k, unit) in enumerate(rows):
        yy = q_top - i * q_pitch
        text(c, qx, yy, k, 8.4, INK)
        line_x0 = qx + qw - 30 * mm
        line_x1 = qx + qw - 4 * mm
        c.setStrokeColor(HexColor("#c3c9d1"))
        c.setLineWidth(0.5)
        c.line(line_x0, yy - 1.4 * mm, line_x1, yy - 1.4 * mm)
        if unit:  # 单位贴在线起点，留出的整条是填写区
            # 中文单位必须走 CJK 字体：Helvetica 里没有「天」，上一版印出来是个黑方块
            text(c, line_x0, yy, unit, 8, MUTED, FONT_EN if unit.isascii() else FONT)

    # ---- 页脚：合规与附件
    fy = M + 9 * mm
    rule_y = fy + 4.5 * mm
    hline(c, M, page_w - M, rule_y, LINE, 0.8)
    foot = ("附件：layers/*.png（印刷文件，含出血与缩放）・cut/*.dxf（刀模，mm 单位，原点左下）・"
            "manifest.json（尺寸与文件哈希，随单存档）")
    fyy = fy + 1.2 * mm
    for ln in wrap(foot, FONT, 7.4, W - 34 * mm):
        text(c, M, fyy, ln, 7.4, MUTED)
        fyy -= 3.6 * mm
    fyy -= 0.6 * mm
    for ln in wrap("画面为 AI 生成内容，已按《人工智能生成合成内容标识办法》在成品包装与说明卡"
                   "标注；请勿在加工环节去除该标识。", FONT, 7.4, W):
        text(c, M, fyy, ln, 7.4, WARN)
        fyy -= 3.6 * mm
    if extra_note:
        for ln in wrap(f"备注：{extra_note}", FONT, 7.4, W):
            text(c, M, fyy, ln, 7.4, MUTED)
            fyy -= 3.6 * mm
    if deadline:
        text(c, page_w - M, fy + 1.2 * mm, f"期望到货 {deadline}", 7.6, INK, align="right")

    # 版式硬闸门：内容压进页脚带、或页脚压出下边距，都直接报错，而不是印出一页叠字。
    # 8 层 + 超长 --note 是最坏情况，这一条把它挡在生成阶段。
    content_floor = rule_y + 1.0 * mm
    if spec_bottom < content_floor:
        raise ValueError(
            f"版式溢出：工艺要求底部 {spec_bottom / mm:.0f}mm 压进页脚带 {content_floor / mm:.0f}mm，"
            f"请减少层数"
        )
    if fyy + 3.6 * mm < M:
        raise ValueError(
            f"页脚溢出：备注折行后底部 {fyy / mm:.0f}mm 低于下边距 {M / mm:.0f}mm，请缩短 --note"
        )

    # ---- 第 2 页：续页逐层清单（10–15 层）
    if page2_layers:
        c.showPage()
        y2p = page_h - M
        c.setFillColor(ACCENT)
        c.rect(M, y2p - 4.2 * mm, 2.6 * mm, 8.4 * mm, stroke=0, fill=1)
        text(c, M + 5.5 * mm, y2p - 1.5 * mm, "亚克力分层景深盒 · 询价单（续页）", 15.5, INK)
        text(c, page_w - M, y2p - 1.5 * mm,
             f"第 2 页 / 共 2 页 · L{n_page + 1}–L{n}", 8.5, MUTED, align="right")
        hline(c, M, page_w - M, y2p - 10.5 * mm, LINE, 1.0)
        section_title(c, M, y2p - 15 * mm, "02", "逐层清单（续）", W)
        ty2 = y2p - 22.5 * mm
        cx = M
        for name, cw in cols:
            text(c, cx, ty2, name, 7.8, MUTED)
            cx += cw * mm
        hline(c, M, M + total_w, ty2 - 2.2 * mm, LINE, 0.5)
        for i, lay in enumerate(page2_layers):
            ry = ty2 - 7.0 * mm - i * row_h
            if i % 2 == 0:
                c.setFillColor(HexColor("#fafbfc"))
                c.rect(M - 1 * mm, ry - 1.8 * mm, total_w + 2 * mm, row_h - 0.4 * mm,
                       stroke=0, fill=1)
            vals = [f"L{lay['index']}", f"{lay['print_mm'][0]:g} × {lay['print_mm'][1]:g}",
                    f"{lay['print_px'][0]} × {lay['print_px'][1]}",
                    f"{lay['min_feature_mm']:g}", f"{lay['gap_mm_from_front']:g}",
                    f"layers/layer_{lay['index']:02d}.png", f"cut/layer_{lay['index']:02d}.dxf"]
            cx = M
            for j, (v, (_, cw)) in enumerate(zip(vals, cols)):
                text(c, cx, ry, v, 8.2, INK if j else ACCENT,
                     FONT_EN if 1 <= j <= 4 else FONT)
                cx += cw * mm
        text(c, M, ty2 - 7.0 * mm - len(page2_layers) * row_h - 4 * mm,
             "本页为续页；报价回填区在第 1 页。附件文件名与本表逐行对应。", 8.2, MUTED)

    c.showPage()
    c.save()

    return {
        "pdf": str(out_path),
        "bytes": out_path.stat().st_size,
        "layers": n,
        "pages": 2 if page2_layers else 1,
        "size": f"{page_w / mm:.0f}×{page_h / mm:.0f}mm (A4 横向)",
        "min_feature_mm": min(l["min_feature_mm"] for l in layers),
        "fail_layers": params.get("width_fail_layers", []),
    }


# ---------------------------------------------------------------- 自检


TRAPS = [
    ("字形 · 必须是间隔号而不是三角", "5 层 · 成品视窗", "\u30fb"),
    ("字形 Ø 必须换成 φ 而不是 (7)", "定位孔 Ø3mm", "\u03c6"),
    ("字形 * 必须换成全角 ＊ 而不是错位符", "layers/*.png", "\uff0a"),
    ("字形 • 必须换成 ・", "a • b", "\u30fb"),
]


def fake_manifest(path: Path, n: int) -> Path:
    """不依赖 layer_split 跑一遍，构一份最小 manifest。"""
    layers = [{
        "index": i + 1,
        "print_mm": [220.0 + i * 3.3, 170.0 + i * 2.5],
        "print_px": [2598 + i * 39, 2008 + i * 30],
        "min_feature_mm": round(1.8 + i * 0.4, 2),
        "gap_mm_from_front": i * 6,
    } for i in range(n)]
    data = {
        "source": {"name": "selftest.png", "sha256": "0" * 64},
        "params": {"box_mm": [200, 150], "gap_mm": 6, "view_mm": 400, "dpi": 300,
                   "bleed_mm": 10, "cut_mode": "mask", "corner_mm": 3,
                   "min_width_mm": 1.5, "led": "暖白", "width_fail_layers": []},
        "layers": layers,
    }
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def quote_rows(qty: int) -> list[tuple[str, str]]:
    """报价回填区的栏目。16.2 从 6 栏改到 8 栏。

    原因不是「栏多显得专业」，是回填表本身在制造对账错误：

      1. 原来「刀模 / 打样费」合成一格，两者计价口径相反——刀模按版一次性、
         打样按件。工厂填一个数，报价回来就摊错单价（同一笔钱被按件重复收一遍）。
      2. 「运费 / 包装」原来只写在左栏一句散话里（「报价请注明是否含运费」），
         而散话不会被填：工厂只填有格子的东西。

    所以每一栏的括号就是它的计价口径，三类必须能一眼分开：
      一次性（刀模／开版、打样）—— 不随数量变，摊单价要除以批量，不能按件重复收
      按件（包装）—— 随数量线性变
      按单（运费）—— 一趟一张单，件数越多每件越便宜

    税与报废率都不设栏：它们是「怎么声明」而不是「填一个数」，留在 03 区块当
    文字要求，也省下半栏版面给手写留白。这条是量过版面的——10 栏在 A4 横向右半栏
    装不下（可用 43mm，9 个间隔只剩 4.78mm，字会压线），8 栏是上限。

    这个函数单独存在是为了可断言：栏位写在 build() 里当局部变量时，selftest 摸不到，
    改错了没有任何东西会响。
    """
    return [
        ("单件报价（1 件打样）", "¥"),
        (f"批量单价（{qty} 件）", "¥"),
        ("刀模 / 开版费（一次性）", "¥"),
        ("打样费（一次性）", "¥"),
        ("包装费（按件）", "¥"),
        ("运费（按单）", "¥"),
        ("最小起订量", "件"),
        ("打样交期 / 批量交期", "天"),
    ]


def cmd_selftest(args) -> int:
    import tempfile

    setup_fonts()   # wrap() 要量字宽，必须先注册字体
    checks: list[dict] = []

    def ok(name, detail=""):
        checks.append({"name": name, "ok": True, "detail": str(detail)})

    def bad(name, detail=""):
        checks.append({"name": name, "ok": False, "detail": str(detail)})

    # 1. 字形替换
    for name, raw, want in TRAPS:
        got = sanitize(raw)
        (ok if want in got else bad)(name, f"{raw!r} → {got!r}")

    # 2. 未验证字符必须炸（闸门是硬的）
    try:
        sanitize("温度 25°C")
        bad("未验证字符应被拒绝", "°C 通过 = 闸门失效")
    except ValueError as exc:
        (ok if "00B0" in str(exc) or "未验证" in str(exc) else bad)("未验证字符应被拒绝", str(exc)[:60])

    # 3b. 数字列里混进中文必须自动换字体（否则 Helvetica 印黑方块）
    for sample, want_font in (("含", FONT), ("基准", FONT), ("12 天", FONT),
                              ("132", FONT_EN), ("+42.3%", FONT_EN)):
        got_font = font_for(sample, FONT_EN)
        (ok if got_font == want_font else bad)(
            f"数字列中文自动换字体 · {sample}", f"{got_font} (期望 {want_font})")

    # 3c. 折行不超宽
    long_s = "每层 3mm 透明亚克力，正面 UV 平板打印（白墨打底 + 彩墨），背面覆哑光防划膜"
    lines = wrap(long_s, FONT, 8.2, 120)
    too_wide = [ln for ln in lines if pdfmetrics.stringWidth(ln, FONT, 8.2) > 120.5]
    (bad if too_wide else ok)("折行后每行不超宽", f"{len(lines)} 行，最宽 "
                             f"{max(pdfmetrics.stringWidth(x, FONT, 8.2) for x in lines):.0f}pt")

    # 3b. 长款号不能让副标题越界（压到右上角日期就是事故）
    cap = 300.0
    fitted, fs = fit("款号 MW-2026-11-A-极度冗长的项目编号-山谷之夜-限量版 · " + long_s, FONT, cap)
    w_fit = pdfmetrics.stringWidth(fitted, FONT, fs)
    (ok if w_fit <= cap + 0.5 else bad)("长款号压进可用宽度", f"{w_fit:.0f}pt / {cap:.0f}pt, {fs}pt")

    # 用 mkdtemp 而不是 TemporaryDirectory：清理阶段一旦被环境拦掉（受限沙箱里
    # rmtree 会被安全策略拒绝），with 退出时抛错会把已经跑完的结论一起吞掉。
    # 自检的产物留着更好——出问题时能直接打开看。
    tmp = Path(tempfile.mkdtemp(prefix="quote_pack_selftest_"))

    # 4. 正常出单
    mf = fake_manifest(tmp / "m.json", 5)
    try:
        info = build(mf, tmp / "q5.pdf", 50, "2026-12-10", "", "询价方：__")
        good = info["bytes"] > 3000 and info["pages"] == 1
        (ok if good else bad)("5 层能出单", f"{info['bytes']}B {info['size']}")
    except Exception as exc:  # noqa: BLE001
        bad("5 层能出单", f"{type(exc).__name__}: {exc}")

    # 5. 8 层最坏情况也要出得下
    mf8 = fake_manifest(tmp / "m8.json", 8)
    try:
        info8 = build(mf8, tmp / "q8.pdf", 50, "", "", "x")
        (ok if info8["bytes"] > 3000 else bad)("8 层能出单", f"{info8['layers']} 层")
    except Exception as exc:  # noqa: BLE001
        bad("8 层能出单", f"{type(exc).__name__}: {exc}")

    # 6. 超长备注必须被版式闸门挡住（而不是印出一页叠字）
    try:
        build(fake_manifest(tmp / "m9.json", 8), tmp / "q9.pdf", 50, "",
              "备注" * 200, "x")
        bad("超长备注应被版式闸门拒绝", "却出单成功")
    except ValueError as exc:
        ok("超长备注应被版式闸门拒绝", str(exc)[:48])

    # 7. 回填区的计价口径必须三分（16.2）
    #    这条盯的不是「有没有 8 栏」，是「一次性 / 按件 / 按单」三类有没有混在一起。
    #    上一版把刀模与打样合成一格，正是「一次性费用被当成按件收」的模板错误，
    #    而当时 15 条自检全绿——因为栏位写在 build() 里当局部变量，断言摸不到。
    r = quote_rows(50)
    labels = [k for k, _ in r]
    joined = "".join(labels)
    has_once = "一次性" in joined
    has_per_piece = "按件" in joined
    has_per_order = "按单" in joined
    # 刀模与打样必须是两栏，不能合写成一格。
    # 第一版写成 any("刀模") and any("打样费") ——注入测试立刻打脸：合并成
    # 「刀模 / 打样费」一格时两个 any 都命中同一栏，sep 仍是 True。
    # 必须要求「含刀模且不含打样」与「含打样且不含刀模」分属不同标签。
    sep = (any("刀模" in k and "打样" not in k for k in labels)
           and any("打样" in k and "刀模" not in k for k in labels))
    (ok if (has_once and has_per_piece and has_per_order and sep) else bad)(
        "回填区计价口径三分（一次性/按件/按单）且刀模与打样分栏",
        f"{len(labels)} 栏 · 一次性={has_once} 按件={has_per_piece} "
        f"按单={has_per_order} 刀模打样分栏={sep}")

    # 8. 容量边界：2–9 层单页；10–15 层两页；16 层起拒绝（需第 3 页）
    fit_ok, fit_bad = [], []
    for n in range(2, 17):
        try:
            info = build(fake_manifest(tmp / f"cap{n}.json", n), tmp / f"cap{n}.pdf",
                         50, "", "", "x")
            want_pages = 1 if n <= 9 else 2
            if info["pages"] != want_pages:
                fit_bad.append((n, info["pages"]))
            else:
                fit_ok.append((n, info["pages"]))
        except SystemExit:
            fit_bad.append((n, 0))
    good = ([n for n, _ in fit_ok] == list(range(2, 16))
            and all(p == (1 if n <= 9 else 2) for n, p in fit_ok)
            and [n for n, _ in fit_bad] == [16])
    (ok if good else bad)(
        "容量边界：2–9 单页、10–15 两页、16 拒绝",
        f"能出 {fit_ok} · 被拒 {fit_bad}")


    passed = sum(1 for c in checks if c["ok"])
    if args.json:
        print(json.dumps({"passed": passed, "total": len(checks), "checks": checks,
                          "artifacts": str(tmp)}, ensure_ascii=False, indent=2))
    else:
        for c in checks:
            print(f"  {'✓' if c['ok'] else '✗'} {c['name']}"
                  + (f" — {c['detail']}" if c["detail"] else ""))
        print(f"\n{passed}/{len(checks)} 通过 · 产物留在 {tmp}")
    return 0 if passed == len(checks) else 1


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "selftest":
        ap = argparse.ArgumentParser(prog="quote_pack.py selftest")
        ap.add_argument("--json", action="store_true")
        return cmd_selftest(ap.parse_args(argv[1:]))

    ap = argparse.ArgumentParser(
        prog="quote_pack.py",
        description="把分层产物做成一页可发给工厂的加工询价单（PDF）。比价不在此（见 quote-compare）。",
        epilog="子命令：selftest（自检）。不带子命令即出询价单。",
    )
    ap.add_argument("--manifest", required=True, help="layer_split.py 产出的 manifest.json")
    ap.add_argument("--out", required=True, help="输出 PDF 路径")
    ap.add_argument("--qty", type=int, default=50, help="表内批量档位，默认 50 件")
    ap.add_argument("--deadline", default="", help="期望到货日期，如 2026-12-10")
    ap.add_argument("--note", default="", help="备注，会印在页脚")
    ap.add_argument("--from", dest="logo_text", default="询价方：________  联系方式：________",
                    help="页眉右侧的询价方信息")
    ap.add_argument("--ref", default="", help="款号或项目名，印在副标题最前，便于回收报价对单")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    mf = Path(args.manifest)
    if not mf.exists():
        print(json.dumps({"error": f"找不到 manifest：{mf}"}, ensure_ascii=False))
        return 2
    try:
        info = build(mf, Path(args.out), args.qty, args.deadline, args.note, args.logo_text,
                     args.ref)
    except KeyError as exc:
        print(json.dumps({"error": f"manifest 缺字段 {exc}，请用新版 layer_split.py 重新生成"},
                         ensure_ascii=False))
        return 3
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 4

    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        print(f"询价单已生成：{info['pdf']}")
        print(f"  {info['size']} · {info['layers']} 层 · {info['bytes'] / 1024:.0f} KB")
        print(f"  刀模最细 {info['min_feature_mm']}mm"
              + (f"（不达标层 {info['fail_layers']}，发出前请先处理）" if info.get("fail_layers") else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
