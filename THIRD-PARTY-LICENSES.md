# 第三方依赖许可（THIRD-PARTY LICENSES）

**一句话：本包不打包任何第三方代码或素材，只在你 `pip install` 时把它们装到你的环境里。**
所以分发本包时，你不需要附带下面这些许可证全文；但你**实际运行**时用的是它们，边界如下。

## 运行时依赖

| 依赖 | 用于 | 许可证 | SPDX | 是否随包分发 |
|---|---|---|---|---|
| [reportlab](https://pypi.org/project/reportlab/) | 生成询价单 PDF（含中文 CID 字体 `STSong-Light`） | BSD 3-Clause | `BSD-3-Clause` | 否（pip 安装） |
| [numpy](https://pypi.org/project/numpy/) | 分层掩膜与形态学运算 | BSD 3-Clause | `BSD-3-Clause` | 否 |
| [Pillow](https://pypi.org/project/pillow/) | 读写 PNG、缩放、蒙版合成 | MIT-CMU（HPND 变体） | `MIT-CMU` | 否 |
| [PyYAML](https://pypi.org/project/PyYAML/) | 读 `SKILL.md` frontmatter 与配方库 | MIT | `MIT` | 否 |

已验证版本组合（`requirements.lock.txt` 锁的就是这两组）：

- Python 3.10+ → reportlab 5.1.2 / numpy 2.4.6 / Pillow 13.0.0 / PyYAML 6.0.4
- Python 3.9 → reportlab 3.6.13 / numpy 2.0.2 / Pillow 11.3.0 / PyYAML 6.0.3

## 可选依赖（不装也能跑）

| 依赖 | 用于 | 许可证 | 说明 |
|---|---|---|---|
| Ollama + `qwen2.5:14b` / `qwen3:14b` | 判官（重跑路由评测时才用） | Ollama MIT；模型各自许可（Qwen 系列为 Apache-2.0） | **模型权重不随包分发**；只在 `evals/` 复现时连本机 11434 端口 |
| torch | `layer_split --depth model` 的深度估计 | BSD 3-Clause | 不装则自动降级为 `heuristic`，`spec.md` 会注明 |

## 字体

PDF 使用 reportlab 自带的 Adobe CID 字体 `STSong-Light`，**不嵌入、不分发字体文件**，
只在你的机器上渲染。若你的用途要求嵌入字体（例如印刷厂印前检查），需要自行换字体并重验，
这不在本包的支持范围内。

## 素材

- `examples/scene.png`：本包脚本绘制的合成场景（几何图形合成），**非第三方作品**。
- 包内无任何外部图片、图标或字体文件。`assets/icon.png` 为自绘。
- 运行 `layer_split.py` 时你输入的成图，其版权与授权由**你**负责，本包不做任何声明。

## 你若再分发本包

MIT（见 `LICENSE`）允许你再分发、修改、商用，唯一义务是保留版权与许可声明。
但请注意：**MIT 不覆盖你的使用者从 PyPI 装到的那些库**——它们的许可证与义务（署名、
专利条款等）由上表各自的许可证决定，与本包无关。
