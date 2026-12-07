#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""中国名胜／城市地标微缩编译器（miniature-world-forge 0.9.0）。

文章里的四段提示词（故宫／西湖／黄鹤楼／苏州园林）共享一套可复用语法：
中心主体 + 构图骨架 + 环境层 + 文化材质配色 + 地形切面 + 尺度锚。
本脚本把这套语法做成确定性编译：结构化地标库 → 中英双语提示词 + 分层负面词 + 参数建议。
只做拼装与体检，不做创作；数据全在 references/landmark-library.json。

  python3 scripts/landmark.py list
  python3 scripts/landmark.py build --landmark forbidden-city --count 4 > prompts.md
  python3 scripts/landmark.py build --series heritage_four --vessel floating --json
  python3 scripts/landmark.py build --city 北京 --count 4 --model midjourney
  python3 scripts/landmark.py check --file prompts.md
  python3 scripts/landmark.py selftest

真实性护栏：本库是创意表达词库，不做测绘、不承诺精确复原；输出默认带免责声明。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import forge  # noqa: E402  (同目录模块：复用负面词/粘贴/预算口径，避免两套实现漂移)

LIB_PATH = ROOT / "references" / "landmark-library.json"
BASE_LIB = ROOT / "references" / "recipe-library.json"


def fail(msg: str, code: int = 2) -> None:
    print(f"[error] {msg}", file=sys.stderr)
    raise SystemExit(code)


def load_lib(path: pathlib.Path | None = None) -> dict:
    lib = forge.load_library(path or LIB_PATH)
    for key in ("vessels", "layouts", "palettes", "terrain", "landmarks", "series_recipes",
                "negative_extra_zh", "negative_extra_en", "default_slots", "disclaimer_zh",
                "disclaimer_en"):
        if key not in lib:
            fail(f"地标库缺字段 {key}：{path or LIB_PATH}")
    return lib


def pick(pool: list[dict], value: str | None, field: str, label: str) -> dict:
    """按 id 或中文片段解析；留空取第一项。"""
    if value is None:
        return pool[0]
    key = value.strip()
    for item in pool:
        if item.get("id") == key:
            return item
    hits = [i for i in pool if key and (key in str(i.get(field, "")) or key in str(i.get("zh", "")))]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        fail(f"{label} 没有匹配「{key}」。可选：{'、'.join(i['id'] for i in pool)}")
    fail(f"{label} 的「{key}」有多个匹配：{'、'.join(i['id'] for i in hits)}")


def pick_landmark(lib: dict, value: str) -> dict:
    pool = lib["landmarks"]
    for item in pool:
        if item["id"] == value.strip():
            return item
    hits = [i for i in pool if value.strip() and (
        value.strip() in i["name_zh"] or value.strip() in i["name_en"]
        or value.strip() in i["hero_zh"] or value.strip() in i["city"])]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        fail(f"地标没有匹配「{value}」。可选：{'、'.join(i['id'] for i in pool)}")
    fail(f"地标「{value}」有多个匹配：{'、'.join(i['id'] for i in hits)}")


def landmark_ids(lib: dict, args) -> tuple[list[str], str | None, list[str] | None, list[str] | None]:
    """返回 (地标 id 列表, 系列标题, 覆盖光线序列, 覆盖情绪序列)。"""
    if args.series:
        recipe = next((r for r in lib["series_recipes"] if r["id"] == args.series), None)
        if recipe is None:
            fail(f"未知系列 {args.series}。可选：{'、'.join(r['id'] for r in lib['series_recipes'])}")
        if recipe.get("by_city"):
            if not args.city:
                fail(f"系列 {args.series} 需要 --city")
            ids = [i["id"] for i in lib["landmarks"] if i["city"] == args.city]
        else:
            ids = list(recipe["landmarks"])
        if not ids:
            fail(f"系列 {args.series} 没有匹配的地标")
        return ids, recipe["zh"], recipe.get("lights"), recipe.get("moods")
    if args.city:
        ids = [i["id"] for i in lib["landmarks"] if i["city"] == args.city or args.city in i["city"]]
        if not ids:
            fail(f"城市「{args.city}」没有地标。可选：{'、'.join(sorted({i['city'] for i in lib['landmarks']}))}")
        return ids, f"{args.city}巡礼", None, None
    if args.landmark:
        return [pick_landmark(lib, args.landmark)["id"]], None, None, None
    fail("请用 --landmark / --city / --series 之一指定场景")


