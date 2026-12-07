#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
# 一键校验：SKILL.md「## 校验」章节的可执行版本。
#
# 为什么要有这个文件：1.11.0 的校验章节里两条命令写了 `--theme cloche`（cloche 属 vessel 槽位），
# 照抄必然 exit 2，而那一节从没被端到端跑过。把命令钉进脚本、由脚本自己报错，这类漂移就不会
# 悄悄活过一个版本。
#
# 用法：bash scripts/verify.sh        （任一项失败立即非零退出）
set -euo pipefail

cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

ok() { printf '  [ok] %s\n' "$1"; }

echo "miniature-world-forge · 校验"

"$PY" scripts/forge.py list > /dev/null
ok "1/13 词库可读（forge.py list）"

"$PY" scripts/forge.py build --theme forestvalley --vessel cloche --count 3 > "$TMP/prompts.md"
ok "2/13 编译可跑（build --count 3）"

"$PY" scripts/forge.py budget --ratio 3:4 > /dev/null
ok "3/13 人像预算可算（budget）"

# 投放口径换算必须对得上：127px 原图 → 750 投放 = 93.0px，且那一行不得出现「主图」。
# delivery_caliber 被改坏（换错比例、换错门槛）时在这里炸，而不是等客户收到图才发现。
# 断言方式在 1.14.0 改过一次：v1.13 断言的是整句「不足以按主图级报价」，1.14 换了脚注文案就误炸。
# 现在只断言那一行的判档列——文案可以改，档位不许松。
"$PY" scripts/forge.py deliver --face-px 127 --deliver-width 750 > "$TMP/deliver.txt"
if ! grep -q "93.0" "$TMP/deliver.txt"; then
    cat "$TMP/deliver.txt"; echo "校验失败：deliver 127→750 应得 93.0px"; exit 1
fi
ROW750="$(grep -E '^ *750 ' "$TMP/deliver.txt" || true)"
if [ -z "$ROW750" ]; then
    cat "$TMP/deliver.txt"; echo "校验失败：deliver 输出里找不到 750 那一行"; exit 1
fi
if printf '%s' "$ROW750" | grep -q '主图'; then
    cat "$TMP/deliver.txt"; echo "校验失败：93px（750 投放）不该被判成可报价主图级"; exit 1
fi
ok "4/13 投放口径换算（deliver 127→750 = 93.0px，不判主图级）"

"$PY" scripts/forge.py build --theme forestvalley --vessel cloche --count 2 --with-portrait > /dev/null
ok "5/13 人像 pass 可追加（--with-portrait）"

# 默认配方必须是 0 error / 0 warn：默认路径自带警告会让人习惯忽略警告。
if ! "$PY" scripts/qa_check.py --file "$TMP/prompts.md" > "$TMP/qa.txt" 2>&1; then
    cat "$TMP/qa.txt"; echo "校验失败：qa_check 对默认配方报了 error"; exit 1
fi
if ! grep -q "0 error / 0 warn" "$TMP/qa.txt"; then
    cat "$TMP/qa.txt"; echo "校验失败：默认配方仍有 warn（预期 0）"; exit 1
fi
ok "6/13 默认配方 0 error / 0 warn"

"$PY" scripts/qa_check.py selftest > /dev/null
ok "7/13 qa_check selftest（26 项）"

"$PY" scripts/layer_split.py selftest > /dev/null
ok "8/13 layer_split selftest（19 项）"

# 1.15.0 起 quote_pack 只做询价单：比价（compare/template）已拆到独立技能 quote-compare。
# 断言数从 28 降到 15，少的 13 条全是比价折算的断言——它们跟着搬走了，不是被删掉。
# 1.16.2 又加到 17：多的两条一个盯回填区的计价口径（一次性/按件/按单有没有混），
# 一个盯容量边界（2–9 层出得下、10 层必须拒绝）。
if "$PY" -c "import reportlab" >/dev/null 2>&1; then
  "$PY" scripts/quote_pack.py selftest > "$TMP/qp.txt"
  ok "9/13 quote_pack selftest（17 项，仅询价单）"
