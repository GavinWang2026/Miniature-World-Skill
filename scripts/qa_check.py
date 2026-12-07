#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""微缩世界提示词体检：交付前把结构性问题拦在出图之前。

检查的是「提示词工程性」，不是「好不好看」——好看只能靠出图后人工判断，
见 references/visual-qa.md。

用法：
  python3 scripts/qa_check.py --file prompts.md
  python3 scripts/qa_check.py --text "微缩场景，玻璃钟罩内..."
  python3 scripts/qa_check.py --file prompts.md --json

退出码：0 = 无错误（可含警告）；1 = 有错误；2 = 输入问题。
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

LIB_PATH = pathlib.Path(__file__).resolve().parent.parent / "references" / "recipe-library.json"

MIN_LEN = 30
MAX_LEN = 600
# 负面词的三种落地通道：中文内联、英文内联、独立参数/独立框
NEG_MARKERS = ("负面词", "negative prompt", "negative:", "--no")

# 正向描述里互斥的风格/光线组合（同一提示词内同时出现即为风格漂移）
CONFLICTS = [
    (("写实摄影", "摄影级写实", "8k 高清"), ("水彩画", "厚涂油画", "动漫风", "国漫"), "写实与绘画风格互斥"),
    (("夜景", "蓝调时刻"), ("正午", "日光直射", "白天晴朗"), "夜景与白天光线互斥"),
    (("低饱和", "低饱和度"), ("过度饱和", "高饱和"), "饱和度方向互斥"),
    (("微距特写", "微距航拍"), ("广角全景大场景", "航拍大远景"), "微距与宏大视角互斥"),
]

# 分镜与镜头互斥：不改判定（warn 不拦出图），只提示「二选一」
#
# 为什么单独列、不并进 CONFLICTS：CONFLICTS 是 error 级，会拦下出图。但 establish + macroclose
# 是 forge.py 的默认首帧组合，一旦升级成 error，等于默认配方永远过不了体检。而它又确实是真缺陷：
# 2026-11 真机出图，第 1 张要求「全景交代整个世界的轮廓」，实际出的是近景特写——模型二选一了。
# 所以要报，但报成提示。
SHOT_LENS_WARNS = [
    (("全景交代", "广角全景大场景"), ("微距特写", "微距航拍"),
     "同时要「交代全局」和「微距特写」，模型只能二选一（实测丢了全景）——要全局就把镜头换等距／平铺，要压迫感就把分镜换主街／道具特写"),
    (("人像特写", "人物特写", "portrait close-up"), ("俯拍四十五度", "等距视角", "正俯视", "平铺", "flat-lay", "isometric", "微距航拍"),
     "人像特写配俯拍／等距，会把人拍成棋盘上的棋子——换中焦人像镜头（55mm 等效，背景柔化）"),
    (("人物处于中景", "中景人物", "人物走在街上", "occupying about one third of the frame"), ("俯拍四十五度", "等距视角", "正俯视", "平铺", "微距特写", "微距航拍", "flat-lay", "isometric", "macro"),
     "中景人物配俯拍／微距，只剩头顶与肩线，脸一定拍不到——换街拍视平线镜头（35mm 等效）"),
]

# 人像精度：正向想要五官细节，却只在低像素预算下要求（2026-11 实测：占比 7% 时脸只有 10x14 像素）
FACE_WANT = ("人像特写", "五官", "眼鼻口", "眼睛", "表情", "面部细节", "面部清晰",
             "portrait close-up", "facial features")
# 字面禁止画脸的负面词。只放「真的会封杀人脸」的说法——「无脸人偶」是 portrait 档的正确负面词，
# 绝不能进这张表，否则自家正确输出会被判自相矛盾。
FACE_BAN = ("真人面孔特写", "real human face close-up", "禁止出现人脸", "no face detail")
# 能表明「人像在画面里占多大」的写法
BUDGET_MARKS = ("占画面", "占比", "画面高度", "三分之一", "三分之二", "半身", "近景人像", "fill the frame")
# 姿态与人数：2026-11 第六批实测，near 档构图遇到这两类会跑出 42-80px 五官可辨稳定区（v1.9.0 双口径，80-124px 为口径分叉带）。
POSE_COUNT_WORDS = ("坐在", "坐姿", "并肩", "双人", "两个人物", "三个人物", "背对镜头", "背影",
                    "sitting", "seated", "two figures", "shoulder to shoulder")