def compose_zh(lib: dict, base: dict, spec: dict) -> str:
    lm, layout, palette, terrain = spec["landmark"], spec["layout"], spec["palette"], spec["terrain"]
    vessel, material = spec["vessel"], spec["material"]
    light, lens, mood, anchor = spec["light"], spec["lens"], spec["mood"], spec["anchor"]
    parts = [
        f"{material['zh']}微缩世界",
        vessel["zh"].format(hero=lm["hero_zh"]),
        layout["grammar_zh"],
        palette["zh"],
        "、".join(lm["materials_zh"]),
        "，".join(lm["env_zh"]),
        terrain["zh"],
        anchor["zh"],
        light["zh"],
        lens["zh"],
        f"{mood['zh']}的氛围",
        base["delivery_modes"][spec["mode"]]["zh_suffix"],
    ]
    return forge._dedupe(parts, "，")


def compose_en(lib: dict, base: dict, spec: dict) -> str:
    lm, layout, palette, terrain = spec["landmark"], spec["layout"], spec["palette"], spec["terrain"]
    vessel, material = spec["vessel"], spec["material"]
    light, lens, mood, anchor = spec["light"], spec["lens"], spec["mood"], spec["anchor"]
    parts = [
        f"Built as {material['en']}: {vessel['en'].format(hero=lm['hero_en'])}",
        layout["grammar_en"],
        palette["en"],
        "with " + ", ".join(lm["materials_en"]),
        ", ".join(lm["env_en"]),
        terrain["en"],
        anchor["en"],
        light["en"],
        lens["en"],
        f"{mood['en']} mood",
        base["delivery_modes"][spec["mode"]]["en_suffix"].rstrip("."),
    ]
    return forge._dedupe(parts, ", ").rstrip(".") + "."


def make_specs(lib: dict, base: dict, args) -> list[dict]:
    ids, series_title, lights, moods = landmark_ids(lib, args)
    count = args.count if args.count is not None else len(ids)
    if not 1 <= count <= 12:
        fail("--count 需在 1–12 之间")
    if args.model not in base["models"]:
        fail(f"未知模型 {args.model}。可选：{'、'.join(base['models'])}")
    if args.mode not in base["delivery_modes"]:
        fail(f"未知形态 {args.mode}。可选：{'、'.join(base['delivery_modes'])}")
    d = lib["default_slots"]
    specs = []
    for i in range(count):
        lm = pick_landmark(lib, ids[i % len(ids)])
        light_id = (lights or [None])[i % len(lights)] if lights else args.light
        mood_id = (moods or [None])[i % len(moods)] if moods else args.mood
        anchor = (forge.resolve(base, "scale_anchor", args.anchor) if args.anchor else {
            "id": "landmark_anchor",
            "zh": lm["anchors_zh"][i % len(lm["anchors_zh"])],
            "en": lm["anchors_en"][i % len(lm["anchors_en"])],
        })
        specs.append({
            "index": i + 1,
            "landmark": lm,
            "layout": pick(lib["layouts"], args.layout or lm["layout"], "zh", "构图骨架"),
            "palette": pick(lib["palettes"], args.palette or lm["palette"], "zh", "配色"),
            "terrain": pick(lib["terrain"], args.terrain or lm["terrain"], "zh", "地形切面"),
            "vessel": pick(lib["vessels"], args.vessel or d["vessel"], "zh", "载体"),
            "material": forge.resolve(base, "material", args.material or d["material"]),
            "light": forge.resolve(base, "light", light_id or d["light"]),
            "lens": forge.resolve(base, "lens", args.lens or d["lens"]),
            "mood": forge.resolve(base, "mood", mood_id or d["mood"]),
            "anchor": anchor,
            "mode": args.mode,
        })
    return specs, series_title


