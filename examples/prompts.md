## 系列名：《玻璃钟罩里的迷你森林山谷》

- 交付形态：纯场景图：适合内容流量、壁纸、封面
- 目标模型：豆包 / 即梦（字节）
- 画幅：3:4（小红书 / 手机壁纸 / 商品主图竖版）　长边：1600px
- 图数：2　系列一致性锚点：载体 / 母题 / 材质 / 光线四项锁定（默认锁光；要冷暖对比加 --vary-light）

> 负向词处理：负向词已内联在下方提示词末尾（`负面词：…`），整段复制，不要只复制前半段。

### 第 1 张 · 全景交代整个世界的轮廓

**中文提示词**

```text
精细手工模型微缩世界，玻璃钟罩内的迷你森林山谷，有小溪与青苔石块，全景交代整个世界的轮廓，苔藓团当树冠，草叶当巨木，黄昏暖金色侧光，地面有长阴影，正俯视平铺构图，治愈安静的氛围，胶片质感，浅景深，高清细节，氛围感。负面词：低分辨率，模糊，噪点，过曝，死黑，低饱和度泥灰，AI 涂抹感，变形人偶，扭曲建筑，透视错乱，多余肢体，穿模，悬空无阴影，比例失真成大场景，水印，文字，logo，边框，多余物体，杂乱的背景杂物，真人摄影肖像，水彩画，厚涂油画，过度饱和，塑料廉价感，卡通大眼，游戏 CG 感过强
```

**英文提示词**

```text
A miniature world built as finely crafted handmade model, set inside a glass cloche: a miniature forest valley with a tiny stream and mossy rocks, wide establishing view of the whole world, moss clumps read as tree canopies, blades of grass as giant trunks, warm golden dusk side light with long ground shadows, flat-lay overhead composition, calm and healing mood, film grain, shallow depth of field, high detail, cinematic atmosphere. Negative: low resolution, blurry, noise, overexposed, crushed blacks, muddy desaturated colors, AI smearing, deformed figures, warped architecture, broken perspective, extra limbs, clipping, floating objects without shadow, scale reading as a full-size scene, watermark, text, logo, border, extra objects, cluttered background, photographic portrait of a real person, watercolor painting, thick oil painting, oversaturated, cheap plastic look, cartoon big eyes, overdone game CG.
```

**负面词**：低分辨率，模糊，噪点，过曝，死黑，低饱和度泥灰，AI 涂抹感，变形人偶，扭曲建筑，透视错乱，多余肢体，穿模，悬空无阴影，比例失真成大场景，水印，文字，logo，边框，多余物体，杂乱的背景杂物，真人摄影肖像，水彩画，厚涂油画，过度饱和，塑料廉价感，卡通大眼，游戏 CG 感过强

### 第 2 张 · 全景交代整个世界的轮廓

**中文提示词**

```text
精细手工模型微缩世界，玻璃钟罩内的迷你森林山谷，有小溪与青苔石块，全景交代整个世界的轮廓，苔藓团当树冠，草叶当巨木，黄昏暖金色侧光，地面有长阴影，正俯视平铺构图，治愈安静的氛围，胶片质感，浅景深，高清细节，氛围感。负面词：低分辨率，模糊，噪点，过曝，死黑，低饱和度泥灰，AI 涂抹感，变形人偶，扭曲建筑，透视错乱，多余肢体，穿模，悬空无阴影，比例失真成大场景，水印，文字，logo，边框，多余物体，杂乱的背景杂物，真人摄影肖像，水彩画，厚涂油画，过度饱和，塑料廉价感，卡通大眼，游戏 CG 感过强
```

**英文提示词**

```text
A miniature world built as finely crafted handmade model, set inside a glass cloche: a miniature forest valley with a tiny stream and mossy rocks, wide establishing view of the whole world, moss clumps read as tree canopies, blades of grass as giant trunks, warm golden dusk side light with long ground shadows, flat-lay overhead composition, calm and healing mood, film grain, shallow depth of field, high detail, cinematic atmosphere. Negative: low resolution, blurry, noise, overexposed, crushed blacks, muddy desaturated colors, AI smearing, deformed figures, warped architecture, broken perspective, extra limbs, clipping, floating objects without shadow, scale reading as a full-size scene, watermark, text, logo, border, extra objects, cluttered background, photographic portrait of a real person, watercolor painting, thick oil painting, oversaturated, cheap plastic look, cartoon big eyes, overdone game CG.
```

**负面词**：低分辨率，模糊，噪点，过曝，死黑，低饱和度泥灰，AI 涂抹感，变形人偶，扭曲建筑，透视错乱，多余肢体，穿模，悬空无阴影，比例失真成大场景，水印，文字，logo，边框，多余物体，杂乱的背景杂物，真人摄影肖像，水彩画，厚涂油画，过度饱和，塑料廉价感，卡通大眼，游戏 CG 感过强

**参数建议**

- 在提示词末尾以「负面词：」形式内联；比例在对话框或生成面板选择
- 画幅：3:4
- 商用提示：商用条款口径以官方协议最新章节为准，上线前须复核；详见 references/platform-terms.md

**交付前**：跑 `python3 scripts/qa_check.py --file <存下的提示词>.md`，再按 references/visual-qa.md 人工过一遍出图。

