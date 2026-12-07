# 示例产物：一次完整链路，开箱可看

这个目录是**本包自己跑出来的**，不是截图、不是示意图。目的是让你在装依赖之前就知道
产出长什么样；**先用 `requirements.lock.txt` 装齐锁定环境**，再跑 `reproduce.sh`——除 `rfq.pdf` 外 5/6 产物能逐字节复现（PDF 只差 reportlab 写入的元数据时间戳）。用系统默认 `python3` 配偏离 lock 的依赖，分层 PNG 会真实漂移。

## 内容

| 文件 | 是什么 | 由哪一步产生 |
|---|---|---|
| `scene.png` | 640×480 的合成场景（玻璃钟罩里的迷你森林山谷，脚本绘制） | 非本包产出，见下方说明 |
| `prompts.md` | 2 条双语提示词 + 负向词 + 参数，含系列名与交付形态 | `forge.py build` |
| `layers/layers/layer_0*.png` | 4 层分层 PNG（RGBA，带溢色） | `layer_split.py split` |
| `layers/cut/layer_0*.dxf` | 4 份刀模 DXF（毫米单位，可直接给工厂） | 同上 |
| `layers/spec.md` | 工厂规格：成品尺寸、层厚、间距、最细刀线、装配顺序 | 同上 |
| `layers/preview.png` | 分层效果预览（等距错位叠放） | 同上 |
| `layers/manifest.json` | 上面每个文件的 sha256 与参数快照 | 同上 |
| `rfq.pdf` | 一页 A4 横向加工询价单（4 层 · 50 件 · 刀模最细 2.19mm） | `quote_pack.py` |

## 怎么复现

```bash
python3 scripts/doctor.py --require-lock        # 锁定环境前置断言：版本不符直接拦
pip install -r requirements.lock.txt             # 若上一步提示版本偏离
bash examples/reproduce.sh                      # 重新生成 examples/ 下除 scene.png 外的全部
python3 scripts/qa_check.py --file examples/prompts.md    # 应为 0 error / 0 warn
```

## 三个诚实说明

1. **`scene.png` 是脚本画的合成场景，不是我拿 AI 出的成片。** 我没有可商用的真实成片，
   也不想用别人的图冒充。它的作用是让分层管线有一张可控输入——你要看真实效果，
   请拿自己的成图跑 `layer_split.py split`。
2. **分层质量取决于输入。** 这张图是为演示构造的（前中后景分明、边缘干净），
   所以 4 层拆得干净。**示例故意用 640×480 / 96dpi 跑**，是为了让包体里的图片总量压在门禁线内；
   真实生产请用长边 ≥ 2000px 的成图，`--dpi 300`。真实成片常有烟雾、透明折射与浅景深，分层会明显更难，
   `spec.md` 里会如实标注哪些层需要人工修补。
3. **`rfq.pdf` 里的价格栏是空的。** 本包只做「询价单」，不做报价与比价——
   报价要工厂给，比价是另一个技能（quote-compare）。
4. **`rfq.pdf` 不逐字节相同。** reportlab 会自动写 `CreationDate` / `ModDate` / `/ID`：锁定环境下正文一致，时间戳与随机 ID 每次不同。「同字节」只适用于除 PDF 外的 5/6 产物。

## 参数快照

```
forge:        forestvalley / cloche / handmodel / goldendusk / flatlay / healing
              / moss_tree / establish / seed=1311 / long_edge=1600 / count=2
layer_split:  --layers 4 --box-mm 120x90 --dpi 96（默认 cut=rect、depth=auto）
quote_pack:   --qty 50 --ref ADU-MW-001
```