def negatives(lib: dict, base: dict, args) -> tuple[list[str], list[str], str]:
    extra = list(args.negative or [])
    zh, hint = forge.build_negatives(base, args.model, extra)
    en = forge.build_negatives_en(base, extra)
    for w in lib["negative_extra_zh"]:
        if w not in zh:
            zh.append(w)
    for w in lib["negative_extra_en"]:
        if w not in en:
            en.append(w)
    return zh, en, hint


def render_markdown(lib: dict, base: dict, specs: list[dict], args, neg_zh, neg_en, hint, title) -> str:
    model = base["models"][args.model]
    head = [
        f"## 系列名：{title or '《中国名胜微缩》'}",
        "",
        f"- 载体：{specs[0]['vessel']['zh'].format(hero='〈中心主体〉')}　材质：{specs[0]['material']['zh']}",
        f"- 构图骨架：{specs[0]['layout']['zh']} — {specs[0]['layout']['grammar_zh']}",
        f"- 配色：{specs[0]['palette']['zh']}　地形切面：{specs[0]['terrain']['id']}",
        f"- 光线：{specs[0]['light']['zh']}（系列锁定，色温唯一来源）　镜头：{specs[0]['lens']['zh']}",
        f"- 交付形态：{base['delivery_modes'][args.mode]['desc']}　目标模型：{model['label']}",
        f"- 画幅：{args.ratio}　长边：{args.long_edge}px　图数：{len(specs)}　seed：{args.seed}",
        "",
        f"> 真实性护栏：{lib['disclaimer_zh']}",
        f"> {lib['disclaimer_en']}",
        "> 本包给视觉表达方法，不做测绘，不替代景区官方资料。",
        "",
        f"> 负向词处理：{hint}",
        "",
    ]
    lines = list(head)
    for s in specs:
        lm = s["landmark"]
        pz = forge.paste_zh(compose_zh(lib, base, s), neg_zh, model)
        pe = forge.paste_en(compose_en(lib, base, s), neg_en, model)
        lines += [
            f"### 第 {s['index']} 张 · {lm['name_zh']}（{lm['city']}·{s['layout']['zh']}）",
            "",
            "**场景规格**",
            "",
            f"- 地标：{lm['name_zh']}（{lm['id']}）",
            f"- 中心主体：{lm['hero_zh']}",
            f"- 构图骨架：{s['layout']['zh']} — {s['layout']['grammar_zh']}",
            f"- 环境层：{'、'.join(lm['env_zh'])}",
            f"- 文化材质：{'、'.join(lm['materials_zh'])}",
            f"- 配色：{s['palette']['zh']}",
            f"- 地形切面：{s['terrain']['zh']}",
            f"- 尺度锚：{s['anchor']['zh']}",
            "",
            "**中文提示词**",
            "",
            "```text",
            pz,
            "```",
            "",
            "**英文提示词**",
            "",
            "```text",
            pe,
            "```",
            "",
            f"**负面词**：{'，'.join(neg_zh)}",
            "",
            f"**英文负面词**：{', '.join(neg_en)}",
            "",
        ]
    lines += [
        "**参数建议**",
        "",
        f"- {model['param_hint']}",
    ]
    if model["negative_support"] == "param_no":
        lines.append(f"- `--no {' '.join(neg_en)}`　`--ar {args.ratio}`　`--style raw`　`--s 100`")
    lines += [
        f"- 画幅：{args.ratio}　长边：{args.long_edge}px",
        f"- 商用提示：{model['commercial_note']}",
        "",
        f"> 出图后按 `references/visual-qa.md` 人工过一遍；再跑 `python3 scripts/landmark.py check --file <本文件>` 做地标专项体检。",
        "",
    ]
    return "\n".join(lines)


