# 跨平台量脸复核计划

> 当前所有 `face_box_px` 读数来自 macOS Vision；非 macOS 不能直接复现。本文件是复核协议，不是已完成证据。

## 目标

在 Linux/Windows 上找一个能稳定输出「脸部矩形宽」的检测器，与 Vision 做同一批图的 A/B：

1. 取 `references/口径示意框.png` + 20 张已测图；
2. 用 Vision 与候选检测器各跑一遍，IoU-NMS 去重；
3. 比较 `face_box_px` 的 mean ratio / sd / 最大偏差；
4. 若 mean ratio 在 1.00±0.10、最大偏差 <15%，才可写「跨平台可复现」；
5. 否则只写「人工量法可跨平台，自动读数仅 macOS」。

## 候选

- OpenCV Haar / YuNet；
- MediaPipe Face Detection；
- 其他能输出矩形框的本地模型。

## 当前

- 跨平台 A/B：**0 次**；非 macOS 只能人工量或另找检测器。
