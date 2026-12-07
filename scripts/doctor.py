#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""环境自检：一条命令说清「这台机器能不能跑这个包」。

为什么需要它（1.16.11）
-----------------------
1.16.5 之前的失败路径是：用户照 quickstart 敲 `pip install -r requirements.txt`，
在 macOS 自带的 Python 3.9 上装出一个 import 就炸的 reportlab 4.x，
然后带着一条 `ImportError` 来问。来回三封邮件才定位到「解释器版本」。
这段诊断不该由人来做。

本脚本只读不写，检查六件事：

1. **解释器版本** —— 给出该走哪条 reportlab 分支（3.10+ 走 4.x，3.9 走 3.6.x）。
2. **依赖是否可 import** —— 缺哪个就报哪个，并给这一版可用的安装命令。
3. **依赖版本是否落在已验证区间** —— 对照 `requirements.lock.txt`，默认只提示；加 `--require-lock` 时升级为阻断（`examples/reproduce.sh` 的分层产物对依赖版本敏感）。
4. **PDF 中文字体** —— reportlab 的 `STSong-Light` 能否注册（出不了中文的 PDF 等于废纸）。
5. **判官连通性（可选）** —— 本机 Ollama 能不能连、模型在不在；连不上只提示，因为主路径不依赖它。
6. **输出目录可写** —— 分层要写入图片与 DXF，只读目录会用到一半才炸。

退出码：0 全通；1 有阻断项（缺依赖／解释器过旧／`--require-lock` 下版本偏离）；2 参数错误。
`--json` 给机器读，默认给人读。
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 与 requirements.lock.txt 保持同一组数字；改了这里也要改那里。
LOCK = {
    "reportlab": {">=3.10": "5.1.2", "<3.10": "3.6.13"},
    "numpy": {">=3.10": "2.4.6", "<3.10": "2.0.2"},
    "Pillow": {">=3.10": "13.0.0", "<3.10": "11.3.0"},
    "PyYAML": {">=3.10": "6.0.4", "<3.10": "6.0.3"},
}
REQUIRED = ("reportlab", "numpy", "PIL", "yaml")
PACKAGE = {"PIL": "Pillow", "yaml": "PyYAML"}


def pkg_version(mod) -> str:
    v = getattr(mod, "__version__", None)
    if v:
        return str(v)
    try:  # reportlab 用 .Version
        return str(mod.Version)
    except Exception:  # noqa: BLE001
        return "?"


def branch() -> str:
    return ">=3.10" if sys.version_info >= (3, 10) else "<3.10"


def check() -> dict:
    rep: dict = {
        "python": platform.python_version(),
        "branch": branch(),
        "platform": f"{platform.system()} {platform.machine()}",
        "package_dir": str(ROOT),
        "deps": {},
        "problems": [],
        "notes": [],
    }

    if sys.version_info < (3, 8):
        rep["problems"].append(f"Python {rep['python']} 过旧：本包要求 ≥ 3.8（建议 3.10+）")
    elif sys.version_info < (3, 10):
        rep["notes"].append("Python < 3.10：reportlab 只能走 3.6.x（4.x 要求 3.10+），"
                            "requirements.txt 已按版本自动分支，无需手动处理")

    for name in REQUIRED:
        key = PACKAGE.get(name, name)
        try:
            mod = __import__(name)
            ver = pkg_version(mod)
            want = LOCK.get(key, {}).get(rep["branch"])
            mark = "ok" if (want is None or ver == want) else "diff"
            if mark == "diff":
                rep["notes"].append(f"{key} {ver} 与锁定值 {want} 不同：功能可用，但不是已验证组合")
            rep["deps"][key] = {"version": ver, "locked": want, "match": mark == "ok"}
        except Exception as exc:  # noqa: BLE001
            rep["deps"][key] = {"version": None, "error": f"{type(exc).__name__}: {exc}"}
            rep["problems"].append(f"缺依赖 {key}：{exc}")

    # PDF 中文字体：能注册才说明 reportlab 的 CID 字体可用
    if rep["deps"].get("reportlab", {}).get("version"):
        try:
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.cidfonts import UnicodeCIDFont
            pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
            rep["cjk_font"] = "ok (STSong-Light)"
        except Exception as exc:  # noqa: BLE001
            rep["cjk_font"] = f"不可用：{exc}"
            rep["problems"].append("PDF 中文字体注册失败：询价单会出不了中文")
    else:
        rep["cjk_font"] = "未检查（缺 reportlab）"

    # 输出目录可写
    try:
        with tempfile.NamedTemporaryFile(dir=os.getcwd(), prefix=".doctor_", delete=True):
            rep["writable"] = str(Path.cwd())
    except Exception as exc:  # noqa: BLE001
        rep["writable"] = f"不可写：{exc}"
        rep["problems"].append(f"当前目录不可写，分层与 PDF 会中途失败：{exc}")

    # Ollama（可选，仅判官用）
    try:
        import urllib.request
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=2) as r:
            tags = json.loads(r.read().decode("utf-8"))
        names = [m.get("name", "") for m in tags.get("models", [])]
        rep["ollama"] = {"reachable": True, "models": len(names)}
        want = "qwen2.5:14b"
        rep["ollama"]["judge_model"] = want if want in names else f"缺 {want}"
    except Exception:  # noqa: BLE001
        rep["ollama"] = {"reachable": False}
        rep["notes"].append("未连上本机 Ollama：只影响重跑判官评测，不影响出图与投产链路")
    return rep