NEAR_COMPOSITION_MARKS = ("街道中段", "占画面高度约五分之一", "one fifth", "mid-street")

# 触发侵权/平台风险的词（全文件扫描，含负面词之外的任何位置）
RISKY_TERMS = [
    "乐高", "lego", "迪士尼", "disney", "泡泡玛特", "popmart", "吉卜力", "宫崎骏",
    "皮克斯", "pixar", "漫威", "marvel", "任天堂", "nintendo",
    "去水印", "无版权", "免授权", "不必标注",
]


def _load_lib() -> dict:
    if not LIB_PATH.exists():
        return {}
    return json.loads(LIB_PATH.read_text(encoding="utf-8"))


def load_anchors() -> list[str]:
    """全景锚 + 近场锚。近场锚（棉线粗如缆绳）专供人像特写：比例感要守，但不能拿
    「花瓣当小船」去占脸的位置。两类都算合法尺度锚。"""
    lib = _load_lib()
    anchors = [a["zh"][:2] for a in lib.get("slots", {}).get("scale_anchor", [])]
    anchors += [a["zh"][:2] for a in lib.get("slots", {}).get("near_anchor", [])]
    return anchors


def load_weak_anchors() -> list[tuple[str, str]]:
    """强度为 weak 的尺度锚：锚物本身没有可放大的几何结构，实测会被画成散点。

    2026-11 三次真机出图，「墨点与橡皮屑当雕塑」全部失败（变成散点或树，从未立成雕塑），
    而「螺丝当纪念碑，螺母当基座」一次就成。差别不在措辞，在锚物有没有几何结构可放大。
    """
    lib = _load_lib()
    out: list[tuple[str, str]] = []
    for a in lib.get("slots", {}).get("scale_anchor", []):
        if a.get("strength") == "weak":
            out.append((a["zh"][:2], a.get("strength_note", "")))
    return out


def split_positive(text: str) -> str:
    """剥离负向词段，避免「负面词：水彩画」被当成风格冲突。

    大小写不敏感：英文内联前缀是 `Negative:`，若按区分大小写找，负面词会被当成
    正向内容——既撑大词数（E6 误报），也让负面词里的风格词触发 E4。
    """
    cut = len(text)
    low = text.lower()
    for marker in NEG_MARKERS:
        idx = low.find(marker.lower())
        if idx != -1:
            cut = min(cut, idx)
    return text[:cut]


def extract_candidates(raw: str) -> list[tuple[int, str]]:
    """优先按 ```text 代码块切分；无代码块则整篇按一段处理。"""
    blocks = re.findall(r"```(?:text)?\s*\n(.*?)```", raw, flags=re.S)
    if blocks:
        return [(i, b.strip()) for i, b in enumerate(blocks, 1) if b.strip()]
    return [(1, raw.strip())]


