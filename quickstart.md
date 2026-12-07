# 微缩世界出图助手 · 5 分钟入口

> 版本 **0.9.0**。完整说明见 `SKILL.md`；本文件只给最短路径与依赖。

## 依赖

```bash
bash scripts/install_deps.sh        # 先打印解释器版本，再装 reportlab + numpy + Pillow + PyYAML（scipy 可选）
```

- **Python ≥ 3.8，建议 3.10+**。`reportlab 4.x` 要求 3.10+；3.9（macOS 自带）会自动走 `3.6.x` 分支，`selftest 17/17` 已验证。
- `forge.py` / `qa_check.py` 纯标准库；`quote_pack.py` 必须有 reportlab（缺它时 `--help` 仍可用）；`layer_split.py` 需要 numpy/Pillow。

## 5 分钟跑通

```bash
# 1. 看槽位
python3 scripts/forge.py list

# 2. 出一套提示词
python3 scripts/forge.py build --theme forestvalley --vessel cloche --count 3 > prompts.md

# 3. 出图前体检（必须 0 error）
python3 scripts/qa_check.py --file prompts.md

# 4. 人像预算 / 投放换算
python3 scripts/forge.py budget --ratio 3:4 --long-edge 1536
python3 scripts/forge.py deliver --face-px 127 --deliver-width 750

# 5. 中国名胜微缩（四景联播 / 苏州双景 + 地标专项体检）
python3 scripts/landmark.py build --series heritage_four > landmark.md
python3 scripts/landmark.py build --series suzhou_duo > suzhou.md
python3 scripts/landmark.py check --file landmark.md

# 6. 有图之后：分层 + 询价单（需真实图片 / manifest）
python3 scripts/layer_split.py --help
python3 scripts/quote_pack.py --help
```

## 一键校验

```bash
bash scripts/verify.sh          # 主包 13 项：装齐依赖 13/13；缺 reportlab 时第 9 项跳过
bash scripts/verify_landmark.sh # 地标域 5 项：2.0.0 新增，主包 13 项之外单独跑
# 13 = 文档数字对账（11）+ 清单 sha256（12）+ 路由口径可复算（13）
# 5 = 词库可读 + 25 项自检 + 四景/苏州双景体检 + MJ 负面词通道 + 同 seed 确定性
```

## 真实工厂回填

3 家回填模板：`evals/delivery/factory-quotes.template.csv`；协议见同目录 `REAL_QUOTE_PROTOCOL.md`。

## 许可

MIT，见 `LICENSE`；Copyright (c) 2026 Gavin；HYHT-Team。可商用、可再分发，保留声明即可。第三方依赖与商标说明见 `NOTICE`。

## 三条边界

- 不做法律意见；平台条款/肖像/第三方 IP 需自己回官方原文核对。
- 出图通道没有 seed；同提示词重出会漂，脸大小必须成图后量。
- 比价已拆到 `quote-compare`；本技能只把规格写到让报价对得上款。
- 地标图是创意表达，非景点精确复原；官方导览与文保资料请回景区渠道。