def render(rep: dict) -> str:
    L = []
    L.append(f"miniature-world-forge doctor · {platform.system()} {platform.machine()}")
    L.append(f"  解释器        Python {rep['python']}（分支 {rep['branch']}）")
    L.append(f"  包目录        {rep['package_dir']}")
    L.append("  依赖")
    for k, v in rep["deps"].items():
        if v.get("version"):
            tag = "✓" if v.get("match") else "≠"
            L.append(f"    {tag} {k:10s} {v['version']:10s} 锁定 {v.get('locked') or '-'}")
        else:
            L.append(f"    ✗ {k:10s} 缺失 —— {v.get('error', '')[:70]}")
    L.append(f"  中文字体      {rep.get('cjk_font')}")
    L.append(f"  当前目录      {rep.get('writable')}")
    o = rep.get("ollama") or {}
    L.append(f"  判官（可选）  {'已连上，' + str(o.get('models')) + ' 个模型，' + str(o.get('judge_model')) if o.get('reachable') else '未连上（不影响主链路）'}")
    if rep["notes"]:
        L.append("  提示")
        L += [f"    · {n}" for n in rep["notes"]]
    if rep["problems"]:
        L.append("  阻断项")
        L += [f"    ✗ {n}" for n in rep["problems"]]
        if any("--require-lock" in n for n in rep["problems"]):
            L.append("  修法：pip install -r requirements.lock.txt   （--require-lock 下必须锁版本）")
        else:
            L.append("  修法：bash scripts/install_deps.sh    （或 python3.10+ -m pip install -r requirements.txt）")
    else:
        L.append("  结论：可以跑。下一步 → bash scripts/verify.sh（应为 13/13）")
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser(description="环境自检（只读）：解释器、依赖、PDF 中文字体、Ollama、目录可写")
    ap.add_argument("--json", action="store_true", help="输出 JSON（给机器读）")
    ap.add_argument("--version", action="store_true", help="打印包版本与 doctor 版本")
    ap.add_argument("--require-lock", action="store_true",
                    help="依赖版本偏离 requirements.lock.txt 时非零退出（examples/ 复现前置断言）")
    a = ap.parse_args()

    if a.version:
        ver = "?"
        try:
            import yaml
            meta = yaml.safe_load((ROOT / "SKILL.md").read_text(encoding="utf-8").split("---")[1])
            ver = meta.get("version", "?")
        except Exception:  # noqa: BLE001
            pass
        print(f"miniature-world-forge {ver} · doctor 1")
        return 0

    rep = check()
    if a.require_lock:
        for key, v in rep["deps"].items():
            if v.get("match") is False:
                rep["problems"].append(
                    f"--require-lock：{key} {v.get('version')} ≠ 锁定值 {v.get('locked')}"
                    "——examples/ 的分层产物对依赖版本敏感，需装 requirements.lock.txt")
    print(json.dumps(rep, ensure_ascii=False, indent=2) if a.json else render(rep))
    return 1 if rep["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
