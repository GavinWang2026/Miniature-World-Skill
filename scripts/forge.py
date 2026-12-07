#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""微缩世界配方编译器：把槽位确定性拼装成可直接投喂的生图提示词组。

只做拼装，不做创作。词库在 references/recipe-library.json，
同参数 + 同 seed 必得同输出，便于系列一致性与回归。

用法：
  python3 scripts/forge.py list
  python3 scripts/forge.py list --slot vessel
  python3 scripts/forge.py build --theme forestvalley --vessel cloche --count 6
  python3 scripts/forge.py build --theme fruitkingdom --vessel bookcut --mode figure --ratio 3:4 --json
"""

from __future__ import annotations

import argparse
import json
import pathlib
import random
import sys

LIB_PATH = pathlib.Path(__file__).resolve().parent.parent / "references" / "recipe-library.json"
SLOT_ORDER = ["vessel", "theme", "material", "light", "lens", "mood", "scale_anchor", "near_anchor", "shot", "figure"]
REQUIRED = ["vessel", "theme"]

# 全景类分镜与微距类镜头互斥（qa_check 的 W4_SHOT_LENS_CONFLICT）。
# 2026-11 实测：同时要「交代整个世界」和「微距特写」时模型只兑现一个，全景被丢掉。
# 选型阶段就避开，别让默认配方自带警告。
WIDE_SHOTS = {"establish"}
CLOSE_LENS = {"macroclose", "macroaerial"}


def fail(msg: str, code: int = 2) -> None:
    print(f"[error] {msg}", file=sys.stderr)
    raise SystemExit(code)


def load_library(path: pathlib.Path = LIB_PATH) -> dict:
    if not path.exists():
        fail(f"找不到词库 {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(f"词库 JSON 解析失败：{exc}")


def resolve(lib: dict, slot: str, value: str | None) -> dict:
    """按 id 或中文片段解析槽位值；留空时取该槽位第一项（确定性默认）。"""
    pool = lib["slots"][slot]
    if value is None:
        return pool[0]
    key = value.strip()
    for item in pool:
        if item["id"] == key:
            return item
    hits = [i for i in pool if key and key in i["zh"]]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        ids = "、".join(i["id"] for i in pool)
        fail(f"槽位 {slot} 没有匹配「{key}」。可选：{ids}")
    fail(f"槽位 {slot} 的「{key}」有多个匹配：{'、'.join(i['id'] for i in hits)}")


def build_negatives(lib: dict, model_key: str, extra: list[str]) -> tuple[list[str], str]:
    layers = lib["negative_layers"]
    words: list[str] = []
    for layer in ("quality", "structure", "content", "style"):
        for w in layers[layer]:
            if w not in words:
                words.append(w)
    for w in extra:
        w = w.strip()
        if w and w not in words:
            words.append(w)
    if lib["models"][model_key]["negative_support"] == "param_no":
        return words, "负向词改用 --no 参数传入，不要塞进正向描述。"
    if lib["models"][model_key]["negative_support"] == "separate_field":
        return words, "负向词填独立 negative prompt 输入框，不要混入正向提示词。"
    return words, "负向词已内联在下方提示词末尾（`负面词：…`），整段复制，不要只复制前半段。"


def build_negatives_en(lib: dict, extra: list[str]) -> list[str]:
    """英文侧负面词。中文负面词塞进英文提示词或 Midjourney 的 --no 里基本无效，必须另取一套。

    negative_layers_en 与 negative_layers 逐位对应；用户自定义的 --negative 原样追加（中英不限）。
    """
    layers = lib.get("negative_layers_en") or {}
    words: list[str] = []
    for layer in ("quality", "structure", "content", "style"):
        for w in layers.get(layer, []):
            if w not in words:
                words.append(w)
    for w in extra:
        w = w.strip()
        if w and w not in words:
            words.append(w)
    return words


def frame_height(ratio: str, long_edge: int) -> int:
    """画面高度像素。长边由用户给定；横版画幅的高是短边。"""
    try:
        w, h = (int(x) for x in ratio.split(":"))
    except ValueError:
        fail(f"画幅格式应为 宽:高，收到「{ratio}」")
    return int(long_edge) if h >= w else int(round(long_edge * h / w))


def face_budget(lib: dict, ratio: str, long_edge: int, occupy: float) -> dict:
    """把人像「糊不糊」从审美问题算成算术问题。

    2026-11 实测：1024x1536 全景点里人像体高 107px、头 14px、脸 10x14px。
    裁出头部最近邻放大 14 倍后，整颗头就是发际线 + 一块肤色平面，没有任何眼鼻口——
    因为脸在这张图里只有 140 个像素，物理上装不下五官。所以本函数在**出图前**就把
    预算摊开：脸宽低于 22px 时提示词里写「精致五官」是空指令，写多少字都不会长出来。

    量纲警告（v1.8.0）：本函数输出的是旧公式估算值，与统一口径 face_box_px 不是同一把尺子。
    thresholds 里的 12/22/60 只用于「下单前判断值不值得出这一张」，禁止拿去套出图后判读线；
    验收按 SKILL.md 的 v1.11.0 双口径表（16/42/80/124，含 80-124px 口径分叉带）；
    所有阈值按 ±8% 区间读（矩形框相对关键点框 sd 3.92%）。
    """
    c = lib["figure_budget"]["constants"]
    if not occupy:
        return {"figure_px": 0, "head_px": 0, "face_px": 0.0, "verdict": "无人像"}
    body = frame_height(ratio, long_edge) * occupy
    head = body / c["head_ratio"]
    face = head * c["face_width_ratio"]
    verdict = lib["figure_budget"]["thresholds"][-1]["verdict"]
    for t in lib["figure_budget"]["thresholds"]:
        if face < t["face_px_lt"]:
            verdict = t["verdict"]
            break
    return {"figure_px": round(body), "head_px": round(head), "face_px": round(face, 1), "verdict": verdict}


def apply_figure_negatives(lib: dict, words: list[str], en_words: list[str], figure_id: str) -> tuple[list[str], list[str]]:
    """按人像档位切换负面词。

    只有 portrait 档需要追加「无脸人偶」之类——此时我们要脸，模型却习惯把小尺寸人形
    画成无面人偶。mid / silhouette 绝不能加：中景本就该轻微虚焦，加了反而变塑料模特。
    """
    cond = lib.get("negative_conditional") or {}
    if figure_id != "portrait":
        return words, en_words
    words = list(words) + [w for w in cond.get("no_face", []) if w not in words]
    en_words = list(en_words) + [w for w in cond.get("no_face_en", []) if w not in en_words]
    return words, en_words


def _dedupe(parts: list[str], sep: str) -> str:
    """把各槽位的值拆成最小短语后去重保序。

    为什么要有这一步：lens 槽位自带景深词（macroclose = 「微距特写，浅景深」/ "macro close-up,
    shallow depth of field"），delivery_modes 的收尾词也带一遍（「胶片质感，浅景深，高清细节」）。
    两个槽位在设计上互不知情，直接拼接就会把同一句写两遍。2026-11 真机出图时在提示词里
    数出 `shallow depth of field` 出现两次——重复修饰词会稀释权重，模型反而弱化景深。
    注意必须拆到最小短语：只按槽位整体比对是查不出来的，「微距特写，浅景深」与
    「胶片质感，浅景深」作为整段并不相等。
    """
    out: list[str] = []
    for chunk in parts:
        for p in (x.strip() for x in chunk.split(sep)):
            if p and p not in out:
                out.append(p)
    return sep.join(out)


def compose_zh(lib, mode, material, vessel, theme, shot, anchor, light, lens, mood, figure=None) -> str:
    parts = [
        f"{material['zh']}微缩世界",
        f"{vessel['zh']}内的{theme['zh']}",
        shot["zh"],
    ]
    if figure and figure.get("face_level") not in (None, "na", "none"):
        # 只在「允许出现五官」的档位才写人像描述。剪影档写「不刻画面部」是必要约束，
        # 但中景档写「面部轻微虚焦」比硬求五官更讨巧——模型画不清时，虚焦是合理交代。
        parts.append(figure["zh"])
    parts += [
        anchor["zh"],
        light["zh"],
        lens["zh"],
        f"{mood['zh']}的氛围",
        lib["delivery_modes"][mode]["zh_suffix"],
    ]
    return _dedupe(parts, "，")


def _article(word: str) -> str:
    """a / an 的正确冠词。旧版硬编码 a，出过 "a open pocket watch"、"a hourglass"。"""
    return "an" if word[:1].lower() in "aeiou" else "a"


def compose_en(lib, mode, material, vessel, theme, shot, anchor, light, lens, mood, figure=None) -> str:
    parts = [
        f"A miniature world built as {material['en']}",
        f"set inside {_article(vessel['en'])} {vessel['en']}: {theme['en']}",
        shot["en"],
    ]
    if figure and figure.get("face_level") not in (None, "na", "none"):
        parts.append(figure["en"])
    parts += [
        anchor["en"],
        light["en"],
        lens["en"],
        f"{mood['en']} mood",
        lib["delivery_modes"][mode]["en_suffix"].rstrip("."),
    ]
    body = _dedupe(parts, ", ")
    return body + "."


NEG_INLINE_PREFIX = "负面词："
NEG_INLINE_PREFIX_EN = "Negative: "


def paste_zh(prompt: str, neg_words: list[str], model: dict) -> str:
    """返回「可直接整段粘贴」的中文提示词：内联模型把负面词并进末尾。

    为什么要有这一步：markdown 里负面词是独立一行（`**负面词**：…`），用户复制中文
    提示词时极易只复制代码块，把负面词整段丢掉；而豆包/即梦本来就是靠提示词内联表达
    负向约束的。2026-11 真机出图时我按 `--json` 的 prompt_zh 发图，负面词全丢，
    qa_check 因为扫全篇仍判通过——文案说「内联在末尾」、实现却是另起一行，这个不一致
    吃了一次哑巴亏。midjourney（--no）与 sdxl（独立输入框）不内联，各走各的通道。
    """
    if model.get("negative_support") != "prompt_inline" or not neg_words:
        return prompt
    if NEG_INLINE_PREFIX in prompt:
        return prompt
    return prompt.rstrip("。.") + "。" + NEG_INLINE_PREFIX + "，".join(neg_words)


def paste_en(prompt: str, neg_words: list[str], model: dict) -> str:
    if model.get("negative_support") != "prompt_inline" or not neg_words:
        return prompt
    if NEG_INLINE_PREFIX_EN in prompt:
        return prompt
    return prompt.rstrip(".") + ". " + NEG_INLINE_PREFIX_EN + ", ".join(neg_words) + "."


def series_name(vessel: dict, theme: dict) -> str:
    short = theme["zh"].split("，")[0]
    return f"《{vessel['zh']}里的{short}》"


def plan_variants(lib: dict, count: int, seed: int, fixed: dict) -> list[dict]:
    """生成 count 条变体：世界观（载体+母题+材质）固定，分镜/光线/镜头/尺度锚轮转。"""
    rng = random.Random(seed)
    dims = {
        # 人物专用分镜（人像特写/人物中景）不进轮转池：全景组里抽到它就会出一张
        # 「没有人的人像特写」。2026-11 实测 --with-portrait --count 3 时踩到过。
        "shot": [s for s in lib["slots"]["shot"] if not s.get("only_with_figure")],
        "light": lib["slots"]["light"],
        # 人像专用镜头（55mm 人像 / 35mm 街拍）同样不进轮转池：给纯景配 55mm 人像镜头
        # 会把风景拍成一堵墙。2026-11 回归时抓到——默认配方抽到了 portraitlens。
        "lens": [l for l in lib["slots"]["lens"] if not l.get("only_with_figure")],
        "scale_anchor": lib["slots"]["scale_anchor"],
        "mood": lib["slots"]["mood"],
    }
    for d in dims.values():
        rng.shuffle(d)
    shot_locked = "shot" in fixed          # 用户显式指定分镜时，不被「首帧锁全景」覆盖
    establish = next(s for s in lib["slots"]["shot"] if s["id"] == "establish")
    out, seen = [], set()
    for i in range(count):
        pick = {k: (fixed.get(k) or pool[i % len(pool)]) for k, pool in dims.items()}
        if i == 0 and not shot_locked:
            # 第一张固定为全景交代：先锁世界观，再逐步推进分镜
            pick["shot"] = establish
        sig = tuple(sorted((k, v["id"]) for k, v in pick.items()))
        if sig in seen and not shot_locked:
            pick["shot"] = [s for s in dims["shot"] if s["id"] != pick["shot"]["id"]][0]
        # ── 全景交代 × 微距镜头：在选型阶段就拆开 ──
        # qa_check 的 W4 报的就是这个组合，实测（2026-11）模型只兑现其中一个、丢掉全景。
        # v1.11.0 之前默认配方会随机抽到它，用户按文档跑第一条命令就吃一条 warn；
        # 默认路径不该自带警告，所以这里主动换镜头。
        # 只有用户没显式给 --lens 时才换：显式指定是意图，交给 qa_check 报 warn 提醒即可。
        if "lens" not in fixed and pick["shot"]["id"] in WIDE_SHOTS \
                and pick["lens"]["id"] in CLOSE_LENS:
            wide = [l for l in dims["lens"] if l["id"] not in CLOSE_LENS]
            if wide:
                pick["lens"] = wide[i % len(wide)]
        sig = tuple(sorted((k, v["id"]) for k, v in pick.items()))
        seen.add(sig)
        out.append(pick)
    return out


def render_markdown(series, plan, lib, model_key, mode, ratio, neg_words, neg_hint,
                    neg_en=None, vary_light=False, long_edge=1536) -> str:
    model = lib["models"][model_key]
    neg_en = neg_en or neg_words
    lines = [
        f"## 系列名：{series}",
        "",
        f"- 交付形态：{lib['delivery_modes'][mode]['desc']}",
        f"- 目标模型：{model['label']}",
        f"- 画幅：{ratio}（{lib['ratios'].get(ratio, '自定义')}）　长边：{long_edge}px",
        f"- 图数：{len(plan)}　系列一致性锚点：载体 / 母题 / 材质 / 光线四项锁定"
        + ("" if vary_light else "（默认锁光；要冷暖对比加 --vary-light）"),
        "",
        f"> 负向词处理：{neg_hint}",
        "",
    ]
    for idx, p in enumerate(plan, 1):
        b = face_budget(lib, ratio, long_edge, p["figure"].get("occupy", 0.0))
        # 负面词按人像档位逐张切换：只有 portrait 那张要「无脸人偶」，
        # 全景点跟着加也无害，但中景加了会把小人画成塑料模特。
        item_neg, item_neg_en = apply_figure_negatives(lib, neg_words, neg_en, p["figure"]["id"])
        figure_line = (
            f"- 人像档位：{p['figure']['id']}（占画面高度 {p['figure'].get('occupy', 0):.0%}）"
            f"　预计体高 {b['figure_px']}px / 头 {b['head_px']}px / 脸宽 {b['face_px']}px → **{b['verdict']}**"
        )
        # 占比是软约束：实测要 33% 给 10%、要 66% 给到溢出画框。预算表按「要求值」算，
        # 实际出图常对不上，所以把偏离写在每张图上，别让人拿预算表当保证。
        drift = lib["figure_budget"].get("occupancy_drift", {}).get("measured", [])
        for dm in drift:
            try:
                asked = float(dm["asked"])
            except (TypeError, ValueError):
                continue
            if abs(asked - p["figure"].get("occupy", 0)) < 1e-6:
                got = dm.get("actual_frac")
                if isinstance(got, (int, float)):
                    # 偏离有方向：中景实测偏小（脸更小），人像特写实测偏大（脸更大、甚至溢出画框）
                    fair = got / asked if asked else 1.0
                    sign = "偏小" if fair < 0.9 else ("偏大" if fair > 1.1 else "接近")
                    scaled = b["face_px"] * fair
                    figure_line += (f"\n- ⚠ 但这是要求值：实测同档位模型给到 {got:.0%}（{dm['sample']}）——"
                                    f"{sign}，按实测折算脸宽约 {scaled:.0f}px，判读以折算值为准")
        # 没有人物时不出这一行：默认配方（figure=none）的输出要和 v1.5 及以前逐字一致，
        # 多一行「人像档位 none · 无人像」只是噪音。
        head = [f"### 第 {idx} 张 · {p['shot']['zh']}", ""]
        if p["figure"].get("occupy", 0):
            head += [figure_line, ""]
        lines += head + [
            "**中文提示词**",
            "",
            "```text",
            paste_zh(compose_zh(lib, mode, p["material"], p["vessel"], p["theme"],
                                p["shot"], p["scale_anchor"], p["light"], p["lens"], p["mood"],
                                p["figure"]),
                     item_neg, model),
            "```",
            "",
            "**英文提示词**",
            "",
            "```text",
            paste_en(compose_en(lib, mode, p["material"], p["vessel"], p["theme"],
                                p["shot"], p["scale_anchor"], p["light"], p["lens"], p["mood"],
                                p["figure"]),
                     item_neg_en, model),
            "```",
            "",
            f"**负面词**：{'，'.join(item_neg)}",
            "",
        ]
        if p["figure"].get("occupy", 0) and b["face_px"] < 22:
            lines += [
                f"> ⚠ 预算估算只有 {b['face_px']}px 宽的脸，按旧公式量级只能读出朝向，写「精致五官」不会长出五官。"
                "注意这是预算口径，不是 v1.8.0 统一口径；出图后按 references/口径示意框.png 实测再定用途。"
                "要看清脸就单独出一张 `--figure portrait`（占比 66%），别在这一张上反复重试。",
                "",
            ]
    lines += ["**参数建议**", "", f"- {model['param_hint']}"]
    if model["negative_support"] == "param_no":
        lines.append(f"- `--no {' '.join(neg_en)}`　`--ar {ratio}`　`--style raw`　`--s 100`")
    lines += [
        f"- 画幅：{ratio}",
        f"- 商用提示：{model['commercial_note']}",
        "",
        "**交付前**：跑 `python3 scripts/qa_check.py --file <存下的提示词>.md`，再按 references/visual-qa.md 人工过一遍出图。",
        "",
    ]
    return "\n".join(lines)


def cmd_budget(args) -> None:
    lib = load_library(pathlib.Path(args.library) if args.library else LIB_PATH)
    ratios = [args.ratio] if args.ratio else ["3:4", "1:1", "16:9"]
    edges = [args.long_edge] if args.long_edge else [1536, 2048, 4096]
    figures = lib["slots"]["figure"]
    if args.figure:
        figures = [resolve(lib, "figure", args.figure)]
    c = lib["figure_budget"]["constants"]
    print(f"\n人像像素预算（体高 = 画面高×占比；头高 = 体高/{c['head_ratio']}；"
          f"脸宽 = 头高×{c['face_width_ratio']}）\n")
    for ratio in ratios:
        for edge in edges:
            print(f"[{ratio} · 长边 {edge}px · 画面高 {frame_height(ratio, edge)}px]")
            print(f"  {'档位':<12}{'占比':>6}{'体高':>8}{'头高':>8}{'脸宽':>8}   判定")
            for f in figures:
                b = face_budget(lib, ratio, edge, f.get("occupy", 0.0))
                print(f"  {f['id']:<12}{f.get('occupy', 0):>6.0%}{b['figure_px']:>8}"
                      f"{b['head_px']:>8}{b['face_px']:>8.1f}   {b['verdict']}")
            print()
    band = "；".join(f"<{int(t['face_px_lt'])}px {t['verdict']}" if t["face_px_lt"] < 1e8
                     else f">={int(prev)}px {t['verdict']}"
                     for prev, t in zip([0] + [x["face_px_lt"] for x in lib["figure_budget"]["thresholds"]],
                                        lib["figure_budget"]["thresholds"]))
    print(f"读法（预算口径，不可用于验收）：{band}（中间区段见词库 thresholds 的 meaning）")
    print("读数精度：脸宽绝对值 ±8px；旧版「±2%」不成立。预算只定量级，成图后必须量一次。")
    print("⚠ 量纲：上表是预算公式估算值，不可直接套 v1.11.0 统一口径判读线。")
    print("  验收判读线（face_box_px）：检测不召回/<16 色块 | 16-31 朝向 | 28.7-42 过渡带 | 42-80 五官可辨 | 80-124 口径分叉带 | >=124 主图级。")
    print("  分叉带含义：宽口径判主图级、严口径判五官可辨；报价取保守侧（SKILL.md 判读线表）。")
    print("  阈值按 ±8% 区间读：矩形框相对关键点框 sd 3.92%、最大 +14.7%，80 与 86px 不是分档依据。")
    print("  判级只用 face_box_px + 保守侧。v1.11.0 已回测：A/B/C 三项与运算准确率 0.79，低于单一 >=80px 的 0.97，勿当判级器。")
    ms = lib["figure_budget"].get("mid_band_samples") or []
    if ms:
        print("历史锚点（旧人工口径，仅供方向参考，v1.8.0 起不用于验收）：" + "、".join(f"{m['file']} 脸{m['face_px']}px" for m in ms))
        print("（上表是预算公式的要求值，实测会偏离；下面这条才是真正要记的规律）")
    cl = lib["figure_budget"].get("composition_lever") or {}
    if cl.get("implication"):
        print(f"\n{cl['claim']}")
        print(f"→ {cl['implication']}")
    print("\n产线用法：全景组用 none/silhouette；想看清脸又不要大特写用 near；"
          "主图用 half（先出两张取低值，同提示词可差 2 倍）；封面级特写用 portrait，写胸像时补「人物在容器内」。")
    print("注意：near 预算 34px 只是单次实测；第六批 9 张落在 34–78px、第七批 11 次重复 45.5±7.8px（CV 17.1%），第八批确认该口径 A/B 双通道一致。第九批：同一提示词 H1/G9 出图差 2.08×（264 vs 127px）——报价至少出两张取低值。")
    print("提「占比」而不是提分辨率：本通道给不了更高分辨率（2048x3072 不支持，2048x2048 高画质超文件上限）。")
    drift = lib["figure_budget"].get("occupancy_drift", {})
    if drift.get("measured"):
        m = "、".join(f"要 {d['asked']} 实得 {d['actual']}" for d in drift["measured"])
        print(f"注意：占比是软约束，模型按构图自己定尺度（实测：{m}）——")
        print("　　　要脸够大必须靠构图：单独一张、只放人像、视平线高度。")


def cmd_deliver(args) -> None:
    """把原图量到的 face_box_px 换算到投放尺寸，并按投放口径判档。

    v1.13.0 起：识别档跟的是**投放后**的脸宽，不是原图脸宽。
    原图 1024 宽量到 127px，投放到 750 宽之后只剩 93px，掉出主图级。
    """
    lib = load_library(pathlib.Path(args.library) if args.library else LIB_PATH)
    dc = lib.get("delivery_caliber") or {}
    bands = dc.get("thresholds") or []

    def verdict(px: float) -> str:
        for t in bands:
            if px < t["face_px_lt"]:
                return t["verdict"]
        return bands[-1]["verdict"] if bands else "?"

    rows = []
    for dw in args.deliver_width:
        scale = dw / args.native_width
        eff = args.face_px * scale
        need = None
        floor = dc.get("main_image_floor_delivered_px")
        if floor:
            need = floor / scale
        rows.append({
            "deliver_width": dw,
            "scale": round(scale, 4),
            "effective_face_px": round(eff, 1),
            "band": verdict(eff),
            "native_needed_for_main_image": round(need, 1) if need else None,
        })

    if args.json:
        print(json.dumps({
            "native_face_px": args.face_px,
            "native_width": args.native_width,
            "native_band": verdict(args.face_px),
            "rows": rows,
            "note": "有效脸宽 = 原图 face_box_px × 投放宽度/原图宽度；档位按投放口径读数，不是原图口径",
        }, ensure_ascii=False, indent=1))
        return

    print(f"\n原图量到 face_box_px = {args.face_px:g}（原图宽 {args.native_width}）→ 原图口径判 {verdict(args.face_px)}")
    print(f"  {'投放宽':>7}{'比例':>8}{'投放后脸宽':>11}   投放口径判档")
    for r in rows:
        print(f"  {r['deliver_width']:>7}{r['scale']:>8.3f}{r['effective_face_px']:>11.1f}   {r['band']}")
    if rows and rows[0]["native_needed_for_main_image"]:
        need_txt = "、".join(
            f"投 {r['deliver_width']} 宽需原图 ≥{r['native_needed_for_main_image']:g}px" for r in rows)
        print(f"\n要投放后仍是主图级：{need_txt}")
    print("依据：v1.14.0 投放实验，25 张可测图 × 4 规格（375/750/1200/1500），40 张匿名盲判读。")
    print("门槛必须量在投放图上：在原图上量完直接套 ≥124，会把 91–95px 的投放脸当主图级。")
    print("像素必要不充分：≥122px 的 12 张里仍有 4 张判「五官可辨」，都是暗部或逆光。")
    print("1200 与 2 倍图：算术上脸更大，但判读通道会把大图等比缩到自己的画布，测不出差别——结论悬置，别引用也别反驳。")


def cmd_list(args) -> None:
    lib = load_library(pathlib.Path(args.library) if args.library else LIB_PATH)
    slots = [args.slot] if args.slot else SLOT_ORDER
    for slot in slots:
        if slot not in lib["slots"]:
            fail(f"没有槽位 {slot}。可选：{'、'.join(SLOT_ORDER)}")
        print(f"\n## {slot}（{len(lib['slots'][slot])} 项）")
        for item in lib["slots"][slot]:
            note = f" — {item['note']}" if item.get("note") else ""
            print(f"  {item['id']:<14} {item['zh']}{note}")
    models_desc = "、".join("{}（{}）".format(k, v["label"]) for k, v in lib["models"].items())
    print("\nmodels: " + models_desc)


def cmd_build(args) -> None:
    lib = load_library(pathlib.Path(args.library) if args.library else LIB_PATH)
    if args.count < 1:
        fail("--count 至少为 1")
    if args.model not in lib["models"]:
        fail(f"未知模型 {args.model}。可选：{'、'.join(lib['models'])}")
    if args.mode not in lib["delivery_modes"]:
        fail(f"未知形态 {args.mode}。可选：{'、'.join(lib['delivery_modes'])}")
    if args.ratio not in lib["ratios"]:
        print(f"[warn] 画幅 {args.ratio} 不在常用表内，按自定义处理", file=sys.stderr)

    fixed = {
        "vessel": resolve(lib, "vessel", args.vessel),
        "theme": resolve(lib, "theme", args.theme),
        "material": resolve(lib, "material", args.material),
    }
    for slot in ("shot", "light", "lens", "mood"):
        val = getattr(args, slot)
        if val is not None:
            fixed[slot] = resolve(lib, slot, val)
    if args.anchor:
        fixed["scale_anchor"] = resolve(lib, "scale_anchor", args.anchor)
    if args.figure:
        fixed["figure"] = resolve(lib, "figure", args.figure)

    plan = plan_variants(lib, args.count, args.seed, fixed)
    none_fig = next(f for f in lib["slots"]["figure"] if f["id"] == "none")
    for p in plan:
        for k, v in fixed.items():
            p[k] = v
        p.setdefault("figure", none_fig)   # 未指定 = 无人，与 v1.5 及以前完全一致
    # 系列一致性：光线是色温的唯一来源。2026-11 实测——锁载体/母题/材质、放开光线轮转，
    # 同一配方出的 4 张分别是冷蓝/灰白/明亮/暖金，放一起完全不像一套。所以默认锁光，
    # 变化交给分镜与镜头（这两项不改变整体调性）。要冷暖对比请显式 --vary-light。
    light_locked = args.count > 1 and not args.vary_light and args.light is None
    if light_locked:
        keep = plan[0]["light"]
        for p in plan:
            p["light"] = keep
    if args.with_portrait:
        # 全景组 + 1 张人像特写。人像精度是像素预算问题，改提示词没用：
        # 占比 8% 的脸约 14px，占比 66% 实测约 200px（旧公式算成 97px，已被实测推翻）。人像必须单开一张。
        if fixed.get("figure", {}).get("id") == "portrait":
            print("[warn] 已指定 --figure portrait，--with-portrait 忽略", file=sys.stderr)
        else:
            portrait = next(f for f in lib["slots"]["figure"] if f["id"] == "portrait")
            pshot = next(s for s in lib["slots"]["shot"] if s["id"] == "figureportrait")
            extra = dict(plan[-1])
            extra.update({"figure": portrait, "shot": pshot,
                          "light": plan[0]["light"]})   # 人像也要跟系列同色温
            plan.append(extra)
    neg_words, neg_hint = build_negatives(lib, args.model, args.negative or [])
    neg_en = build_negatives_en(lib, args.negative or [])
    series = series_name(fixed["vessel"], fixed["theme"])

    # 人像档的配套镜头：俯拍四十五度 / 等距 / 正俯平铺会把「人像特写」拍成棋盘上的棋子。
    # 用户没显式指定时，替他把分镜与镜头换成能出人像的组合，别让他靠反复重试去撞。
    # 近景档的分镜：portrait（头部特写）与 half（半身）共用同一套镜头与近场锚。
    near_shots = {"portrait": "figureportrait", "half": "figurehalf", "near": "figurenear"}
    near_shot_map = {k: next(s for s in lib["slots"]["shot"] if s["id"] == v)
                     for k, v in near_shots.items()}
    portrait_lens = next(l for l in lib["slots"]["lens"] if l["id"] == "portraitlens")
    # 中景同理但更轻：33% 占比时脸约 48px，只有站在人的高度平视才拍得到，
    # 正俯视平铺只剩头顶，微距航拍会把一排人压成棋盘上的棋子。
    mid_lens = next((l for l in lib["slots"]["lens"] if l["id"] == "streetlens"), None)
    near_anchors = lib["slots"].get("near_anchor") or []
    for i, p in enumerate(plan):
        fid = p["figure"]["id"]
        if fid == "mid":
            if p["shot"].get("only_with_figure"):
                print("[warn] 分镜是人物专用分镜，但人像档位是 mid（33%）——脸约 48px，"
                      "不耐放大。要近景请改 --figure half 或 portrait", file=sys.stderr)
            if args.lens is None and mid_lens:
                p["lens"] = mid_lens
            continue
        if fid not in near_shot_map:
            if p["shot"].get("only_with_figure"):
                print("[warn] 分镜选了人像专用分镜，但人像档位是 "
                      f"{fid}——这张会没有人。加 --figure portrait", file=sys.stderr)
            continue
        want_shot = near_shot_map[fid]
        if args.shot is None and p["shot"]["id"] != want_shot["id"]:
            p["shot"] = want_shot
        if args.lens is None:
            p["lens"] = portrait_lens
        # 近景不能沿用全景锚：「花瓣当小船」在脸的特写里只是抢戏的无关道具。
        # 换成近场锚——同样是日常物，但它作为背景/头顶/脚下的巨大结构在场，
        # 既守住比例感，又不占用脸部位置。用户显式 --anchor 时不覆盖。
        if args.anchor is None and near_anchors:
            p["scale_anchor"] = near_anchors[i % len(near_anchors)]

    if args.json:
        payload = {
            "series": series,
            "mode": args.mode,
            "model": args.model,
            "ratio": args.ratio,
            "long_edge": args.long_edge,
            "seed": args.seed,
            "negatives": neg_words,
            "negative_handling": neg_hint,
            "negative": neg_words,
            "items": [
                {
                    "index": i,
                    "shot": p["shot"]["id"],
                    "figure": p["figure"]["id"],
                    "budget": face_budget(lib, args.ratio, args.long_edge, p["figure"].get("occupy", 0.0)),
                    "prompt_zh": compose_zh(lib, args.mode, p["material"], p["vessel"], p["theme"],
                                            p["shot"], p["scale_anchor"], p["light"], p["lens"],
                                            p["mood"], p["figure"]),
                    "prompt_en": compose_en(lib, args.mode, p["material"], p["vessel"], p["theme"],
                                            p["shot"], p["scale_anchor"], p["light"], p["lens"],
                                            p["mood"], p["figure"]),
                    "paste_zh": paste_zh(compose_zh(lib, args.mode, p["material"], p["vessel"],
                                                   p["theme"], p["shot"], p["scale_anchor"],
                                                   p["light"], p["lens"], p["mood"], p["figure"]),
                                         apply_figure_negatives(lib, neg_words, neg_en, p["figure"]["id"])[0],
                                         lib["models"][args.model]),
                    "negative_en": apply_figure_negatives(lib, neg_words, neg_en, p["figure"]["id"])[1],
                    "paste_en": paste_en(compose_en(lib, args.mode, p["material"], p["vessel"],
                                                    p["theme"], p["shot"], p["scale_anchor"],
                                                    p["light"], p["lens"], p["mood"], p["figure"]),
                                         apply_figure_negatives(lib, neg_words, neg_en, p["figure"]["id"])[1],
                                         lib["models"][args.model]),
                    "slots": {k: p[k]["id"] for k in ("vessel", "theme", "material", "shot",
                                                      "scale_anchor", "light", "lens", "mood",
                                                      "figure")},
                }
                for i, p in enumerate(plan, 1)
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    print(render_markdown(series, plan, lib, args.model, args.mode, args.ratio, neg_words,
                          neg_hint, neg_en, args.vary_light, args.long_edge))



def _pkg_version() -> str:
    """读 SKILL.md frontmatter 的 version；读不到就返回 unknown（不抛异常）。"""
    try:
        for line in (pathlib.Path(__file__).resolve().parent.parent / "SKILL.md").read_text(encoding="utf-8").split("---")[1].splitlines():
            if line.startswith("version:"):
                return line.split(":", 1)[1].strip()
    except Exception:  # noqa: BLE001
        pass
    return "unknown"

def main() -> None:
    ap = argparse.ArgumentParser(description="微缩世界配方编译器")
    # 1.16.11：自动化调用需要一条稳定的版本口令，不该靠读 frontmatter。
    ap.add_argument("--version", action="version",
                    version="miniature-world-forge " + _pkg_version())
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="列出可用槽位")
    p_list.add_argument("--slot", help="只看某个槽位")
    p_list.add_argument("--library", help="自定义词库路径")
    p_list.set_defaults(func=cmd_list)

    p_build = sub.add_parser("build", help="编译一组提示词")
    p_build.add_argument("--theme", help="母题 id 或中文片段")
    p_build.add_argument("--vessel", help="载体 id 或中文片段")
    p_build.add_argument("--material", help="材质质感")
    p_build.add_argument("--light", help="光线")
    p_build.add_argument("--lens", help="镜头")
    p_build.add_argument("--mood", help="情绪")
    p_build.add_argument("--anchor", help="尺度锚，防比例崩")
    p_build.add_argument("--shot", help="指定分镜（不指定时第 1 张锁全景交代，其余轮转）")
    p_build.add_argument("--figure", help="人像档位：none / silhouette / mid / near / half / portrait。"
                                         "near=内容图、half=主图、portrait=封面级；成图后必须量脸（落点会漂移）")
    p_build.add_argument("--with-portrait", action="store_true",
                         help="在全景组末尾追加 1 张人像特写（figure=portrait），系列图数 +1")
    p_build.add_argument("--long-edge", type=int, default=1536,
                         help="成图长边像素，用于人像像素预算（默认 1536，与实测图一致）")
    p_build.add_argument("--vary-light", action="store_true",
                         help="系列内让光线轮转（默认锁死；光线是色温唯一来源，放开就成套不像一套）")
    p_build.add_argument("--mode", default="scene", choices=["scene", "figure", "diorama"])
    p_build.add_argument("--ratio", default="3:4")
    p_build.add_argument("--model", default="doubao")
    p_build.add_argument("--count", type=int, default=1)
    p_build.add_argument("--seed", type=int, default=7, help="同 seed 同输出，便于复现")
    p_build.add_argument("--negative", nargs="*", help="追加负向词")
    p_build.add_argument("--json", action="store_true")
    p_build.add_argument("--library", help="自定义词库路径")
    p_build.set_defaults(func=cmd_build)

    p_budget = sub.add_parser("budget", help="算人像像素预算：这个画幅下人像能有多清楚")
    p_budget.add_argument("--ratio", help="只看某个画幅（默认 3:4 / 1:1 / 16:9 各算一遍）")
    p_budget.add_argument("--long-edge", type=int, help="只看某个长边（默认 1536 / 2048 / 4096）")
    p_budget.add_argument("--figure", help="只看某个档位")
    p_budget.add_argument("--library", help="自定义词库路径")
    p_budget.set_defaults(func=cmd_budget)

    p_deliver = sub.add_parser("deliver", help="把量到的 face_box_px 换算到真实投放尺寸，看还落在哪一档")
    p_deliver.add_argument("--face-px", type=float, required=True, help="原图上量到的 face_box_px（矩形框宽）")
    p_deliver.add_argument("--native-width", type=int, default=1024, help="原图宽度（默认 1024）")
    p_deliver.add_argument("--deliver-width", type=int, nargs="+", default=[750, 800, 375],
                           help="投放宽度，可给多个（默认 750 详情页 / 800 主图 / 375 手机）")
    p_deliver.add_argument("--json", action="store_true")
    p_deliver.add_argument("--library", help="自定义词库路径")
    p_deliver.set_defaults(func=cmd_deliver)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