def cmd_build(args) -> None:
    lib, base = load_lib(pathlib.Path(args.library) if args.library else None), forge.load_library(BASE_LIB)
    specs, title = make_specs(lib, base, args)
    neg_zh, neg_en, hint = negatives(lib, base, args)
    if args.json:
        payload = {
            "series": title or "中国名胜微缩",
            "version": "0.9.0",
            "mode": args.mode,
            "model": args.model,
            "ratio": args.ratio,
            "long_edge": args.long_edge,
            "seed": args.seed,
            "disclaimer_zh": lib["disclaimer_zh"],
            "disclaimer_en": lib["disclaimer_en"],
            "negative_handling": hint,
            "negatives_zh": neg_zh,
            "negatives_en": neg_en,
            "items": [
                {
                    "index": s["index"],
                    "landmark": s["landmark"]["id"],
                    "landmark_zh": s["landmark"]["name_zh"],
                    "landmark_en": s["landmark"]["name_en"],
                    "city": s["landmark"]["city"],
                    "layout": s["layout"]["id"],
                    "palette": s["palette"]["id"],
                    "terrain": s["terrain"]["id"],
                    "vessel": s["vessel"]["id"],
                    "prompt_zh": compose_zh(lib, base, s),
                    "prompt_en": compose_en(lib, base, s),
                    "paste_zh": forge.paste_zh(compose_zh(lib, base, s), neg_zh, base["models"][args.model]),
                    "paste_en": forge.paste_en(compose_en(lib, base, s), neg_en, base["models"][args.model]),
                    "spec": {
                        "hero_zh": s["landmark"]["hero_zh"],
                        "hero_en": s["landmark"]["hero_en"],
                        "layout_grammar_zh": s["layout"]["grammar_zh"],
                        "layout_grammar_en": s["layout"]["grammar_en"],
                        "env_zh": s["landmark"]["env_zh"],
                        "env_en": s["landmark"]["env_en"],
                        "anchor_zh": s["anchor"]["zh"],
                        "anchor_en": s["anchor"]["en"],
                    },
                }
                for s in specs
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(render_markdown(lib, base, specs, args, neg_zh, neg_en, hint, title))


# ── 地标专项体检 ───────────────────────────────────────────────────────────

BLOCK_RE = re.compile(r"```text\s*\n(.*?)\n```", re.S)
SECTION_RE = re.compile(r"^### 第 .*?张 · (.*)$", re.M)
FIELD_RE = re.compile(r"^- (地标|中心主体|构图骨架|环境层|尺度锚)：(.*)$", re.M)


def parse_items(text: str) -> list[dict]:
    if text.lstrip().startswith("{"):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            fail(f"JSON 解析失败：{exc}")
        out = []
        for it in payload.get("items", []):
            sp = it.get("spec", {})
            out.append({
                "name": it.get("landmark_zh", it.get("landmark", "?")),
                "prompts": [it.get("paste_zh", it.get("prompt_zh", "")) or "",
                            it.get("paste_en", it.get("prompt_en", "")) or ""],
                "hero_zh": sp.get("hero_zh", ""), "hero_en": sp.get("hero_en", ""),
                "grammar_zh": sp.get("layout_grammar_zh", ""), "grammar_en": sp.get("layout_grammar_en", ""),
                "env_zh": sp.get("env_zh", []), "env_en": sp.get("env_en", []),
                "anchor_zh": sp.get("anchor_zh", ""), "anchor_en": sp.get("anchor_en", ""),
                "negative_block": "，".join(payload.get("negatives_zh", [])),
            })
        return out
    sections = SECTION_RE.split(text)
    out = []
    for idx in range(1, len(sections), 2):
        body = sections[idx + 1] if idx + 1 < len(sections) else ""
        fields = dict(FIELD_RE.findall(body))
        blocks = BLOCK_RE.findall(body)
        if not blocks:
            continue
        neg = ""
        m = re.search(r"^\*\*负面词\*\*：(.*)$", body, re.M)
        if m:
            neg = m.group(1)
        out.append({
            "name": sections[idx],
            "prompts": blocks[:2],
            "hero_zh": fields.get("中心主体", ""),
            "hero_en": "",
            "grammar_zh": fields.get("构图骨架", "").split(" — ")[-1],
            "grammar_en": "",
            "env_zh": [x for x in fields.get("环境层", "").split("、") if x],
            "env_en": [],
            "anchor_zh": fields.get("尺度锚", ""),
            "anchor_en": "",
            "negative_block": neg,
        })
    return out


def is_zh(s: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", s))


def check_item(lib: dict, item: dict, errors: list[str], warns: list[str], idx: int) -> None:
    tag = f"第 {idx} 张（{item['name']}）"
    zh = next((p for p in item["prompts"] if is_zh(p)), "")
    en = next((p for p in item["prompts"] if p and not is_zh(p)), "")
    if not zh or not en:
        errors.append(f"{tag}：中文或英文提示词块缺失")
        return
    # 1. 中心主体（用地标名/主体短词，避免长句改写造成假阴性）
    lm_id = re.search(r"（([a-z\-]+)）", item["name"])
    lm = next((x for x in lib["landmarks"] if lm_id and x["id"] == lm_id.group(1)), None)
    hero_core = (item["hero_zh"] or "").split("（")[0][:2]
    keys_zh = [lm["name_zh"]] if lm else []
    if hero_core:
        keys_zh.append(hero_core)
    if keys_zh and not any(k in zh for k in keys_zh):
        errors.append(f"{tag}：中心主体缺失（应含 {'/'.join(keys_zh)}）——地标缩略图没有主体会被画成通用风景")
    keys_en = [lm["name_en"].split(",")[0].lower()] if lm else []
    if item["hero_en"]:
        keys_en.append(" ".join(item["hero_en"].lower().split()[:2]))
    if keys_en and not any(k in en.lower() for k in keys_en):
        errors.append(f"{tag}：英文中心主体缺失（应含 {'/'.join(keys_en)}）")
    # 2. 构图骨架
    gz, ge = item["grammar_zh"], item["grammar_en"]
    if gz and gz[:4] not in zh:
        errors.append(f"{tag}：构图骨架没进提示词（缺「{gz[:4]}…」）——没有骨架就退化成建筑罗列")
    if ge and " ".join(ge.lower().split()[:3]) not in en.lower():
        errors.append(f"{tag}：英文构图骨架没进提示词")
    # 3. 环境层（至少两条）
    env_hits = sum(1 for e in item["env_zh"] if e and e[:4] in zh)
    if item["env_zh"] and env_hits < 2:
        errors.append(f"{tag}：环境层只命中 {env_hits} 条（至少 2 条）——只有主体没有环境，空间关系会丢")
    # 4. 地形切面 / 悬浮岛
    zh_terrain = any(w in zh for w in ("地形切面", "悬浮", "立体沙盘", "剖面", "岩层"))
    en_terrain = any(w in en.lower() for w in ("terrain cross-section", "floating", "diorama", "in section"))
    if not (zh_terrain and en_terrain):
        errors.append(f"{tag}：地形切面/悬浮岛缺失——这是文章四景缩成微缩世界的共同写法")
    # 5. 尺度锚
    if item["anchor_zh"] and item["anchor_zh"][:4] not in zh:
        errors.append(f"{tag}：尺度锚缺失（缺「{item['anchor_zh'][:4]}…」）——没有参照物模型会把建筑当 realism 大场景")
    if item["anchor_en"] and " ".join(item["anchor_en"].lower().split()[:2]) not in en.lower():
        warns.append(f"{tag}：英文尺度锚未逐字命中，人工确认")
    # 6. 负面词块（E9：只在文件别处有不算）
    neg = item["negative_block"] or zh
    for w in ("文字", "水印"):
        if w not in neg:
            errors.append(f"{tag}：负面词缺「{w}」（图片里出现文字/水印是交付硬伤）")
    for w in ("text", "watermark"):
        if w not in en.lower():
            warns.append(f"{tag}：英文提示词缺负面词 {w}")
    # 7. 过度承诺真实复原
    for phrase in lib["overclaim_zh"]:
        if phrase in zh and not any(x in zh for x in ("非", "不等同", "不是", "仅供")):
            errors.append(f"{tag}：提示词出现「{phrase}」的肯定表述——本包不承诺精确复原")
    for phrase in lib["overclaim_en"]:
        if phrase in en.lower():
            errors.append(f"{tag}：英文提示词出现「{phrase}」——本包不承诺精确复原")
    # 8. 第三方 IP
    for ip in lib["ip_blocklist"]:
        if ip.lower() in zh.lower() or ip.lower() in en.lower():
            errors.append(f"{tag}：命中第三方 IP「{ip}」——不生成第三方 IP 同款")
    # 9. 长度下限
    if len(zh) < 80 or len(en) < 80:
        errors.append(f"{tag}：提示词过短（中文 {len(zh)} / 英文 {len(en)} 字符）——约束会被稀释")


def cmd_check(args) -> None:
    lib = load_lib(pathlib.Path(args.library) if args.library else None)
    p = pathlib.Path(args.file)
    if not p.is_file():
        fail(f"找不到 {args.file}")
    text = p.read_text(encoding="utf-8")
    items = parse_items(text)
    if not items:
        fail("没有解析到任何提示词条目（需要 ```text 代码块或 --json 输出）")
    errors: list[str] = []
    warns: list[str] = []
    for i, it in enumerate(items, 1):
        check_item(lib, it, errors, warns, i)
    if not text.strip().startswith("{") and lib["disclaimer_zh"] not in text:
        warns.append("整份文件缺真实性免责声明——交付客户必须写明「创意表达，非精确复原」")
    print(f"地标专项体检：{len(items)} 张，{len(errors)} error / {len(warns)} warn")
    for e in errors:
        print(f"  [error] {e}")
    for w in warns:
        print(f"  [warn]  {w}")
    if not errors and not warns:
        print("  → 通过：中心主体 / 构图骨架 / 环境层 / 地形切面 / 尺度锚 / 负面词 / 真实性护栏齐全")
    raise SystemExit(1 if errors else 0)


# ── 自检 ──────────────────────────────────────────────────────────────────

def cmd_selftest(args) -> None:
    lib, base = load_lib(), forge.load_library(BASE_LIB)
    ok, bad = 0, []

    def t(cond, name):
        nonlocal ok
        if cond:
            ok += 1
        else:
            bad.append(name)

    t(len(lib["landmarks"]) >= 12, f"地标数 >=12（实测 {len(lib['landmarks'])}）")
    t(len({x["id"] for x in lib["landmarks"]}) == len(lib["landmarks"]), "地标 id 唯一")
    layout_ids = {x["id"] for x in lib["layouts"]}
    palette_ids = {x["id"] for x in lib["palettes"]}
    terrain_ids = {x["id"] for x in lib["terrain"]}
    t(all(x["layout"] in layout_ids for x in lib["landmarks"]), "全部地标的 layout 存在")
    t(all(x["palette"] in palette_ids for x in lib["landmarks"]), "全部地标的 palette 存在")
    t(all(x["terrain"] in terrain_ids for x in lib["landmarks"]), "全部地标的 terrain 存在")
    t(all(x["hero_zh"] and x["hero_en"] for x in lib["landmarks"]), "全部地标有中英主体")
    t(all(len(x["env_zh"]) >= 2 and len(x["env_en"]) >= 2 for x in lib["landmarks"]), "环境层至少 2 条")
    t(all("{hero}" in x["zh"] and "{hero}" in x["en"] for x in lib["vessels"]), "载体模板都带 {hero}")
    t(all(x.get("grammar_zh") and x.get("grammar_en") for x in lib["layouts"]), "构图骨架中英齐全")
    t(all(r.get("landmarks") or r.get("by_city") for r in lib["series_recipes"]), "系列配方都有选景规则")

    class A:
        landmark, city, series, layout, palette, terrain, vessel = "forbidden-city", None, None, None, None, None, None
        material, light, lens, mood, anchor = None, None, None, None, None
        mode, ratio, model, count, seed, long_edge, negative = "diorama", "3:4", "doubao", 4, 7, 1536, []
        json = False
        library = None

    specs, _ = make_specs(lib, base, A())
    t(len(specs) == 4, "build count=4 返回 4 张")
    pz = compose_zh(lib, base, specs[0])
    pe = compose_en(lib, base, specs[0])
    t("中轴" in pz or "沿中轴线" in pz, "中文构图骨架进入提示词")
    t("地形切面" in pz or "悬浮" in pz, "地形切面进入中文提示词")
    t("diorama" in pe.lower() or "terrain" in pe.lower(), "地形切面进入英文提示词")
    t("太和殿" in pz or "故宫" in pz, "中心主体进入提示词")
    t("负面词" not in pz, "纯提示词不含负面词标签（inline 由 paste_zh 负责）")
    specs2, _ = make_specs(lib, base, A())
    t(compose_zh(lib, base, specs2[0]) == pz, "同参数同 seed 输出逐字一致")
    t({s["landmark"]["id"] for s in specs} == {"forbidden-city"}, "--landmark + count=4 是同一地标多锚变体")
    A.count = None
    A.series, A.city, A.landmark = "heritage_four", None, None
    s3, title = make_specs(lib, base, A())
    t(len(s3) == 4 and title == "中国名胜四联", "heritage_four 系列取四景")
    t(len({s["landmark"]["id"] for s in s3}) == 4, "heritage_four 四景互不重复")
    A.series, A.city = None, "北京"
    s4, _ = make_specs(lib, base, A())
    t(all(x["landmark"]["city"] == "北京" for x in s4), "--city 只取同城地标")

    # 体检：好样本 0 error，坏样本必须红
    good = {
        "items": [{
            "landmark_zh": "北京故宫", "landmark": "forbidden-city",
            "paste_zh": pz + "。负面词：文字，水印", "paste_en": pe + " Negative: text, watermark.",
            "spec": {"hero_zh": specs[0]["landmark"]["hero_zh"], "hero_en": specs[0]["landmark"]["hero_en"],
                     "layout_grammar_zh": specs[0]["layout"]["grammar_zh"],
                     "layout_grammar_en": specs[0]["layout"]["grammar_en"],
                     "env_zh": specs[0]["landmark"]["env_zh"], "env_en": specs[0]["landmark"]["env_en"],
                     "anchor_zh": specs[0]["anchor"]["zh"], "anchor_en": specs[0]["anchor"]["en"]},
        }], "negatives_zh": ["文字", "水印"], "negatives_en": ["text", "watermark"],
    }
    errs, warns = [], []
    check_item(lib, parse_items(json.dumps(good, ensure_ascii=False))[0], errs, warns, 1)
    t(not errs, f"完整样本体检 0 error（实测 {errs[:2]}）")
    badspec = json.loads(json.dumps(good))
    badspec["items"][0]["paste_zh"] = "一座漂亮的建筑悬浮沙盘，柔和阳光，高清渲染。"
    badspec["items"][0]["paste_en"] = "A nice building floating diorama, soft light, 8k."
    errs2, _ = [], []
    check_item(lib, parse_items(json.dumps(badspec, ensure_ascii=False))[0], errs2, _, 1)
    t(len(errs2) >= 3, f"残缺样本至少 3 条 error（实测 {len(errs2)}）")
    over = json.loads(json.dumps(good))
    over["items"][0]["paste_zh"] = pz + "，精确复原，负面词：文字，水印"
    e3, _ = [], []
    check_item(lib, parse_items(json.dumps(over, ensure_ascii=False))[0], e3, _, 1)
    t(any("精确复原" in x for x in e3), "「精确复原」肯定表述被拦")
    landmark_data = json.dumps({"landmarks": lib["landmarks"], "layouts": lib["layouts"],
                                "palettes": lib["palettes"]}, ensure_ascii=False).lower()
    t(not any(ip.lower() in landmark_data for ip in ("哈利波特", "Harry Potter")), "地标数据无第三方 IP 值（blocklist 本身除外）")

    if bad:
        print(f"selftest {ok} passed / {len(bad)} failed")
        for b in bad:
            print(f"  [FAIL] {b}")
        raise SystemExit(1)
    print(f"selftest {ok}/{ok} 通过（地标库 / 编译 / 确定性 / 体检反例）")


def cmd_list(args) -> None:
    lib = load_lib(pathlib.Path(args.library) if args.library else None)
    slots = {
        "landmarks": [(x["id"], x["name_zh"]) for x in lib["landmarks"]],
        "layouts": [(x["id"], x["zh"]) for x in lib["layouts"]],
        "palettes": [(x["id"], x["zh"]) for x in lib["palettes"]],
        "terrain": [(x["id"], x["zh"]) for x in lib["terrain"]],
        "vessels": [(x["id"], x["zh"].replace("{hero}", "〈主体〉")) for x in lib["vessels"]],
        "series": [(x["id"], x["zh"]) for x in lib["series_recipes"]],
    }
    want = [args.slot] if args.slot else list(slots)
    for s in want:
        if s not in slots:
            fail(f"未知槽位 {s}。可选：{'、'.join(slots)}")
        print(f"\n## {s}（{len(slots[s])} 项）")
        for k, v in slots[s]:
            print(f"  {k:<18} {v}")
    if args.json:
        print(json.dumps({s: [k for k, _ in v] for s, v in slots.items()}, ensure_ascii=False, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description="中国名胜／城市地标微缩编译器 0.9.0")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("list", help="列出地标库槽位")
    pl.add_argument("--slot", choices=["landmarks", "layouts", "palettes", "terrain", "vessels", "series"])
    pl.add_argument("--library")
    pl.add_argument("--json", action="store_true")
    pl.set_defaults(func=cmd_list)

    pb = sub.add_parser("build", help="编译地标微缩提示词")
    sel = pb.add_mutually_exclusive_group()
    sel.add_argument("--landmark", help="地标 id 或中文片段")
    sel.add_argument("--city", help="按城市取全部地标")
    sel.add_argument("--series", help="系列配方 id（heritage_four / four_seasons / city_walk / day_night / suzhou_duo）")
    pb.add_argument("--layout", help="覆盖构图骨架")
    pb.add_argument("--palette", help="覆盖配色")
    pb.add_argument("--terrain", help="覆盖地形切面")
    pb.add_argument("--vessel", help="覆盖载体")
    pb.add_argument("--material", help="覆盖材质（复用主包槽位）")
    pb.add_argument("--light", help="覆盖光线")
    pb.add_argument("--lens", help="覆盖镜头")
    pb.add_argument("--mood", help="覆盖情绪")
    pb.add_argument("--anchor", help="覆盖尺度锚")
    pb.add_argument("--mode", default="diorama", choices=["scene", "figure", "diorama"])
    pb.add_argument("--ratio", default="3:4")
    pb.add_argument("--model", default="doubao")
    pb.add_argument("--count", type=int, help="1–12；缺省按系列/城市地标数")
    pb.add_argument("--seed", type=int, default=7)
    pb.add_argument("--long-edge", type=int, default=1536)
    pb.add_argument("--negative", nargs="*")
    pb.add_argument("--json", action="store_true")
    pb.add_argument("--library")
    pb.set_defaults(func=cmd_build)

    pc = sub.add_parser("check", help="地标专项体检（中心主体/骨架/环境/切面/锚/负面词/护栏）")
    pc.add_argument("--file", required=True)
    pc.add_argument("--library")
    pc.set_defaults(func=cmd_check)

    ps = sub.add_parser("selftest", help="自检（库一致性 + 编译确定性 + 体检反例）")
    ps.set_defaults(func=cmd_selftest)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