else
  echo "  [skip] 9/13 quote_pack selftest：缺 reportlab（bash scripts/install_deps.sh 后重跑）"
fi

# 比价能力必须真的不在本包里。有人把它加回来、或改成软失败，这里会炸。
if "$PY" scripts/quote_pack.py compare --quotes "$TMP/x.json" --out "$TMP/x.pdf" > /dev/null 2>&1; then
    echo "校验失败：quote_pack.py 仍接受 compare 子命令——比价应已拆到 quote-compare"; exit 1
fi
# 注意 -E：本机 grep 是 toybox，BRE 不支持 `\|` 交替。写成 'a\|b' 时它按字面量找，
# 永远 0 命中 —— 断言会静默变成「永远通过」。这条断言第一次写出来就是这个毛病。
if grep -qE 'normalize_quote|rank_quotes|build_compare' scripts/quote_pack.py; then
    echo "校验失败：quote_pack.py 里仍有比价函数残留"; exit 1
fi
ok "10/13 比价不在本包（compare 子命令与折算函数均已移除）"

# 11. 文档里写的数字必须和证据文件对得上。上一轮评估的原话是「29 案的 actual 全是自述，
# 没有一条能自动复跑」；只给指针不够，指针指得到但没人会去核。这里把最容易漂的数字写成断言。
#
# v1.15.1 起这一项还会真的执行 evals.json 里带 check 的 9 条案子（退出码不符就红）。
# 因此整脚本从 ~15 秒涨到 ~60 秒，其中约 27 秒和第 8 项重复。这个重复是有意的：
# assert_claims.py 要能独立跑（CI 会单独调它），不能依赖 verify.sh 已经暖过的场。
"$PY" scripts/assert_claims.py > "$TMP/claims.txt" 2>&1 || {
    cat "$TMP/claims.txt"; echo "校验失败：文档数字与证据文件对不上（见上）"; exit 1;
}
ok "11/13 文档数字与证据文件一致（56 项：含 9 条可执行 check + 台账一致性断言，2.0.0 换代）"

# 12. 完整性：清单里的 sha256 必须与磁盘逐字节一致。
# 1.16.6 新增。1.16.5 的 manifest 只有文件名，少一个文件、改一个字符都「对得上」——
# 买家没有任何验货手段。这一项把 --verify 钉进门禁，改完忘了 --write 会在这里炸。
"$PY" scripts/manifest.py --verify > "$TMP/mf.txt" 2>&1 || {
    cat "$TMP/mf.txt"; echo "校验失败：manifest 与磁盘不一致（跑 manifest.py --write 前先确认改动是有意的）"; exit 1;
}
ok "12/13 清单完整性（manifest.py --verify 逐文件 sha256）"

# 13. 口径可复算：每份路由存档的 accuracy 必须能由它自己的行复算出来。
# 1.16.9 新增。外部评估曾质疑「70 条报 0.7500、按原始行复算却是 0.7286」——
# 真相是被剔的 boundary 题（6 条）没在显眼处写明。现在每份存档都有 scoring 块
# （rows_total / scored / excluded / rule），recount.py 逐份对账：对不上就红。
# 这一项防的不是「算错」，是「改数字不重跑」和「换口径不说」。
"$PY" evals/holdout/recount.py --check > "$TMP/rc.txt" 2>&1 || {
    cat "$TMP/rc.txt"; echo "口径复算失败：存档里的 accuracy 与它自己的行对不上，别改数字，重跑探针"; exit 1;
}
ok "13/13 路由口径可复算（recount.py --check：$(grep -c '✓' "$TMP/rc.txt") 条 judge 记录全部对上）"

if "$PY" -c "import reportlab" >/dev/null 2>&1; then
  echo "全部通过。"
else
  echo "12 项通过、1 项跳过（缺 reportlab；装依赖后 13/13）。"
fi
