#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
# 安装 quote_pack / layer_split / assert_claims 的运行依赖；不安装系统字体，不调用网络模型。
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"

# 1.16.6：先把解释器版本说清楚，别让用户在 reportlab 的 ImportError 里猜。
"$PY" - <<'CHECK'
import sys
if sys.version_info < (3, 8):
    sys.exit(f"[错误] 需要 Python >= 3.8，当前 {sys.version.split()[0]}。请设置 PYTHON 指向较新的解释器。")
print(f"解释器：Python {sys.version.split()[0]}")
if sys.version_info < (3, 10):
    print("提示：Python < 3.10，将安装 reportlab 3.6.x（3.9 可用；要 4.x 请换 3.10+ 解释器）")
CHECK

"$PY" -m pip install -r requirements.txt
"$PY" -c "import reportlab, numpy, PIL, yaml; print('deps ok:', reportlab.Version, numpy.__version__, PIL.__version__, 'pyyaml', getattr(yaml, '__version__', 'ok'))"
