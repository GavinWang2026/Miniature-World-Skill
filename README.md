# 微缩世界出图助手 · miniature-world-forge 0.9.0

> 把「微缩世界」从一句形容词，变成一套能投喂、能成套交付、能过合规、能投产下单的图。
> 中国名胜／城市地标微缩：六部件构图语法 + 15 个地标 + 地标专项体检。

<p align="center">
  <img src="images/01-oriental-pearl.png" width="380" alt="东方明珠微缩沙盘 · 本技能编译提示词后生成的示例">
</p>

- **作者**：Gavin；HYHT-Team　·　**许可**：[MIT](LICENSE)（可商用、可修改、可再分发；保留版权与许可声明即可）
- **第三方**：见 [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md)（不打包任何依赖；4 个运行时依赖的许可证一目了然）
- **商用与支持**：见 [COMMERCIAL.md](COMMERCIAL.md)（MIT 已授权商用；默认无 SLA，专利条款缺口写清了）
- **发货清单**：见 [DISTRIBUTION.md](DISTRIBUTION.md)（三分钟验完、退出码约定、包内有什么）

## 它做五件事

1. **出图**：定载体（钟罩／水晶球／茶杯／书页剖面…14 种）与母题（森林山谷／水果王国／赛博街区…16 种），补材质、光线、镜头、情绪与尺度锚，编译成中英双语提示词＋分层负面词＋参数建议，一次出 1–12 张可成套的系列。
2. **中国名胜微缩**：15 个地标 × 9 种构图骨架 × 9 套文化配色 × 3 种地形切面，按「中心主体＋骨架＋环境层＋配色＋切面＋尺度锚」编译故宫／西湖／黄鹤楼／苏州园林／拙政园／桃花坞／西园寺等同款微缩沙盘；支持四景联播、苏州双景、同城巡礼、四季与晨昏；输出默认带「创意表达、非精确复原」护栏，并有 `landmark.py check` 地标专项体检。**不做测绘级复原**。
3. **人像精度**：先按最终投放宽度算脸部像素预算，出图后量脸验收，判断「这张脸够主图还是只够附图」。
4. **工艺可行性**：亚克力分层盒能叠几层、要不要垫片、中间层怎么固定、最细线宽切不切得出来。
5. **可投产与询价**：把成图拆成分层 PNG＋DXF 刀模＋工厂 spec，再出一页能直接发厂的询价单。

## 装（两条命令）

```bash
python3 scripts/doctor.py        # 先自检：解释器 / 依赖 / PDF 中文字体 / 目录可写（一条命令说清能不能跑）
bash scripts/install_deps.sh     # 自动按解释器版本选 reportlab：3.10+ 用 4.x，3.9 用 3.6.x
bash scripts/verify.sh           # 一键校验，应为 13/13
```

要复现 `examples/` 的产物或验一份评测证据：**必须** `pip install -r requirements.lock.txt`（版本锁死，双分支自动选）。不锁版本时 numpy/Pillow 的形态学后端行为会变，分层 PNG 与 `layers/manifest.json` 会与包内不一致。

- 主路径（`forge.py` / `qa_check.py`）**纯标准库**，不装依赖也能跑前两项。
- 需要 PDF（第 9 项）与分层（第 8 项）才装第三方；Python ≥ 3.8，建议 3.10+。
- 不确定装什么：`bash scripts/install_deps.sh` 会先打印解释器版本再装。

## 先看东西，再动手

### 地标微缩成图示例

以下是 `landmark.py build --series heritage_four` / `suzhou_duo` 等编译出的提示词，经图像生成通道产出的五张成图。图片保留 AI 生成标识，属创意表达而非测绘级复原；提示词本身可用包内脚本逐字节复现。

| 东方明珠 · 上海 | 苏州古典园林 |
|:---:|:---:|
| ![东方明珠微缩沙盘](images/01-oriental-pearl.png) | ![苏州古典园林微缩沙盘](images/02-suzhou-gardens.png) |

| 拙政园 · 横向实物款 | 桃花坞 | 西园寺 |
|:---:|:---:|:---:|
| ![拙政园微缩沙盘](images/03-humble-administrators-garden.png) | ![桃花坞微缩沙盘](images/04-taohuawu.png) | ![西园寺微缩沙盘](images/05-xiyuan-temple.png) |

> `images/` 只随本仓库分发用于展示，不进 `manifest.json` 的哈希清单，也不进发布包 zip；包内 PNG 占比 <25%、`examples/` 产物图可由 `reproduce.sh` 复现这两条门禁因此仍成立。

