#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
# 地标域专用门禁（5 项），与 verify.sh 的 13 项分开：
# 主包 13 项守老能力不被改坏，这 5 项守 2.0.0 新增的地标能力。
# 两条命令都跑，才算全包验完。
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
ok() { printf '  [ok] %s\n' "$1"; }

echo "miniature-world-forge · 地标域校验（0.9.0）"

"$PY" scripts/landmark.py list > /dev/null
ok "1/5 地标词库可读（landmark.py list）"

"$PY" scripts/landmark.py selftest > /dev/null
ok "2/5 landmark selftest（25 项：库一致性 / 编译确定性 / 体检反例）"

"$PY" scripts/landmark.py build --series heritage_four > "$TMP/series.md"
"$PY" scripts/landmark.py check --file "$TMP/series.md" > "$TMP/check.txt" 2>&1 || {
    cat "$TMP/check.txt"; echo "校验失败：heritage_four 生成结果未通过地标体检"; exit 1
}
grep -q "0 error / 0 warn" "$TMP/check.txt"
"$PY" scripts/landmark.py build --series suzhou_duo > "$TMP/suzhou.md"
"$PY" scripts/landmark.py check --file "$TMP/suzhou.md" > "$TMP/check_suzhou.txt" 2>&1 || {
    cat "$TMP/check_suzhou.txt"; echo "校验失败：suzhou_duo 生成结果未通过地标体检"; exit 1
}
grep -q "0 error / 0 warn" "$TMP/check_suzhou.txt"
"$PY" scripts/landmark.py build --landmark xiyuan-temple > "$TMP/xiyuan.md"
"$PY" scripts/landmark.py check --file "$TMP/xiyuan.md" > "$TMP/check_xiyuan.txt" 2>&1 || {
    cat "$TMP/check_xiyuan.txt"; echo "校验失败：xiyuan-temple 生成结果未通过地标体检"; exit 1
}
grep -q "0 error / 0 warn" "$TMP/check_xiyuan.txt"
ok "3/5 四景 + 苏州双景 + 西园寺生成 + 地标体检（0 error / 0 warn）"

"$PY" scripts/landmark.py build --city 北京 --model midjourney --json > "$TMP/beijing.json"
"$PY" - "$TMP/beijing.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert len(d["items"]) == 2, d["series"]
assert {i["landmark"] for i in d["items"]} == {"forbidden-city", "great-wall"}
assert "--no" in d["negatives_en"] or d["negative_handling"].startswith("负向词改用")
assert all("Negative:" not in i["paste_en"] for i in d["items"]), "MJ 不应内联负面词"
PY
ok "4/5 城市巡礼 + Midjourney 负面词通道（--no，不误内联）"

"$PY" scripts/landmark.py build --landmark humble-administrator-garden --count 3 --seed 7 --json > "$TMP/a.json"
"$PY" scripts/landmark.py build --landmark humble-administrator-garden --count 3 --seed 7 --json > "$TMP/b.json"
cmp -s "$TMP/a.json" "$TMP/b.json"
ok "5/5 同 seed 逐字节一致（编译确定性）"

echo "地标域全部通过。"
