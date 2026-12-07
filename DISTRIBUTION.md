# 发货清单（DISTRIBUTION）

这份文件的用途只有一个：**收货方能独立验完这个包，不需要问你。**

## 1. 这是什么

`miniature-world-forge`（微缩世界出图助手）——把「微缩世界」从一句想法做到可投产的整条链路：
双语提示词编译 → 中国名胜／城市地标微缩（2.0.0 新增）→ 提示词体检 → 人像像素预算与投放判读 → 分层 PNG / DXF 刀模 / 工厂规格 → 一页加工询价单。

它是**技能包（skill）**，不是独立程序：本体是 `SKILL.md`（给模型读的操作手册），
`scripts/` 是手册里每个动作对应的可执行实现，`references/` 是它查的资料。

## 2. 三分钟验完

```bash
# ① 验压缩包本身（这个 sha256 由发布方另外公布，两个值必须一致）
shasum -a 256 miniature-world-forge-0.9.0.zip

# ② 解压后验清单：逐文件 sha256，少一个、多一个、改一个字节都会红
unzip -q miniature-world-forge-0.9.0.zip -d /tmp/mwf && cd /tmp/mwf/miniature-world-forge
python3 scripts/manifest.py --verify      # 期望：112 个文件与清单一致（含 examples/layers/manifest.json；不含根 manifest 自身）

# ③ 验全链门禁（会跑示例、对账文档数字、复算路由口径）
python3 scripts/doctor.py                 # 环境自检，先看这台机器行不行
bash scripts/verify.sh                    # 主包 13 项，期望 13/13
bash scripts/verify_landmark.sh           # 地标域 5 项（含苏州双景），期望 5/5
```

`verify.sh` 的 13 项与 `verify_landmark.sh` 的 5 项分别是什么，见 `README.md` 的门禁表；每一项失败都会指名具体文件与原因。

## 3. 包内有什么（113 个文件，约 2.3 MiB 解压）

文件数口径：包内共 **113** 个文件，其中 **112** 个进 sha256 清单；第 113 个是根 `manifest.json` 自身——它不能包含自己的哈希。子目录的 `examples/layers/manifest.json` **已入哈希**（1.16.12 修复）；「改一个字节都会红」对它同样成立。2.0.0 新增 8 个文件：地标词库、地标 playbook、编译器、地标门禁、交付模板、18 条探针、描述指纹台账、v2 路由记录。

| 目录 | 内容 | 你必须知道的 |
|---|---|---|
| 根 | `SKILL.md` `README.md` `CHANGELOG.md` `manifest.json` `LICENSE` `NOTICE` `COMMERCIAL.md` `THIRD-PARTY-LICENSES.md` `DISTRIBUTION.md` `quickstart.md` `requirements.txt` `requirements.lock.txt` | `SKILL.md` 是本体；`manifest.json` 是清单与台账 |
| `scripts/` | 12 个可执行：`forge` `landmark` `qa_check` `layer_split` `quote_pack` `manifest` `doctor` `assert_claims` `install_deps` `verify` `verify_landmark` + 1 个自检 | 纯标准库 + 4 个第三方依赖；无网络调用（除判官评测） |
| `references/` | 配方库、地标词库与 playbook、平台规格、投放判读、工艺与定价等资料 | 每个数字只有一个真源，改一处要同步 |
| `evals/` | 探针、判据、留出集、真跑存档（含 `archive/` 历史批次） | 存档带 `scoring` 块：报了 n 条、算了 n 条、剔了哪几条 |
| `assets/` | 512×512 图标 | 无外部素材 |
| `examples/` | 一次完整链路的真实产物（提示词 / 4 层 PNG / 4 份 DXF / 规格 / 预览 / 询价单 PDF） | 合成输入，见 `examples/README.md` 的三条说明 |

## 4. 退出码约定（给自动化调用）

| 码 | 含义 | 典型场景 |
|---|---|---|
| 0 | 成功（含「通过但有 warn」——warn 不打 0 的主意是让人看得见而非拦人） | `qa_check` 0 error/2 warn → 0 |
| 1 | 校验失败或存在阻断项 | `verify.sh` 任一门禁红；`manifest --verify` 哈希不符；`doctor` 缺依赖 |
| 2 | 用法错误 / 参数不合法（argparse 口径） | 缺必填参数、`--layers 9` 超范围 |

需要机器可读输出时用 `--json`（`forge` `layer_split` `qa_check` `doctor` 支持）。

## 5. 明确不含的东西

- **模型权重、API key、任何凭据**。包内零密钥（每次发版前全包扫 `sk-` 前缀）。
- **第三方图片素材**。`examples/scene.png` 是脚本绘制的合成场景，不是他人作品。
- **真实成片**。要标定投放判读需要你自己提供四档真实成片——这件事包内做不到，也不假装做到了。
- **报价与比价能力**。只出询价单；报价由工厂给，比价是另一个技能。

## 6. 版本与追溯

每个版本一个独立 zip，**不覆盖**上一版：

| 版本 | 做了什么 |
|---|---|
| 1.16.5 | 被评估的基线（84.3 / B+） |
| 1.16.6 | P0–P3 整改：MIT 许可、依赖修复、清单哈希、门禁第 12 项 |
| 1.16.7 | 版权署名改为本人 |
| 1.16.8 | 描述留余量 + 三批重跑（r3 0.7037→0.7407） |
| 1.16.9 | S4：`scoring` 块 + `recount.py` 门禁第 13 项 + 历史批次归档 |
| 1.16.10 | 补 SPDX 头 17 个脚本（1.16.6 漏做） |
| 1.16.11 | 交付与许可补齐：示例产物、`doctor`、锁文件、`--version`、第三方许可、商用说明 |
| 1.16.12 | 评估报告 P1–P3 修复：子清单入哈希、入口描述/门禁项数/证据数/台账数字对齐、复现锁定环境前置 |

逐条改动与理由见 `CHANGELOG.md`。
