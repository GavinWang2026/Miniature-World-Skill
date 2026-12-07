#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
#
# 复现 examples/ 下的产物。会在原地覆盖 layers/ 与 rfq.pdf、prompts.md。
# scene.png 不重新生成（它是脚本画的示意场景，不是本包产物；见 README.md）。
#
#   pip install -r requirements.lock.txt  # 先装锁定环境（分层产物对依赖版本敏感）
#   bash examples/reproduce.sh            # 用锁定环境的 python3
#   PYTHON=/path/to/locked/python3 bash examples/reproduce.sh
set -euo pipefail

PY="${PYTHON:-python3}"
cd "$(dirname "$0")/.."

echo "[1/4] 环境自检"
"$PY" scripts/doctor.py --require-lock || { echo "环境有阻断项或依赖版本偏离锁定值——examples/ 复现要求锁定环境，先按提示修"; exit 1; }

echo "[2/4] 编译提示词（seed=1311，应逐字节可复现；rfq.pdf 的元数据时间戳除外）"
"$PY" scripts/forge.py build \
  --theme forestvalley --vessel cloche --material handmodel \
  --light goldendusk --lens flatlay --mood healing --anchor moss_tree \
  --shot establish --count 2 --seed 1311 --long-edge 1600 > examples/prompts.md

echo "[3/4] 分层 + 刀模 + 规格"
rm -rf examples/layers
"$PY" scripts/layer_split.py split --image examples/scene.png --out examples/layers \
  --layers 4 --box-mm 120x90 --dpi 96 >/dev/null

echo "[4/4] 询价单 PDF"
"$PY" scripts/quote_pack.py --manifest examples/layers/manifest.json \
  --out examples/rfq.pdf --qty 50 --ref ADU-MW-001 >/dev/null

echo "完成（除 rfq.pdf 元数据外应为同字节）。体检：$PY scripts/qa_check.py --file examples/prompts.md"
