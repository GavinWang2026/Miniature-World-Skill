#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""清单写入与完整性校验：`manifest.json` 的 files 与 file_hashes。

为什么要它（1.16.6 新增）
-------------------------
1.16.5 的 `manifest.json` 只有一串文件名——买家能看出发了哪些文件，但**无法确认
收到的字节有没有被动过**。一份要对外分发的技能包，没有哈希就等于没有验货手段：
少一个文件、改一个字符，清单照样「对得上」。

这个脚本只做两件事，且只认磁盘：

    python3 scripts/manifest.py --write     # 扫全包，写 files + file_hashes + counts
    python3 scripts/manifest.py --verify    # 逐文件复算，任何差异非零退出

三条口径，写死在代码里而不是靠人记：

1. **只排除根 manifest.json 自己**——它无法包含自身的哈希，硬塞会变成
   「写完就过期」。所以 counts 里 files_total 比 files_hashed 多 1。
   注意是「按相对路径排除根那一份」，不是按文件名排除所有 manifest.json：
   子目录清单（如 examples/layers/manifest.json）是交付产物，必须入哈希。
   1.16.12 之前按文件名排除，导致该产物被改成 9.9.9-TAMPERED 后门禁仍全绿。
2. **系统垃圾不参与**：`__pycache__/`、`*.pyc`、`.DS_Store`、`Thumbs.db`、
   以及任何以 `.` 开头的目录。否则换台机器算出的就是另一个包。
   GitHub 仓库版额外排除 `images/`：那是 README 的展示图，不是技能功能文件，
   随仓库分发但不进发布包、不进哈希清单。
3. **路径一律 POSIX 相对路径并排序**：同一份内容在任何机器上都得到同一份清单。

`verify` 的三种差异分开报：少文件（清单有、磁盘无）、多文件（磁盘有、清单无）、
哈希不符（两边都有但字节不同）。只报「不一致」而不说是哪一种，等于让人自己去猜。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "manifest.json"

SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode", "node_modules", "images"}
SKIP_FILES = {".DS_Store", "Thumbs.db"}
SKIP_SUFFIX = (".pyc", ".pyo")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def collect() -> list[str]:
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(filenames):
            if name in SKIP_FILES or name.startswith(".") or name.endswith(SKIP_SUFFIX):
                continue
            rel = Path(dirpath, name).relative_to(ROOT).as_posix()
            if rel == "manifest.json":   # 只排除根清单；子目录清单必须入哈希
                continue
            out.append(rel)
    return sorted(out)


def load_manifest() -> dict:
    if not MANIFEST.is_file():
        sys.exit(f"[错误] 找不到 {MANIFEST}")
    try:
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        sys.exit(f"[配置错误] manifest.json 不是合法 JSON：{exc}")


def write() -> int:
    m = load_manifest()
    files = collect()
    hashes = {rel: sha256_of(ROOT / rel) for rel in files}
    m["files"] = files
    m["file_hashes"] = hashes
    counts = m.setdefault("counts", {})
    counts.update({
        "files_total": len(files) + 1,          # + manifest.json 自身
        "files_hashed": len(files),
        "bytes": sum((ROOT / rel).stat().st_size for rel in files),
        "note": "files_total 比 files_hashed 多 1，差的只是根 manifest.json 自身——它无法包含自己的哈希；子目录清单（如 examples/layers/manifest.json）已入哈希。",
    })
    MANIFEST.write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入 manifest.json：{len(files)} 个文件入哈希"
          f"（{counts['bytes']:,} 字节），files_total={counts['files_total']}")
    return 0


def verify() -> int:
    m = load_manifest()
    listed = set(m.get("files") or [])
    hashes = m.get("file_hashes") or {}
    if not hashes:
        print("[FAIL] manifest.json 里没有 file_hashes —— 先跑 --write")
        return 1

    actual = set(collect())
    missing = sorted(listed - actual)      # 清单有、磁盘无
    extra = sorted(actual - listed)        # 磁盘有、清单无
    mismatch, unhashed = [], []
    for rel in sorted(listed & actual):
        want = hashes.get(rel)
        if not want:
            unhashed.append(rel)
            continue
        if sha256_of(ROOT / rel) != want:
            mismatch.append(rel)

    ok = not (missing or extra or mismatch or unhashed)
    if ok:
        print(f"✅ 校验通过：{len(listed)} 个文件与清单一致（版本 {m.get('version')}）")
        return 0

    if missing:
        print(f"[FAIL] 清单里有、磁盘上没有：{len(missing)}")
        for rel in missing:
            print(f"  · {rel}")
    if extra:
        print(f"[FAIL] 磁盘上有、清单里没有：{len(extra)}")
        for rel in extra:
            print(f"  · {rel}")
    if mismatch:
        print(f"[FAIL] 哈希不符（内容被改过）：{len(mismatch)}")
        for rel in mismatch:
            print(f"  · {rel}")
    if unhashed:
        print(f"[WARN] 清单里有但没登记哈希：{len(unhashed)}（--write 可补）")
        for rel in unhashed:
            print(f"  · {rel}")
    print("\n处置：确认改动是有意的，再跑 python3 scripts/manifest.py --write 并升版本。")
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description="manifest 清单写入 / 完整性校验")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true", help="扫描全包，写 files + file_hashes + counts")
    g.add_argument("--verify", action="store_true", help="逐文件复算 sha256，任何差异非零退出")
    a = ap.parse_args()
    return write() if a.write else verify()


if __name__ == "__main__":
    raise SystemExit(main())
