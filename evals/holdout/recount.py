#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""路由存档的口径复算：原始 n / 计分 n / 剔除清单 / 复算准确率。

为什么需要它（1.16.9）
----------------------
1.16.5 的一份外部评估报告曾据此质疑「分母不透明」：`holdout70` 报 0.7500，
而按原始 70 行复算是 0.7286。查下去发现口径其实写得很早——被剔的是
`boundary: true` 的边界题（两种理解都成立，不该算判错），`probes_70.json`
的 `counts` 里还写着 `boundary: 6, scored: 64`。**规则没错，是它藏在行内的
一个布尔字段里，没有一个地方能一眼看见「报了 n 条、算了 n 条、剔了哪几条」。**

所以本脚本做三件事：

1. **复算**：按 `excluded`（或旧档的 `boundary`）剔除后重算准确率，与存档里
   写的 `accuracy` 对账。对不上就说明有人改过数字没重跑——退出码非零。
2. **列出**：把被剔的探针原文打出来。剔除是记录，不是消失。
3. **标注**（`--annotate`）：给每行补 `excluded` / `exclude_reason`，给存档补
   顶层 `scoring` 块（rows_total / scored / excluded / rule）。改的是「说法」，
   不动任何 verdict，所以复算结果必须一字不变。

用法
----
    python3 evals/holdout/recount.py                      # 复算本目录全部 *_qwen.json
    python3 evals/holdout/recount.py batch5_v118_qwen.json
    python3 evals/holdout/recount.py --annotate           # 补字段（幂等）
    python3 evals/holdout/recount.py --check             # 只对账，不打印探针原文
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
RULE = "boundary 题两种理解都成立，按口径不计分（见 probes_*.json 的 counts）"


def is_excluded(row: dict) -> bool:
    """1.16.9 起优先读显式 excluded；旧档没有该字段时退回 boundary。"""
    if "excluded" in row:
        return bool(row["excluded"])
    return bool(row.get("boundary"))


def scored_rows(rows: list[dict]) -> list[dict]:
    return [r for r in rows if not is_excluded(r)]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if not n:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return (c - h, c + h)


def annotate(path: pathlib.Path) -> int:
    data = json.loads(path.read_text(encoding="utf-8"))
    changed = 0
    for judge in data.get("judges", []):
        rows = judge.get("rows") or []
        for row in rows:
            want = bool(row.get("boundary"))
            if row.get("excluded") != want:
                row["excluded"] = want
                changed += 1
            if want:
                if row.get("exclude_reason") != RULE:
                    row["exclude_reason"] = RULE
                    changed += 1
            elif "exclude_reason" in row:
                del row["exclude_reason"]
                changed += 1
        rows_all = len(rows)
        sc = scored_rows(rows)
        data["scoring"] = {
            "rows_total": rows_all,
            "scored": len(sc),
            "excluded": rows_all - len(sc),
            "rule": RULE,
            "note": "本块只解释分母，不改任何 verdict；复算结果须与各 judge 的 accuracy 一致。",
        }
    if changed:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return changed


def report(path: pathlib.Path, verbose: bool) -> bool:
    data = json.loads(path.read_text(encoding="utf-8"))
    ok = True
    print(f"\n{path.name}")
    for judge in data.get("judges", []):
        rows = judge.get("rows") or []
        sc = scored_rows(rows)
        hit = sum(1 for r in sc if r.get("match"))
        acc = hit / len(sc) if sc else 0.0
        lo, hi = wilson(hit, len(sc))
        stated = judge.get("accuracy")
        stated_n = judge.get("n")
        flag = "✓" if (abs(acc - float(stated or 0)) < 5e-5 and (stated_n in (None, len(sc)))) else "✗"
        if flag == "✗":
            ok = False
        print(f"  {judge.get('model', '?'):24s} 原始 {len(rows):3d} · 计分 {len(sc):3d} · "
              f"剔除 {len(rows) - len(sc):2d} · 命中 {hit:3d} · 复算 {acc:.4f} "
              f"CI [{lo:.3f}, {hi:.3f}] · 存档写 {stated} (n={stated_n})  {flag}")
        if verbose:
            for r in rows:
                if is_excluded(r):
                    print(f"      [剔除] {r.get('query', '')[:56]}")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description="路由存档口径复算 / 标注")
    ap.add_argument("files", nargs="*", help="存档文件名；留空则跑本目录全部 *_qwen.json")
    ap.add_argument("--annotate", action="store_true", help="补 excluded / exclude_reason / scoring 块")
    ap.add_argument("--check", action="store_true", help="只对账，不打印剔除样本原文")
    a = ap.parse_args()

    if a.files:
        paths = [HERE / f for f in a.files]
    else:
        # 同时覆盖当前批次与 archive/ 里的历史批次：搬走了不等于不用对账。
        paths = sorted(HERE.glob("*_qwen.json")) + sorted((HERE / "archive").glob("*_qwen.json"))
    paths = [p for p in paths if p.is_file()]
    if not paths:
        sys.exit("[错误] 没有找到任何存档")

    if a.annotate:
        for p in paths:
            n = annotate(p)
            print(f"{p.name}: {'补了 %d 处字段' % n if n else '已是最新，无需改动'}")

    all_ok = True
    for p in paths:
        all_ok &= report(p, verbose=not a.check)

    print()
    if not all_ok:
        print("[FAIL] 有存档的复算结果与它自己写的 accuracy / n 不一致 —— 别改数字，重跑探针")
        return 1
    print("✅ 全部存档：复算准确率与存档值一致，分母可由 scoring 块一眼读出")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