def check_one(idx: int, text: str, anchors: list[str], whole: str = "") -> list[dict]:
    found: list[dict] = []

    def add(level: str, code: str, msg: str) -> None:
        found.append({"block": idx, "level": level, "code": code, "message": msg})

    positive = split_positive(text)
    # 负向词与画幅常写在提示词块之外（forge.py 的老输出就是这种结构），按整篇判定；
    # 但块内自带负面词才是能直接用的——只有整篇有、块内没有，说明这段提示词复制走就会丢约束。
    scope = whole or text
    low_block, low_scope = text.lower(), scope.lower()
    has_neg_here = any(m in low_block for m in NEG_MARKERS)
    has_neg = has_neg_here or any(m in low_scope for m in NEG_MARKERS)

    # 英文提示词走精简口径：中文词表类规则不适用，只查长度与结构
    if not re.search(r"[\u4e00-\u9fff]", text):
        words = len(positive.split())
        if words < 10:
            add("error", "E5_TOO_SHORT", f"英文正向描述只有 {words} 词，少于 10，细节量不足")
        if words > 200:
            add("error", "E6_TOO_LONG", f"英文正向描述 {words} 词，超过 200，后半段权重会被稀释")
        if not has_neg:
            add("error", "E2_NO_NEGATIVE", "整段没有负向词（negative prompt / --no）")
        return found

    if not re.search(r"微缩|迷你|小人国|袖珍|miniature", positive, re.I):
        add("error", "E1_NO_SCALE_WORD", "正向描述里没有「微缩/迷你/小人国/袖珍」——模型会把场景画成正常尺寸")
    if not has_neg:
        add("error", "E2_NO_NEGATIVE", "整段没有负向词。微缩图最容易翻车的正是负面约束缺失")
    elif not has_neg_here:
        # 1.16.6：由 WARN 升为 ERROR（编号 W5 → E9）。
        # 理由：负面词写在块外时，用户整段复制必然漏掉，出图结果与「体检通过」的承诺不符。
        # 文档一直写「必须 0 error」，却把这条最常发生的漏留成 warn —— 等于承诺与判据不一致。
        add("error", "E9_NEG_NOT_IN_BLOCK",
            "这段提示词本身没有负面词（负面词写在文件别处）——整段复制必漏，必须内联进本条")
    if anchors and not any(a in positive for a in anchors):
        add("error", "E3_NO_SCALE_ANCHOR", "缺尺度锚（用苔藓/火柴/回形针/铅笔这类日常物做参照）——这是比例感的唯一可靠来源")
    for group_a, group_b, why in CONFLICTS:
        hit_a = [w for w in group_a if w in positive]
        hit_b = [w for w in group_b if w in positive]
        if hit_a and hit_b:
            add("error", "E4_STYLE_CONFLICT", f"{why}：{'、'.join(hit_a)} vs {'、'.join(hit_b)}")
    for mark, note in load_weak_anchors():
        if mark in positive:
            add("warn", "W6_WEAK_ANCHOR",
                f"尺度锚「{mark}…」属弱锚：锚物没有可放大的几何结构，实测只会被画成散点。"
                + (f"（{note}）" if note else "建议换有明确形状的物件，或把它写成「堆成塔／阶梯／桥」这类结构。"))
    for group_a, group_b, why in SHOT_LENS_WARNS:
        hit_a = [w for w in group_a if w in positive]
        hit_b = [w for w in group_b if w in positive]
        if hit_a and hit_b:
            add("warn", "W4_SHOT_LENS_CONFLICT", f"{'、'.join(hit_a)} vs {'、'.join(hit_b)} — {why}")
    # 人像精度：想要五官，但负面词字面禁止画脸 → 自相矛盾，出图必然是一张无脸人偶
    # 「想要」只在正向段里找：负面词里的「五官糊成一团」不能算作想要脸。
    wants_face = [w for w in FACE_WANT if w in positive]
    banned = [w for w in FACE_BAN if w in text]
    if wants_face and banned:
        add("error", "E8_FACE_CONTRADICTION",
            f"正向要「{'、'.join(wants_face)}」，负面词却写「{'、'.join(banned)}」——"
            "两条互相抵消，模型会给一张无脸人偶。要脸就把负面那条改成「真人摄影肖像」")
    elif wants_face and not any(m in positive for m in BUDGET_MARKS):
        add("warn", "W7_FACE_NO_BUDGET",
            "要了五官细节，却没写人像占画面多大——占比 <33% 时脸只有几十像素，写「精致五官」是空指令。"
            "补「人物占画面高度约三分之二」，或改用 figure=portrait 单独出一张")
    pose_hits = [w for w in POSE_COUNT_WORDS if w in positive]
    if pose_hits and any(m in positive for m in NEAR_COMPOSITION_MARKS):
        add("warn", "W8_FIGURE_POSE_COUNT",
            f"提示词里有「{'、'.join(pose_hits)}」却仍用 near 档「一个人＋街道纵深」构图——"
            "实测坐姿单人约 90px、双人并肩约 75px/人（旧人工口径），都会跑出 42-80px 五官可辨稳定区，或落进 80-124px 口径分叉带（v1.9.0）。"
            "预算表不适用，出图后按 visual-qa.md 量一次脸宽再定用途")
    length = len(positive)
    if length < MIN_LEN:
        add("error", "E5_TOO_SHORT", f"正向描述只有 {length} 字，少于 {MIN_LEN}，细节量不足")
    if length > MAX_LEN:
        add("error", "E6_TOO_LONG", f"正向描述 {length} 字，超过 {MAX_LEN}，后半段权重会被稀释")
    if not re.search(r"景深|微距|俯拍|仰拍|等距|移轴|视角|特写", positive):
        add("warn", "W1_NO_LENS", "没写镜头语言，微缩感会变弱")
    if not re.search(r"比例|画幅|3:4|1:1|16:9|9:16", scope):
        add("warn", "W2_NO_RATIO", "没写画幅比例，平台侧容易出成方图再被裁")
    # 分句只按逗号数。顿号是列举分隔（「眼睛、鼻子、嘴」是一个语义单元），
    # 把顿号也当断句会凭空多算两句——2026-11 人像档就因为这个被误报 W3。
    clauses = len([c for c in re.split(r"[，,]", positive) if c.strip()])
    if clauses > 18:
        add("warn", "W3_TOO_MANY_CLAUSES", f"{clauses} 个分句，堆砌过多会导致约束互相稀释")
    return found