`examples/` 里是**本包自己跑出来的**一次完整链路：2 条双语提示词、4 层 PNG、4 份 DXF 刀模、
工厂规格、预览图、一页 A4 询价单 PDF。不装依赖也能看；**按锁定依赖装好**之后跑 `bash examples/reproduce.sh`，5/6 产物逐字节复现（`rfq.pdf` 只差 reportlab 写入的元数据时间戳）。

## 5 分钟

```bash
python3 scripts/forge.py list                                        # 看槽位
python3 scripts/forge.py build --theme forestvalley --vessel cloche --count 3 > prompts.md
python3 scripts/qa_check.py --file prompts.md                        # 出图前体检：必须 0 error 且 0 个 W5
python3 scripts/forge.py budget --ratio 3:4
python3 scripts/forge.py deliver --face-px 127 --deliver-width 750
python3 scripts/layer_split.py split --image scene.png --out out --layers 5 --box-mm 200x150
python3 scripts/quote_pack.py --manifest out/manifest.json --out rfq.pdf --qty 50

# 地标微缩（文章同款四景 / 苏州双景，生成后体检）
python3 scripts/landmark.py build --series heritage_four > landmark.md
python3 scripts/landmark.py build --series suzhou_duo > suzhou.md   # 拙政园 + 桃花坞
python3 scripts/landmark.py check --file landmark.md
```

## 十三道门（`verify.sh` 的结果就是答案）

| # | 项 | 说明 |
|---|---|---|
| 1–3 | 词库 / 编译 / 预算 | 主路径可跑 |
| 4 | 投放换算 | 127px→750 投放 = 93.0px，且不得判成「主图级」 |
| 5–6 | 人像追加 / 默认配方体检 | 默认配方必须 **0 error / 0 warn** |
| 7–8 | `qa_check` / `layer_split` 自检 | 26 项 / 19 项 |
| 9 | `quote_pack` 自检 | 17 项（缺 reportlab 时跳过） |
| 10 | 比价不在本包 | 防「有人把 compare 加回来」 |
| 11 | 文档数字与证据一致 | 56 条：含 9 条可执行 check、台账一致性断言（描述换代与地标域新增）、版本/阈值结构断言 |
| 12 | 文件完整性 | `manifest.py --verify`：逐文件 sha256 |
| 13 | 口径可复算 | `recount.py --check`：每份存档的 accuracy 能由它自己的行复算；打印原始 n / 计分 n / 剔除清单 |

## 地标域五道门（`bash scripts/verify_landmark.sh`）

地标域能力单独设门，不与主包 13 项混算：①词库可读 ②`landmark.py selftest` 25 项（库一致性／编译确定性／体检反例）③四景联播生成后 `check` 必须 0 error / 0 warn ④城市巡礼 + Midjourney 负面词走 `--no`、不误内联 ⑤同 seed 逐字节一致。两条校验脚本都跑才算验完整包。

## 证据在哪

- 评测原始行：`evals/holdout/*_v1161_qwen.json` 等 **22 条 judge 记录 / 20 份存档**（含 `archive/` 8 份）＋ `evals/delivery/`；可复算口径见 `python3 evals/holdout/recount.py --check`
- **路由口径换代**：描述变了，`evals/holdout/description_context_registry.json` 登记旧指纹为 `stale`；1.16.x 的三批数字只属旧描述，本版路由回归见 `v2_landmark_route.json`（自撰探针、样本内，不外推）
- 地标域：`evals/landmark_cases.json`（18 条自撰探针，10 正 / 8 负）＋ `landmark.py selftest` 25 项
- 口径：三批分开报，**边界题（`boundary: true`）不计分**，所以报的分母是 64 / 27 / 64，不是 70 / 30 / 70
- 已知边界 12 条：`manifest.json` 的 `known_limits`（含「投放四档只复现 7/18」这种自曝）

## 体积构成（113 个文件：112 个入哈希 + 根 manifest 自身；约 1.1 MB 压缩 / 2.1 MiB 解压）

`evals/` 占六成（历史批次存档，被 `ci.py` 的配对检验引用，故随包保留）；`scripts/` 236 KB；`references/` 380 KB；其余为文档与图标。

## 退出码（给自动化）

`0` 成功（含「通过但有 warn」）· `1` 校验失败或存在阻断项 · `2` 用法/参数错误。
需要机器可读输出时加 `--json`（`forge` / `layer_split` / `qa_check` / `doctor`）。
版本查询：`python3 scripts/doctor.py --version` 或 `python3 scripts/forge.py --version`。

## 支持与边界

- 本包给方法、给判据、给可执行断言，**不给法律意见**；商用范围与平台 AI 标识义务请按平台当前条款自行核对。
- 出图通道无 seed，同提示词会漂；脸大小必须成图后量。
- 比价已拆到独立技能 `quote-compare`，本包只写到「让三家报价对得上款」。