def scan_risky(raw: str) -> list[dict]:
    out = []
    low = raw.lower()
    for term in RISKY_TERMS:
        if term.lower() in low:
            out.append({"block": 0, "level": "error", "code": "E7_RISKY_TERM",
                        "message": f"出现高风险词「{term}」：可能涉及第三方 IP 或规避平台标识义务"})
    return out


# ---------------------------------------------------------------- selftest

def _run(text: str, whole: str = "") -> list[dict]:
    anchors = load_anchors()
    out: list[dict] = []
    for idx, block in extract_candidates(text):
        out += check_one(idx, block, anchors, whole or text)
    return out


def _codes(findings: list[dict], level: str | None = None) -> list[str]:
    return [f["code"] for f in findings if level is None or f["level"] == level]


GOOD_ZH = (
    "纸艺分层拼贴微缩世界，白瓷茶杯内的东方水墨山水，留白与远山，全景交代整个世界的轮廓，"
    "墨点与橡皮屑当雕塑，阴天漫射光，无硬阴影，等距视角，无透视收敛，旧物怀旧的氛围，"
    "胶片质感，高清细节，氛围感。画幅 3:4。负面词：低分辨率，模糊，水印，文字，"
    "比例失真成大场景，卡通大眼"
)


def selftest() -> int:
    """自检：把规则当契约测一遍。改规则前先看这里会不会红。"""
    checks: list[tuple[str, bool, str]] = []

    def ok(name: str, cond: bool, detail: str = "") -> None:
        checks.append((name, cond, detail))

    f = _run(GOOD_ZH)
    ok("完整内联提示词无 error", not _codes(f, "error"), str(_codes(f, "error")))
    ok("块内自带负面词不报 E9", "E9_NEG_NOT_IN_BLOCK" not in _codes(f), str(_codes(f)))

    no_neg = GOOD_ZH.split("。负面词")[0] + "。画幅 3:4"
    f = _run(no_neg)
    ok("没有负面词判 E2", "E2_NO_NEGATIVE" in _codes(f, "error"), str(_codes(f, "error")))

    # 负面词写在文件别处（老结构）：1.16.6 起判 ERROR（原 WARN），见 E9 的注释
    f = _run(no_neg, whole=no_neg + "\n\n**负面词**：低分辨率，水印")
    ok("负面词只在别处时判 E9（1.16.6 起由警告升级为错误）",
       "E2_NO_NEGATIVE" not in _codes(f) and "E9_NEG_NOT_IN_BLOCK" in _codes(f, "error"), str(_codes(f)))

    f = _run(GOOD_ZH.replace("微缩世界", "精细场景"))
    ok("缺微缩词判 E1", "E1_NO_SCALE_WORD" in _codes(f, "error"), str(_codes(f, "error")))

    f = _run(GOOD_ZH.replace("墨点与橡皮屑当雕塑", "小装饰物点缀"))
    ok("缺尺度锚判 E3", "E3_NO_SCALE_ANCHOR" in _codes(f, "error"), str(_codes(f, "error")))

    f = _run("写实摄影风格的微缩世界，水彩画质感，苔藓团当树冠，等距视角，画幅 3:4。负面词：模糊")
    ok("正向内写实+水彩判 E4", "E4_STYLE_CONFLICT" in _codes(f, "error"), str(_codes(f, "error")))

    # 负面词里出现「水彩画」不能算风格冲突——这正是 split_positive 的职责
    f = _run("写实摄影风格的微缩世界，苔藓团当树冠，等距视角，画幅 3:4。负面词：水彩画，模糊")
    ok("负面词里的水彩画不判 E4", "E4_STYLE_CONFLICT" not in _codes(f), str(_codes(f)))

    f = _run("纸艺微缩世界，苔藓团当树冠，全景交代整个世界的轮廓，微距特写，画幅 3:4。负面词：模糊")
    ok("全景+微距是 warn 不是 error",
       "W4_SHOT_LENS_CONFLICT" in _codes(f, "warn") and "W4_SHOT_LENS_CONFLICT" not in _codes(f, "error"),
       str(_codes(f)))

    # 中景人物配俯拍：实测只剩头顶（T4 第一次生成的提示词就撞上了）。
    # 正向要中景、镜头给平铺 → 应报 W4；换成视平线镜头则不该报。
    f = _run("树脂手办微缩世界，苔藓团当树冠，几个人物走在街上，人物处于中景，占画面高度约三分之一，"
             "正俯视平铺构图，画幅 3:4。负面词：模糊")
    ok("中景人物配平铺判 W4", "W4_SHOT_LENS_CONFLICT" in _codes(f, "warn"), str(_codes(f)))
    f = _run("树脂手办微缩世界，苔藓团当树冠，几个人物走在街上，人物处于中景，占画面高度约三分之一，"
             "视平线高度的人眼视角，等效三十五毫米，画幅 3:4。负面词：模糊")
    ok("中景配视平线镜头不报 W4", "W4_SHOT_LENS_CONFLICT" not in _codes(f), str(_codes(f)))

    f = _run("```text\na tiny miniature world. Negative: blurry, noise.\n```")
    ok("英文过短判 E5", "E5_TOO_SHORT" in _codes(f, "error"), str(_codes(f, "error")))

    # 英文负面词若没被剥离，词数会被撑大，长提示词会误报 E6
    neg_heavy = ("```text\nA miniature world built as layered papercraft inside a teacup, macro close-up, "
                 "tilt-shift focus band, film grain, high detail, cinematic atmosphere.\n"
                 "Negative: " + ", ".join(["blurry"] * 220) + ".\n```")
    f = _run(neg_heavy)
    ok("英文负面词不撑大词数（不误报 E6）", "E6_TOO_LONG" not in _codes(f), str(_codes(f)))

    long_en = "```text\nA miniature world built as layered papercraft set inside a white porcelain teacup: " \
              + "very detailed " * 180 + "Negative: blurry.\n```"
    f = _run(long_en)
    ok("英文过长判 E6", "E6_TOO_LONG" in _codes(f, "error"), str(_codes(f, "error")))

    f = _run(GOOD_ZH)
    f += scan_risky(GOOD_ZH + "记得去水印")
    ok("高风险词判 E7", "E7_RISKY_TERM" in _codes(f, "error"), str(_codes(f, "error")))

    # 弱锚提示：库里当前的锚都已不是 weak，用注入的方式守住这条规则
    global load_weak_anchors
    _orig_weak = load_weak_anchors
    try:
        load_weak_anchors = lambda: [("墨点", "测试注入")]
        f = _run(GOOD_ZH)
        ok("弱锚触发 W6 提示", "W6_WEAK_ANCHOR" in _codes(f, "warn"), str(_codes(f)))
    finally:
        load_weak_anchors = _orig_weak

    f = _run("纸艺微缩世界，苔藓团当树冠，等距视角，胶片质感。负面词：模糊")
    ok("缺画幅提示 W2", "W2_NO_RATIO" in _codes(f, "warn"), str(_codes(f)))

    f = _run("纸艺微缩世界，" + "，".join(["细节"] * 24) + "，苔藓团当树冠，等距视角，画幅 3:4。负面词：模糊")
    ok("分句过多提示 W3", "W3_TOO_MANY_CLAUSES" in _codes(f, "warn"), str(_codes(f)))

    # ---- 人像精度三连（2026-11 实测：占比 7% 的脸只有 10x14 像素，五官根本不存在）----
    face_ok = ("树脂手办质感微缩世界，打开的怀表内的赛博街区，一个微缩人物的人像特写，四分之三侧脸，"
               "人物占画面高度约三分之二，眼睛、鼻子、嘴的轮廓清晰，表情可读，"
               "螺丝当纪念碑，螺母当基座，夜景散景光斑，中焦人像镜头，等效五十五毫米，"
               "背景柔和虚化，旧物怀旧的氛围，胶片质感。画幅 3:4。"
               "负面词：低分辨率，模糊，真人摄影肖像，无脸人偶，空白脸，五官糊成一团")
    f = _run(face_ok)
    ok("人像特写＋2/3 占比＋正确负面词：无 error", not _codes(f, "error"), str(_codes(f, "error")))
    ok("自家 portrait 输出不误报 W7", "W7_FACE_NO_BUDGET" not in _codes(f), str(_codes(f)))
    ok("「无脸人偶」不算禁止画脸（不误报 E8）",
       "E8_FACE_CONTRADICTION" not in _codes(f), str(_codes(f)))

    f = _run(face_ok.replace("真人摄影肖像", "真人面孔特写"))
    ok("负面词写「真人面孔特写」判 E8", "E8_FACE_CONTRADICTION" in _codes(f, "error"),
       str(_codes(f, "error")))

    f = _run(face_ok.replace("人物占画面高度约三分之二，", ""))
    ok("要五官但没写占比提示 W7", "W7_FACE_NO_BUDGET" in _codes(f, "warn"), str(_codes(f)))

    f = _run(face_ok.replace("中焦人像镜头，等效五十五毫米，背景柔和虚化", "等距视角，无透视收敛"))
    ok("人像特写配等距视角提示 W4", "W4_SHOT_LENS_CONFLICT" in _codes(f, "warn"), str(_codes(f)))

    sit_near = ("树脂手办质感微缩世界，打开的怀表内的赛博街区，中景，一个人物坐在街边石阶上，"
               "身后是整条街的纵深，人物占画面高度约五分之一，脸转向镜头，眼睛、鼻子、嘴的轮廓清晰，"
               "螺丝当纪念碑，螺母当基座，中焦人像镜头，等效五十五毫米，胶片质感。画幅 3:4。"
               "负面词：低分辨率，模糊，真人摄影肖像")
    f = _run(sit_near)
    ok("坐姿＋near 构图提示 W8", "W8_FIGURE_POSE_COUNT" in _codes(f, "warn"), str(_codes(f)))
    f = _run(sit_near.replace("一个人物坐在街边石阶上", "一个人物站在街道中段"))
    ok("站立单人 near 不误报 W8", "W8_FIGURE_POSE_COUNT" not in _codes(f), str(_codes(f)))

    passed = sum(1 for _, c, _ in checks if c)
    for name, cond, detail in checks:
        print(f"[{'ok  ' if cond else 'FAIL'}] {name}" + (f"  <- {detail}" if not cond and detail else ""))
    print(f"\nselftest {passed}/{len(checks)}")
    return 0 if passed == len(checks) else 1


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        raise SystemExit(selftest())
    ap = argparse.ArgumentParser(description="微缩世界提示词体检")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", help="提示词文件（建议直接用 forge.py 输出）")
    src.add_argument("--text", help="直接传入一段提示词")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    raw = pathlib.Path(args.file).read_text(encoding="utf-8") if args.file else args.text
    if not raw or not raw.strip():
        print("[error] 输入为空", file=sys.stderr)
        raise SystemExit(2)

    anchors = load_anchors()
    findings: list[dict] = []
    for idx, block in extract_candidates(raw):
        findings += check_one(idx, block, anchors, raw)
    findings += scan_risky(raw)

    errors = [f for f in findings if f["level"] == "error"]
    warns = [f for f in findings if f["level"] == "warn"]

    if args.json:
        print(json.dumps({"errors": len(errors), "warnings": len(warns),
                          "findings": findings, "pass": not errors},
                         ensure_ascii=False, indent=2))
    else:
        if not findings:
            print("[pass] 未发现问题")
        for f in findings:
            tag = "error" if f["level"] == "error" else "warn "
            print(f"[{tag}] 块{f['block']} {f['code']} — {f['message']}")
        print(f"\n合计：{len(errors)} error / {len(warns)} warn → "
              f"{'不通过，先修再出图' if errors else '通过'}")
    raise SystemExit(1 if errors else 0)


if __name__ == "__main__":
    main()
