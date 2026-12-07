#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""把一张微缩世界成图拆成可直接投给工厂的分层文件包。

产出：分层 PNG（印刷用）＋ DXF 刀模 ＋ 工厂 spec ＋ 清单（含哈希）＋ 预览图。
设计原则：宁可输出「可解释的近似」，也不假装有真实深度模型。缺深度模型时会显式降级并告警。

用法：
    python3 scripts/layer_split.py split --image world.png --out out/
    python3 scripts/layer_split.py split --image world.png --layers 6 --box-mm 200x150 \
        --gap-mm 6 --bleed-mm 10 --dpi 300 --cut mask --out out/
    python3 scripts/layer_split.py selftest          # 用合成场景验证管线
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
except ImportError as exc:  # pragma: no cover
    print(json.dumps({"error": f"需要 numpy 与 Pillow：{exc}"}, ensure_ascii=False))
    raise SystemExit(2)

MM_PER_INCH = 25.4
# 物理常数：默认观看距离 400mm。层 i 距前景 gap*i 时，为保持视觉等大需放大 (D + d)/D。
DEFAULT_VIEW_MM = 400.0


# ---------------------------------------------------------------- 基础工具


def parse_size(text: str) -> tuple[float, float]:
    try:
        w, h = text.lower().replace("宇", "x").replace("*", "x").split("x")
        w_f, h_f = float(w), float(h)
    except Exception:
        raise argparse.ArgumentTypeError(f"尺寸要写成 200x150（毫米），收到：{text}")
    if w_f <= 0 or h_f <= 0:
        raise argparse.ArgumentTypeError("尺寸必须为正数")
    return w_f, h_f


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def to_array(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0


def to_image(arr: np.ndarray) -> Image.Image:
    return Image.fromarray(np.clip(arr * 255.0, 0, 255).astype(np.uint8))


def _box_blur(gray: np.ndarray, radius: int) -> np.ndarray:
    img = Image.fromarray(np.clip(gray * 255, 0, 255).astype(np.uint8))
    return np.asarray(img.filter(ImageFilter.BoxBlur(radius)), dtype=np.float32) / 255.0


def _norm(a: np.ndarray, lo: float = 2.0, hi: float = 98.0) -> np.ndarray:
    """按分位裁掉极端值后归一化，避免单个亮点把整张图压扁。"""
    if a.size == 0:
        return a
    p_lo, p_hi = np.percentile(a, [lo, hi])
    if p_hi - p_lo < 1e-6:
        return np.zeros_like(a, dtype=np.float32)
    return np.clip((a - p_lo) / (p_hi - p_lo), 0.0, 1.0).astype(np.float32)


# ---------------------------------------------------------------- 深度估计


def depth_from_model(rgb: Image.Image):
    """可选：若本机装了 torch + transformers 且模型可用，走真实单目深度。

    模型来源可用环境变量覆盖：`MWF_DEPTH_MODEL` 可以是 HF repo id，也可以是本地目录
    （先把权重下到本地再指过去，就能完全离线跑，也不受 HF 缓存清理逻辑影响）。
    """
    try:
        import torch  # noqa: F401
        from transformers import pipeline  # noqa: F401
    except Exception:
        return None, "no_torch"
    model_id = os.environ.get("MWF_DEPTH_MODEL",
                              "depth-anything/Depth-Anything-V2-Small-hf")
    try:
        from transformers import pipeline

        pipe = pipeline("depth-estimation", model=model_id)
        out = pipe(rgb)
        d = out["depth"]
        d = np.asarray(d, dtype=np.float32)
        if d.shape != (rgb.height, rgb.width):
            d = np.asarray(Image.fromarray(d).resize(rgb.size, Image.BICUBIC), dtype=np.float32)
        src = "depth_anything_v2_small" if "depth-anything" in str(model_id) else f"model:{Path(model_id).name}"
        return _norm(d), src
    except Exception as exc:  # 模型下载失败、版本不兼容
        return None, f"model_failed:{type(exc).__name__}"


def depth_heuristic(rgb: Image.Image) -> tuple[np.ndarray, list[str]]:
    """无深度模型时的替代方案：三个可解释的单目线索加权。

    1. 离焦线索：局部细节越多 = 越靠前（真实照片里前景锐、远景糊）
    2. 雾化线索：越亮、对比越低 = 越远（大气透视）
    3. 纵向线索：画面下方略偏近（微缩场景多为俯视/平视构图）
    权重刻意把细节线索压到主导，且整体只当作「分层的近似排序」，不是几何深度。
    """
    arr = to_array(rgb)
    gray = arr.mean(axis=2)
    h, w = gray.shape

    # 1) 局部锐度：Laplacian 绝对值再平滑
    # 用 edge 填充代替 np.roll：roll 是循环边界，顶边会吃到对面像素，
    # 结果是把天空误判成「最近」，前层直接变满幅。
    pad = np.pad(gray, 1, mode="edge")
    lap = (
        4.0 * pad[1:-1, 1:-1]
        - pad[:-2, 1:-1] - pad[2:, 1:-1]
        - pad[1:-1, :-2] - pad[1:-1, 2:]
    )
    sharp = _box_blur(np.abs(lap), max(2, min(h, w) // 160))

    # 2) 局部对比度
    mean_l = _box_blur(gray, max(2, min(h, w) // 60))
    var_l = np.clip(_box_blur(gray * gray, max(2, min(h, w) // 60)) - mean_l * mean_l, 0, None)
    contrast = np.sqrt(var_l)

    # 3) 纵向：底部为近
    ramp = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None].repeat(w, axis=1)

    d = (
        0.58 * _norm(np.log1p(sharp * 40.0))
        + 0.20 * (1.0 - _norm(mean_l * 0.6 + contrast * 1.6))
        + 0.22 * _norm(ramp)
    )
    d = _norm(d)
    # 关键一步：对深度图本身做强平滑。锐度线索本质是边缘检测，不抹平的话
    # 山脊线、树冠轮廓这类细边缘会被判成「最近」，在前层留下发丝状浮线。
    d = _box_blur(d, max(3, min(h, w) // 110))
    return _norm(d), ["defocus_sharpness:0.58", "haze_brightness:0.20", "vertical_ramp:0.22"]


def estimate_depth(rgb: Image.Image, mode: str):
    notes: list[str] = []
    if mode in ("auto", "model"):
        d, tag = depth_from_model(rgb)
        if d is not None:
            return d, "model", [f"depth_source:{tag}"]
        notes.append(f"深度模型不可用（{tag}），已降级为启发式近似")
        if mode == "model":
            return None, "failed", notes
    d, cues = depth_heuristic(rgb)
    return d, "heuristic", notes + ["depth_source:heuristic"] + cues


# ---------------------------------------------------------------- 分层


def alpha_masks(depth: np.ndarray, n: int) -> list[np.ndarray]:
    """累积式分层：第 i 层的着色区 = 「比该层更近或同层」的全部内容。

    为什么不是按分位切成互不相交的带：那样一棵树会被切成同心环（壳），
    打出来的实物是碎的。累积式则让后层是完整背板、前层只剩自己的剪影，
    叠起来才是真实的景深感。第 0 层 = 纯前景剪影，最后一层 = 满幅。
    """
    masks = []
    for i in range(n):
        if i == n - 1:
            masks.append(np.ones_like(depth, dtype=bool))
            continue
        thr = np.quantile(depth, 1.0 - (i + 1) / n)
        masks.append(depth >= thr)
    return masks


def largest_component(mask: np.ndarray) -> np.ndarray:
    """取最大连通块。异形刀模必须是一块，否则切下来会散。"""
    from collections import deque

    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    best = None
    best_size = 0
    for sy in range(h):
        row = np.nonzero(mask[sy] & ~seen[sy])[0]
        for sx in row:
            if seen[sy, sx]:
                continue
            q = deque([(sy, int(sx))])
            seen[sy, sx] = True
            comp = []
            while q:
                y, x = q.popleft()
                comp.append((y, x))
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
            if len(comp) > best_size:
                best_size, best = len(comp), comp
    out = np.zeros_like(mask, dtype=bool)
    for y, x in (best or []):
        out[y, x] = True
    return out


def feather_alpha(mask: np.ndarray, px: int = 1) -> np.ndarray:
    """边缘羽化 1–2px：UV 打印的硬边会出现锯齿与白边，羽化后叠层过渡更自然。"""
    img = Image.fromarray((mask * 255).astype(np.uint8))
    if px > 0:
        img = img.filter(ImageFilter.GaussianBlur(px))
    return np.asarray(img, dtype=np.float32) / 255.0


def _odd(n: int) -> int:
    return n if n % 2 == 1 else n + 1


def fill_holes(mask: np.ndarray, max_ratio: float = 0.12) -> tuple[np.ndarray, float]:
    """填掉被 mask 完全包围的小孔。

    深度阈值切出来的「等深线」常把物体切成闭合的环（树冠只剩一圈），
    实物上就成了镂空泡泡。只填小于画面 12% 的孔：再大的洞说明这一层本来
    就该是透空的（例如前景是一排栏杆），填了反而错。
    """
    try:
        from scipy import ndimage  # 可选依赖，有则更准
    except Exception:
        return mask, 0.0
    holes = ndimage.binary_fill_holes(mask) & (~mask)
    if not holes.any():
        return mask, 0.0
    labels, count = ndimage.label(holes)
    total = mask.size
    out = mask.copy()
    filled = 0.0
    for lid in range(1, count + 1):
        comp = labels == lid
        area = int(comp.sum())
        if area <= total * max_ratio:
            out |= comp
            filled += area / total
    return out, filled


def _open(mask: np.ndarray, k: int) -> np.ndarray:
    """形态学开运算，等效方形结构元边长 k（半径 r=(k-1)/2）。

    性能注意：Pillow 的 MinFilter 是暴力实现，核边长 k 的成本是 O(k²)；
    k 到 70 以上在 1200px 图上会跑到分钟级（自检被打成 SIGTERM 就是这么来的）。
    有 scipy 时改用「3×3 迭代 r 次」，成本降到 O(r)，且与方形结构元等价；
    没有 scipy 才退回 Pillow，并用 3×3 多次迭代近似同一个方形。
    """
    r = max(0, (k - 1) // 2)
    if r == 0 or k >= min(mask.shape):
        return mask
    try:
        from scipy import ndimage
        eroded = ndimage.binary_erosion(mask, iterations=r, border_value=0)
        return ndimage.binary_dilation(eroded, iterations=r, border_value=0)
    except ImportError:
        img = Image.fromarray((mask * 255).astype(np.uint8))
        for _ in range(r):  # 3×3 腐蚀重复 r 次 ≈ 方形结构元半径 r
            img = img.filter(ImageFilter.MinFilter(3))
        for _ in range(r):
            img = img.filter(ImageFilter.MaxFilter(3))
        return np.asarray(img, dtype=np.uint8) > 127


def px_from_mm(min_width_mm: float, mm_per_px: float) -> int:
    """把物理宽度阈值换算成结构元边长 k。

    开运算用边长 k 的方形结构元，等价于半径 r=(k-1)/2 的腐蚀，
    能抹掉宽度 < 2r = k-1 的结构。要抹掉 < min_width_mm 的结构，需 k-1 ≥ 宽度像素数。
    """
    if mm_per_px <= 0:
        return 3
    width_px = min_width_mm / mm_per_px
    return _odd(max(3, int(math.ceil(width_px)) + 1))


def min_feature_clean(mask: np.ndarray, min_px: int) -> tuple[np.ndarray, float, bool]:
    """开运算去掉细于 min_px 的结构。

    物理原因：UV 打印 + 激光切割做不出比 ~1.5mm 更细的独立着色带，
    留着只会在实物上变成断掉的浮线。
    返回 (清理后 mask, 被去掉的面积比, 是否因过度稀疏而保留原样)。
    """
    k = _odd(max(3, min_px))
    if k >= min(mask.shape):
        return mask, 0.0, False
    cleaned = _open(mask, k)
    removed = float(mask.mean() - cleaned.mean())
    if cleaned.mean() < 0.004:  # 清完几乎空了，说明这层本来就是碎点，保留原样由人工判断
        return mask, 0.0, True
    return cleaned, max(0.0, removed), False


def open_loss(mask: np.ndarray, k: int) -> float:
    """边长 k 的开运算会抹掉多少面积占比。清理的目标就是让这个值趋近 0。"""
    total = float(mask.sum())
    if total <= 0 or k >= min(mask.shape):
        return 0.0
    return float((total - float(_open(mask, k).sum())) / total)


def measure_min_feature_mm(mask: np.ndarray, mm_per_px: float, max_mm: float = 6.0,
                           tol: float = 0.004) -> float:
    """量出这一层实际的最细特征宽度（mm），用于给工厂一个数字而不是一句「请保证 ≥2mm」。

    口径是形态学粒度扫描：从半径 1px 起逐级开运算，找到第一个让面积损失超过 tol 的半径 r，
    该层的「最细可保留特征宽度」≈ 2r —— 即画面上存在一批占比已不可忽略的、宽度约 2r 的结构。
    这比「骨架点距离变换分位数」稳：分位数会被边缘单像素锯齿主导，始终报 1–2px。
    满幅层没有内部细结构，结果封顶在 max_mm，含义是「不低于该值」。
    """
    total = float(mask.sum())
    if total <= 0 or mm_per_px <= 0:
        return 0.0
    # 宽度 = 2r，所以半径上限是 max_mm/2/mm_per_px
    limit = min(int(min(mask.shape) // 2 - 1), int(max_mm / 2 / mm_per_px) + 1)
    for r in range(1, max(2, limit)):
        if (total - float(_open(mask, 2 * r + 1).sum())) / total > tol:
            return round(min(2 * r * mm_per_px, max_mm), 2)
    return round(min(2 * max(2, limit) * mm_per_px, max_mm), 2)


def ensure_single_piece(mask: np.ndarray, grow_px: int) -> np.ndarray:
    """闭运算 + 膨胀，保证刀模是一个整体（否则切下来会散成几块）。"""
    img = Image.fromarray((mask * 255).astype(np.uint8))
    k = _odd(max(3, grow_px * 2 + 1))
    if k < mask.shape[0] and k < mask.shape[1]:
        img = img.filter(ImageFilter.MaxFilter(k)).filter(ImageFilter.MinFilter(k))
        img = img.filter(ImageFilter.MaxFilter(_odd(max(3, grow_px * 2 + 1))))
    return np.asarray(img, dtype=np.uint8) > 127


# ---------------------------------------------------------------- 轮廓 → DXF


NBR8 = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]


def moore_trace(mask: np.ndarray) -> list[tuple[float, float]]:
    """Moore 邻域边界跟踪。返回 (x, y) 像素坐标。"""
    ys, xs = np.nonzero(mask)
    if ys.size == 0:
        return []
    si = int(ys.min())
    sj = int(np.nonzero(mask[si])[0][0])
    cur = (si, sj)
    back = (si, sj - 1)
    contour = [cur]
    limit = 4 * (ys.size + 16)
    for _ in range(limit):
        delta = (back[0] - cur[0], back[1] - cur[1])
        try:
            start = NBR8.index(delta)
        except ValueError:
            start = 0
        nxt = None
        for k in range(8):
            d = NBR8[(start + k) % 8]
            ny, nx = cur[0] + d[0], cur[1] + d[1]
            if 0 <= ny < mask.shape[0] and 0 <= nx < mask.shape[1] and mask[ny, nx]:
                nxt = (ny, nx)
                prev = NBR8[(start + k - 1) % 8]
                back = (cur[0] + prev[0], cur[1] + prev[1])
                break
        if nxt is None:
            break
        cur = nxt
        if cur == (si, sj) and len(contour) > 2:
            break
        contour.append(cur)
    return [(float(x), float(y)) for y, x in contour]


def rdp(points: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Douglas-Peucker 简化，让 DXF 点数落到切割机可接受范围。"""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        x1, y1 = points[i]
        x2, y2 = points[j]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy) or 1e-9
        far, far_d = -1, tol
        for k in range(i + 1, j):
            px, py = points[k]
            d = abs(dy * (px - x1) - dx * (py - y1)) / norm
            if d > far_d:
                far, far_d = k, d
        if far > 0:
            keep[far] = True
            stack.append((i, far))
            stack.append((far, j))
    return [p for p, k in zip(points, keep) if k]


def write_dxf(path: Path, entities: list[dict]) -> None:
    """极简 DXF R12：闭合 POLYLINE（刀模轮廓）+ CIRCLE（定位孔）。单位 mm，Y 轴向上。"""
    out: list[str] = ["0", "SECTION", "2", "ENTITIES"]
    for ent in entities:
        layer = ent["name"]
        for poly in ent.get("polys", []):
            if len(poly) < 3:
                continue
            out += ["0", "POLYLINE", "8", layer, "66", "1", "70", "1",
                    "10", "0.0", "20", "0.0", "30", "0.0"]
            for x, y in poly:
                out += ["0", "VERTEX", "8", layer, "10", f"{x:.3f}", "20", f"{y:.3f}", "30", "0.0"]
            out += ["0", "SEQEND"]
        for cx, cy, r in ent.get("holes", []):
            out += ["0", "CIRCLE", "8", layer, "10", f"{cx:.3f}", "20", f"{cy:.3f}",
                    "40", f"{r:.3f}"]
    out += ["0", "ENDSEC", "0", "EOF"]
    path.write_text("\n".join(out) + "\n", encoding="ascii")


def rect_polygon(w: float, h: float, r: float, seg: int = 6) -> list[tuple[float, float]]:
    """圆角矩形（mm，原点左下）。r=0 时退化为直角矩形。"""
    r = max(0.0, min(r, min(w, h) / 2 - 0.01))
    if r <= 0.01:
        return [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]
    pts: list[tuple[float, float]] = []
    corners = [
        (w - r, r, -90.0),
        (w - r, h - r, 0.0),
        (r, h - r, 90.0),
        (r, r, 180.0),
    ]
    for cx, cy, a0 in corners:
        for k in range(seg + 1):
            a = math.radians(a0 + 90.0 * k / seg)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


# ---------------------------------------------------------------- 组装


def build_layers(
    rgb: Image.Image,
    n_layers: int,
    cut_mode: str,
    box_mm: tuple[float, float],
    bleed_mm: float,
    gap_mm: float,
    view_mm: float,
    dpi: int,
    corner_mm: float,
    grow_px: int,
    depth_mode: str,
    min_width_mm: float = 1.5,
    max_trim: float = 0.08,
):
    depth, src, notes = estimate_depth(rgb, depth_mode)
    if depth is None:
        return None, None, notes

    masks = alpha_masks(depth, n_layers)
    arr = to_array(rgb)
    h, w = depth.shape

    base_w_mm = box_mm[0] + 2 * bleed_mm
    base_h_mm = box_mm[1] + 2 * bleed_mm

    layers = []
    for i, m in enumerate(masks):
        # 视觉等大补偿：层越深，印刷尺寸按观看距离等比放大
        scale = (view_mm + gap_mm * i) / view_mm
        keep = ensure_single_piece(m, grow_px) if cut_mode == "mask" else m

        # 源图像素 → 本层印刷毫米。必须逐层算：同一源像素在深层对应的物理尺寸更大，
        # 用统一常数会把最前层判松、最后层判紧。清理一律在源图尺度做，再按本层 mm 换算阈值。
        mm_per_px = (base_w_mm * scale) / w
        min_before = measure_min_feature_mm(keep, mm_per_px)
        k_needed = px_from_mm(min_width_mm, mm_per_px)
        keep, trimmed, kept_raw = min_feature_clean(keep, k_needed)
        keep, filled_ratio = fill_holes(keep)
        min_after = measure_min_feature_mm(keep, mm_per_px)
        # 闭环断言：清理就是为了让「低于阈值的结构面积占比」归零。
        # 若清理因过度稀疏而保底回退（kept_raw），这里会立刻反映出来。
        thin_loss = open_loss(keep, k_needed)

        w_mm = base_w_mm * scale
        h_mm = base_h_mm * scale
        px = (max(1, round(w_mm / MM_PER_INCH * dpi)), max(1, round(h_mm / MM_PER_INCH * dpi)))

        # RGBA：只在该层「拥有」的区域着色，其余保持透明（不上白墨，省钱且能透光）
        rgb_full = Image.fromarray(np.clip(arr * 255, 0, 255).astype(np.uint8))
        alpha_small = feather_alpha(keep.astype(np.float32), 1)
        alpha_img = Image.fromarray((alpha_small * 255).astype(np.uint8)).resize(px, Image.LANCZOS)
        layer_img = rgb_full.resize(px, Image.LANCZOS).convert("RGBA")
        layer_img.putalpha(alpha_img)

        # 刀模轮廓（mm，左下原点，Y 向上）
        if cut_mode == "mask":
            small = np.asarray(
                Image.fromarray((keep * 255).astype(np.uint8)).resize(
                    (min(800, w), min(800, h)), Image.BILINEAR
                ),
                dtype=np.uint8,
            ) > 127
            pts = moore_trace(small)
            sx = w_mm / small.shape[1]
            sy = h_mm / small.shape[0]
            poly = [(x * sx, h_mm - y * sy) for x, y in pts]
            tol = max(0.2, min(w_mm, h_mm) * 0.004)
            poly = rdp(poly, tol)
        else:
            poly = rect_polygon(w_mm, h_mm, corner_mm)

        layers.append({
            "index": i + 1,
            "depth_rank": "最前" if i == 0 else ("最后" if i == n_layers - 1 else f"第{i + 1}层"),
            "scale": round(scale, 4),
            "print_mm": (round(w_mm, 1), round(h_mm, 1)),
            "dpi": dpi,
            "print_px": px,
            "image": layer_img,
            "poly": poly,
            "gap_mm_from_front": round(gap_mm * i, 1),
            "ink_ratio": round(float(keep.mean()), 4),
            "trimmed_ratio": round(trimmed, 4),
            "filled_ratio": round(filled_ratio, 4),
            "mm_per_px": round(mm_per_px, 5),
            "min_feature_mm": min_after,
            "min_feature_before_mm": min_before,
            "thin_loss": round(thin_loss, 4),
            # 两条判据缺一不可：
            # ① thin_loss —— 清理后仍残留超细结构（清理没做成，切下来会断）
            # ② trim 上限 —— 为了达标把画面削掉太多（尺寸根本不够，该放大而不是删细节）
            "width_ok": thin_loss <= 0.01 and trimmed <= max_trim,
            "kept_raw": kept_raw,
        })
        # 记录被前层覆盖的面积，写进 spec 让工厂知道哪些区不印
        layers[-1]["hidden_ratio"] = round(float(masks[i - 1].mean()), 4) if i > 0 else 0.0
    return layers, src, notes


def _checker(size: tuple[int, int], cell: int = 12) -> Image.Image:
    """灰白棋盘底：用来在预览里区分「透明」与「白色内容」。"""
    w, h = size
    img = Image.new("RGB", (w, h), (255, 255, 255))
    dr = ImageDraw.Draw(img)
    for y in range(0, h, cell):
        for x in range(0, w, cell):
            if (x // cell + y // cell) % 2 == 0:
                dr.rectangle([x, y, x + cell - 1, y + cell - 1], fill=(226, 229, 234))
    return img


def make_preview(layers, path: Path) -> None:
    """四宫格预览：棋盘底能看到每层的透明区，直接判断层序对不对。"""
    sw, sh = 420, 300
    pad = 14
    canvas = Image.new("RGB", (sw * 2 + pad * 3, sh * 2 + pad * 3), (246, 247, 249))
    dr = ImageDraw.Draw(canvas)
    for idx, lay in enumerate(layers[:4]):
        thumb = lay["image"].convert("RGBA")
        thumb.thumbnail((sw - 24, sh - 46), Image.LANCZOS)
        col, row = idx % 2, idx // 2
        x = pad + col * (sw + pad) + (sw - thumb.width) // 2
        y = pad + row * (sh + pad) + 28
        base = _checker(thumb.size)
        base.paste(thumb, (0, 0), thumb)
        canvas.paste(base, (x, y))
        dr.rectangle([x - 1, y - 1, x + thumb.width, y + thumb.height], outline=(203, 208, 214))
        dr.text((pad + col * (sw + pad) + 4, pad + row * (sh + pad) + 8),
                f"L{lay['index']} {lay['depth_rank']} x{lay['scale']} ink {lay['ink_ratio']:.0%}",
                fill=(38, 42, 48))
    canvas.save(path, "PNG", optimize=True)


def write_spec(out_dir: Path, layers, meta: dict, notes: list[str], src_res: tuple[int, int]) -> Path:
    box_w, box_h = meta["box_mm"]
    need_px = (round(box_w / MM_PER_INCH * meta["dpi"]), round(box_h / MM_PER_INCH * meta["dpi"]))
    soft = src_res[0] < need_px[0] * 0.9
    rows = "\n".join(
        f"| L{l['index']} | {l['depth_rank']} | {l['print_mm'][0]} × {l['print_mm'][1]} mm | "
        f"{l['print_px'][0]} × {l['print_px'][1]} px | ×{l['scale']} | "
        f"{l.get('min_feature_mm', 0)} mm {'✓' if l.get('width_ok') else '✗'} | "
        f"{l['gap_mm_from_front']} mm | `layers/layer_{l['index']:02d}.png` | "
        f"`cut/layer_{l['index']:02d}.dxf` |"
        for l in layers
    )
    n_layers = len(layers)  # 单独取名，避免与上面的循环变量 n 撞名
    warn = []
    if soft:
        warn.append(
            f"- 源图 {src_res[0]}×{src_res[1]}px，做 {box_w}×{box_h}mm @ {meta['dpi']}dpi 需要约 "
            f"{need_px[0]}×{need_px[1]}px。当前会偏软，印刷前建议先放大到 "
            f"{int(need_px[0] * 1.05)}px 宽（2× upscale + 轻度锐化），或把成品尺寸缩到 {round(box_w * 0.7)}mm。"
        )
    for n in notes:
        if n.startswith("深度模型不可用"):
            warn.append(f"- {n}。当前分层是**启发式近似**，必须人工看 `preview.png` 确认层序对不对，"
                        f"错层会导致前景跑到背景后面。")
    if meta["cut_mode"] == "mask":
        warn.append("- 异形刀模已做闭运算+膨胀保证单块；但细颈仍是断裂主因，逐层实测见上表「最细特征」列。")
    thin_layers = [l for l in layers if not l.get("width_ok", True)]
    if thin_layers:
        residual = [l for l in thin_layers if l["thin_loss"] > 0.01]
        overcut = [l for l in thin_layers if l["trimmed_ratio"] > meta.get("max_trim", 0.08)]
        lines = []
        if residual:
            lines.append("残留超细结构：" + "、".join(
                f"L{l['index']}（超细面积 {l['thin_loss'] * 100:.1f}%）" for l in residual))
        if overcut:
            lines.append("清理代价过大：" + "、".join(
                f"L{l['index']}（削掉 {l['trimmed_ratio'] * 100:.1f}% 画面）" for l in overcut))
        warn.append(
            f"- **{len(thin_layers)} 层不满足 {meta.get('min_width_mm', 1.5)}mm 最小特征**。"
            + "；".join(lines)
            + f"。改法按成本排序：① 成品尺寸放大到 {round(box_w * 1.4)}×{round(box_h * 1.4)}mm"
              f"（特征宽度等比上升，最省事）；② 减 1–2 层，让层间分界落在结构简单处；"
              f"③ 回源图重出，把该区域画得更粗更连通。**不要靠删细节硬凑达标**——"
              f"那是把这层的内容换成了另一种错。"
        )
    kept = [l["index"] for l in layers if l.get("kept_raw")]
    if kept:
        warn.append(
            f"- L{kept} 清理后只剩零星碎块，已按原样保留（自动清理会把它抹空）。"
            f"这几层必须人工看 `preview.png`：碎块若在实物上无法成型，需回源图重画该区域。"
        )

    body = f"""# 工厂投产 spec · 分层景深盒

> 自动生成，参数与源图绑定。改参数请重跑 `layer_split.py split`，不要手改本文件。
> 生成时间参数：层数 {meta["n_layers"]} · 视窗 {box_w}×{box_h} mm · 出血 {meta["bleed_mm"]} mm ·
> 层间距 {meta["gap_mm"]} mm · 观看距离 {meta["view_mm"]} mm · {meta["dpi"]} dpi

## 一、分层清单

| 层 | 位置 | 印刷尺寸 | 像素 | 缩放 | 刀模最细 | 距前层深 | 印刷文件 | 刀模 |
|---|---|---|---|---|---|---|---|---|
{rows}

**层号约定**：L1 最靠近观看者，L{n_layers} 最靠后。装配时**从后往前**装。

**「刀模最细」是什么**：这一层着色区/切割轮廓上最细处的宽度，判的是「切开会不会断」。
它**不**衡量画面内部印刷细节的线宽 —— UV 平板打印可稳定输出 0.1–0.3mm 的线宽，比刀模下限细得多，
两者不是同一条判据。所以某些层刀模最细 6mm，画面里仍然可以有很细的线条，这是正常的。

## 二、材料与工艺（下单话术，可直接粘给工厂）

> 定制亚克力分层景深盒，{len(layers)} 层。
> 每层：3mm 透明亚克力，正面 UV 平板打印（白墨打底 + 彩墨），背面覆哑光膜防划；
> 按提供的 DXF 激光切割，圆角 {meta["corner_mm"]}mm；
> 层间距 {meta["gap_mm"]}mm，用同厚度亚克力垫片定位，{meta["hole_count"]} 个 Ø3mm 定位孔对齐；
> 外层配 {meta["led"]} LED 底座（暖白 3000K，USB 供电，非电池）+ 黑色内框遮边；
> 包装：双面覆膜 + EPE 内衬 + 天地盖礼盒。
> 数量：{meta["qty_note"]}（先做 1 件样品，确认色差与层间距后再批量）。

## 三、装配顺序

1. L{n_layers}（最后）先放进背板槽位，灯带贴在外框内侧，避免直射眼睛。
2. 依次向前叠放，每层之间放垫片，用定位孔穿销钉对齐，**不要靠目测**。
3. L1 装完再扣前框；前框与 L1 之间留 3–5mm 空隙，避免反光叠影。
4. 通电试亮，从正面 30° 与 0° 两个角度看层序是否成立。

## 四、验收标准（打样回来逐条打勾）

- [ ] 分层顺序正确：前景不透明处遮住后景，无「后景压前景」
- [ ] 层与层之间无露白边（出血 {meta["bleed_mm"]}mm 是否够）
- [ ] 同色块跨层色差 ΔE ≤ 3（重点看天空与水体渐变处）
- [ ] UV 打印白墨打底均匀，透光看无网点、无漏白
- [ ] 切割边缘无崩边、无焦黄；逐层最细特征 ≥ {meta.get("min_width_mm", 1.5)}mm（实测值见上表，✗ 行必须返工）
- [ ] 定位孔对齐误差 ≤ 0.5mm，叠放后整体不歪斜
- [ ] LED 亮度均匀，最亮处不过曝（画面高光仍有细节）
- [ ] 运输测试：1m 跌落无破裂、无划伤

## 五、风险与告警

{chr(10).join(warn) if warn else "- 无自动告警。仍需人工核对层序与色差。"}

## 六、文件清单

- `layers/layer_XX.png`：每层印刷文件（已含缩放与出血，直接按标注尺寸输出即可）
- `cut/layer_XX.dxf`：每层刀模（mm，原点左下，Y 轴向上，含定位孔）
- `preview.png`：层序预览，给客户确认用
- `manifest.json`：文件与哈希，随单存档
"""
    path = out_dir / "spec.md"
    path.write_text(body, encoding="utf-8")
    return path


def cmd_split(args) -> int:
    src = Path(args.image)
    if not src.exists():
        print(json.dumps({"error": f"找不到图片：{src}"}, ensure_ascii=False))
        return 2
    if not 2 <= args.layers <= 8:
        print(json.dumps({"error": "层数需在 2–8 之间：少于 2 没有景深，多于 8 装配公差会吃掉效果"},
                         ensure_ascii=False))
        return 2

    rgb = Image.open(src)
    if rgb.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", rgb.size, (255, 255, 255))
        rgba = rgb.convert("RGBA")
        bg.paste(rgba, mask=rgba.split()[-1])
        rgb = bg
    rgb = rgb.convert("RGB")
    src_res = rgb.size
    if max(src_res) > 2400:
        k = 2400 / max(src_res)
        rgb = rgb.resize((max(1, int(src_res[0] * k)), max(1, int(src_res[1] * k))), Image.LANCZOS)

    out_dir = Path(args.out)
    for sub in ("layers", "cut"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)

    layers, depth_src, notes = build_layers(
        rgb, args.layers, args.cut, args.box_mm, args.bleed_mm, args.gap_mm,
        args.view_distance_mm, args.dpi, args.corner_mm, args.grow_px, args.depth,
        args.min_width_mm, args.max_trim,
    )
    if layers is None:
        print(json.dumps({"error": "深度估计失败，且未允许降级。去掉 --depth model 可走启发式", "notes": notes},
                         ensure_ascii=False))
        return 3

    files: list[Path] = []
    for lay in layers:
        p = out_dir / "layers" / f"layer_{lay['index']:02d}.png"
        lay["image"].save(p, "PNG", dpi=(args.dpi, args.dpi), optimize=True)
        files.append(p)
        d = out_dir / "cut" / f"layer_{lay['index']:02d}.dxf"
        w_mm, h_mm = lay["print_mm"]
        # 两孔沿竖中线错开，避免同轴装配时装反；坐标钳制在板内，小尺寸也不会越界
        inset = max(6.0, min(18.0, w_mm * 0.1))
        off = max(4.0, min(30.0, h_mm * 0.12))
        holes = [
            (inset, max(6.0, h_mm / 2 - off), 1.5),
            (w_mm - inset, min(h_mm - 6.0, h_mm / 2 + off), 1.5),
        ]
        write_dxf(d, [{"name": f"L{lay['index']:02d}_CUT", "polys": [lay["poly"]], "holes": holes}])
        files.append(d)
        lay["cut_mm"] = (w_mm, h_mm)

    prev = out_dir / "preview.png"
    make_preview(layers, prev)
    files.append(prev)

    meta = {
        "box_mm": args.box_mm,
        "bleed_mm": args.bleed_mm,
        "gap_mm": args.gap_mm,
        "view_mm": args.view_distance_mm,
        "dpi": args.dpi,
        "n_layers": args.layers,
        "cut_mode": args.cut,
        "corner_mm": args.corner_mm,
        "hole_count": 2,
        "led": "暖白",
        "qty_note": "1 件打样",
        "depth_source": depth_src,
        "source_image": str(src),
        "source_res": list(src_res),
        "min_width_mm": args.min_width_mm,
        "max_trim": args.max_trim,
        "width_fail_layers": [l["index"] for l in layers if not l["width_ok"]],
    }
    spec = write_spec(out_dir, layers, meta, notes, src_res)
    files.append(spec)

    manifest = {
        "version": "1.1.0",
        "tool": "layer_split.py",
        "params": {k: v for k, v in meta.items() if k != "source_image"},
        "layers": [
            {k: v for k, v in lay.items() if k in
             ("index", "depth_rank", "scale", "print_mm", "print_px", "gap_mm_from_front",
               "ink_ratio", "hidden_ratio", "trimmed_ratio", "filled_ratio",
               "mm_per_px", "min_feature_mm", "min_feature_before_mm", "thin_loss",
               "width_ok", "kept_raw")}
            for lay in layers
        ],
        "notes": notes,
        # 刀模矢量路径（mm，左下原点，Y 向上）。quote_pack.py 直接用它画询价单，不必反解 DXF。
        "cut_paths": {str(lay["index"]): [[round(x, 2), round(y, 2)] for x, y in lay["poly"]]
                      for lay in layers},
        "files": [{"path": str(p.relative_to(out_dir)), "bytes": p.stat().st_size, "sha256": sha256_of(p)}
                  for p in files],
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                          encoding="utf-8")

    if args.json:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        print(f"分层完成：{len(layers)} 层 → {out_dir}")
        print(f"深度来源：{depth_src}")
        for n in notes:
            print(f"  注意：{n}")
        for lay in layers:
            if lay["width_ok"]:
                flag = ""
            elif lay["thin_loss"] > 0.01:
                flag = f"  ← 残留超细 {lay['thin_loss'] * 100:.1f}%，切割会断"
            else:
                flag = f"  ← 为达标削掉 {lay['trimmed_ratio'] * 100:.1f}% 画面，尺寸不够"
            print(f"  L{lay['index']} {lay['depth_rank']}  ×{lay['scale']}  "
                  f"{lay['print_mm'][0]}×{lay['print_mm'][1]}mm  {lay['print_px'][0]}×{lay['print_px'][1]}px  "
                  f"最细 {lay['min_feature_mm']}mm{flag}")
        print(f"  总文件 {len(files)} 个（含 spec.md / preview.png / manifest.json）")

    fails = [l["index"] for l in layers if not l["width_ok"]]
    if fails and args.strict_width:
        print(json.dumps({"error": f"L{fails} 不满足 {args.min_width_mm}mm 最小特征："
                                   f"残留超细 {[l['index'] for l in layers if l['thin_loss'] > 0.01]}，"
                                   f"清理削幅 {[l['index'] for l in layers if l['trimmed_ratio'] > args.max_trim]}。"
                                   f"优先放大成品尺寸或减层，不要靠删细节硬凑"},
                         ensure_ascii=False))
        return 4
    return 0


def cmd_batch(args) -> int:
    """批量质检：同一套参数跑一批图，只为回答「哪几张做不出来、为什么」。

    单张 split 是交付用；batch 是投产前筛图用 —— 一张张看 spec 会漏掉失败项。
    每张都走真实命令行，参数写错时立刻暴露。
    """
    import contextlib
    import io

    box_txt = f"{args.box_mm[0]:g}x{args.box_mm[1]:g}"
    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)

    rows, report = [], {"params": {"layers": args.layers, "box_mm": list(args.box_mm),
                                   "cut": args.cut, "min_width_mm": args.min_width_mm,
                                   "max_trim": args.max_trim},
                        "images": []}
    for img in args.images:
        src = Path(img)
        if not src.exists():
            report["images"].append({"image": img, "error": "找不到文件"})
            rows.append((src.name, "—", "—", "—", "文件不存在"))
            continue
        out = out_root / src.stem
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main([
                "split", "--image", str(src), "--out", str(out),
                "--layers", str(args.layers), "--box-mm", box_txt, "--cut", args.cut,
                "--min-width-mm", str(args.min_width_mm), "--max-trim", str(args.max_trim),
                "--json",
            ])
        if code != 0:
            msg = buf.getvalue().strip().splitlines()[-1:] or ["未知错误"]
            report["images"].append({"image": img, "error": msg[0][:160]})
            rows.append((src.name, "—", "—", "—", "执行失败"))
            continue
        d = json.loads(buf.getvalue())
        layers = d["layers"]
        bad = [l for l in layers if not l["width_ok"]]
        minf = min(l["min_feature_mm"] for l in layers)
        maxcut = max(l["trimmed_ratio"] for l in layers)
        verdict = "可投产" if not bad else f"{len(bad)}/{len(layers)} 层不达标"
        rows.append((src.name, f"{minf}", f"{maxcut * 100:.1f}%", f"{len(bad)}/{len(layers)}", verdict))
        report["images"].append({
            "image": img, "out": str(out), "min_feature_mm": minf,
            "max_trim_ratio": round(maxcut, 4), "fail_layers": [l["index"] for l in bad],
            "layers": [{k: l[k] for k in ("index", "min_feature_mm", "thin_loss",
                                          "trimmed_ratio", "width_ok")} for l in layers],
        })

    head = ("图", "刀模最细mm", "最大削幅", "不达标层", "判定")
    widths = [max(len(str(r[i])) for r in [head] + rows) for i in range(5)]
    line = "  ".join(str(head[i]).ljust(widths[i]) for i in range(5))
    print(line)
    print("-" * (sum(widths) + 8))
    for r in rows:
        print("  ".join(str(r[i]).ljust(widths[i]) for i in range(5)))

    bad_n = sum(1 for im in report["images"] if im.get("fail_layers") or im.get("error"))
    report["summary"] = {"total": len(args.images), "failed": bad_n,
                         "threshold": {"min_width_mm": args.min_width_mm, "max_trim": args.max_trim}}
    (out_root / "batch_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n{len(args.images) - bad_n}/{len(args.images)} 张可投产 · 报告 {out_root / 'batch_report.json'}")
    if bad_n and args.strict_width:
        return 4
    return 0


def synth_scene(w: int = 1024, h: int = 1280) -> Image.Image:
    """合成一张有明确前中后的测试场景，用来验证层序而不是验证审美。"""
    img = Image.new("RGB", (w, h), (232, 240, 247))
    dr = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        dr.line([(0, y), (w, y)], fill=(int(226 - 40 * t), int(236 - 30 * t), int(246 - 30 * t)))
    dr.ellipse([w * 0.55, h * 0.06, w * 0.86, h * 0.30], fill=(255, 246, 214))  # 远处太阳
    dr.polygon([(0, h * 0.52), (w * 0.28, h * 0.30), (w * 0.55, h * 0.52)], fill=(178, 196, 212))
    dr.polygon([(w * 0.30, h * 0.52), (w * 0.62, h * 0.26), (w * 0.95, h * 0.52)], fill=(150, 172, 192))
    dr.rectangle([0, h * 0.50, w, h], fill=(126, 158, 118))  # 地面
    # 中景：树
    for i in range(5):
        cx = w * (0.12 + 0.18 * i)
        dr.rectangle([cx - 6, h * 0.50, cx + 6, h * 0.62], fill=(96, 74, 58))
        dr.ellipse([cx - 46, h * 0.42, cx + 46, h * 0.56], fill=(74, 140, 90))
    # 前景：大石头与小路（高细节）
    dr.polygon([(0, h), (0, h * 0.72), (w * 0.34, h * 0.80), (w * 0.30, h)], fill=(112, 108, 100))
    dr.polygon([(w * 0.55, h), (w * 0.66, h * 0.78), (w, h * 0.82), (w, h)], fill=(92, 90, 86))
    for i in range(260):  # 前景细节纹理
        x = int((i * 379) % w)
        y = int(h * 0.83 + (i * 211) % int(h * 0.17))
        dr.point((x, y), fill=(60, 58, 54))
    return img


def cmd_selftest(args) -> int:
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="layer_split_selftest_"))
    src = tmp / "scene.png"
    synth_scene().save(src)
    # 走真实命令行而不是手搓 Namespace：参数名写错时自检必须能抓到
    rc = main([
        "split", "--image", str(src), "--out", str(tmp / "out"),
        "--layers", "4", "--box-mm", "200x150", "--bleed-mm", "10",
        "--gap-mm", "6", "--dpi", "300", "--cut", "rect",
    ])
    if rc != 0:
        return rc
    out = tmp / "out"
    checks = []
    checks.append(("分层文件数 = 4", len(list((out / "layers").glob("*.png"))) == 4))
    checks.append(("刀模文件数 = 4", len(list((out / "cut").glob("*.dxf"))) == 4))
    checks.append(("spec.md 存在", (out / "spec.md").exists()))
    checks.append(("manifest.json 可解析", bool(json.loads((out / "manifest.json").read_text("utf-8")))))
    dxf = (out / "cut" / "layer_01.dxf").read_text("ascii")
    checks.append(("DXF 含闭合 POLYLINE", "POLYLINE" in dxf and "\n70\n1\n" in dxf))
    checks.append(("DXF 含定位孔", "CIRCLE" in dxf))
    # 层序校验：合成场景底部（前景）应集中在 L1
    arr = np.asarray(Image.open(out / "layers" / "layer_01.png").convert("L"), dtype=np.float32)
    spec = json.loads((out / "manifest.json").read_text("utf-8"))
    checks.append(("越靠后着色区越大", [l["ink_ratio"] for l in spec["layers"]] ==
                                          sorted(l["ink_ratio"] for l in spec["layers"])))
    checks.append(("最后一层满幅", abs(spec["layers"][-1]["ink_ratio"] - 1.0) < 0.001))
    alpha = np.asarray(Image.open(out / "layers" / "layer_01.png").convert("RGBA"))[..., 3]
    checks.append(("前层含透明区", (alpha < 10).mean() > 0.15))
    checks.append(("缩放随层深递增", [l["scale"] for l in spec["layers"]] == sorted(l["scale"] for l in spec["layers"])))

    # ---- 最小特征宽度（v1.2）：口径必须跟物理尺寸走，而不是跟源图像素数走 ----
    checks.append(("每层量出最细特征", all(l.get("min_feature_mm", 0) > 0 for l in spec["layers"])))
    checks.append(("默认阈值下宽度达标", all(l["width_ok"] for l in spec["layers"])))
    checks.append(("spec 含最细特征列", "最细特征" in (out / "spec.md").read_text("utf-8")))

    import contextlib
    import io

    def run_quiet(argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(argv)
        return code, buf.getvalue()

    # 同一张图做成两种成品尺寸：mm/px 必须按物理宽等比变化。
    # 旧实现用 min(h,w)*0.011 定阈值，两种尺寸下 min_px 完全相同 —— 这条就是防它回潮。
    base_small = 200 + 2 * 10
    base_big = 400 + 2 * 10
    code_big, txt_big = run_quiet([
        "split", "--image", str(src), "--out", str(tmp / "out_big"),
        "--layers", "3", "--box-mm", "400x400", "--json",
    ])
    big = json.loads(txt_big) if code_big == 0 else {"layers": []}
    ratio = (big["layers"][0]["mm_per_px"] / spec["layers"][0]["mm_per_px"]) if big["layers"] else 0
    expect = base_big / base_small
    checks.append((f"mm/px 随物理尺寸等比变化（{ratio:.3f} ≈ {expect:.3f}）",
                   abs(ratio - expect) / expect < 0.02))
    checks.append(("每层记录了削幅与超细面积",
                   all("trimmed_ratio" in l and "thin_loss" in l for l in spec["layers"])))

    # 极端阈值必须被拦下，否则断言等于摆设
    code_bad, _ = run_quiet([
        "split", "--image", str(src), "--out", str(tmp / "out_bad"),
        "--layers", "3", "--min-width-mm", "30", "--strict-width",
    ])
    checks.append(("超严阈值触发拒绝（退出码 4）", code_bad == 4))

    # 直接验证度量本身：哑铃形 mask 的细桥必须被判超细，加粗后必须通过。
    # 不靠真实图，是因为真实图的 mask 是实心区块，桥宽不可控、断言会随图漂移。
    dumbbell = np.zeros((240, 400), bool)
    yy, xx = np.ogrid[:240, :400]
    dumbbell |= (yy - 120) ** 2 + (xx - 80) ** 2 <= 70 ** 2
    dumbbell |= (yy - 120) ** 2 + (xx - 320) ** 2 <= 70 ** 2
    thin_bridge = dumbbell.copy()
    thin_bridge[117:123, 80:320] = True   # 6px 桥
    thick_bridge = dumbbell.copy()
    thick_bridge[110:134, 80:320] = True  # 24px 桥
    mmpp = 0.2                             # 6px → 1.2mm，24px → 4.8mm
    tol = 0.01
    checks.append((f"细桥（{6 * mmpp:.1f}mm 当量）被判超细",
                   open_loss(thin_bridge, px_from_mm(1.5, mmpp)) > tol))
    checks.append((f"粗桥（{24 * mmpp:.1f}mm 当量）通过",
                   open_loss(thick_bridge, px_from_mm(1.5, mmpp)) <= tol))
    checks.append(("细桥实测宽度≈桥宽",
                   abs(measure_min_feature_mm(thin_bridge, mmpp) - 6 * mmpp) < 0.45))

    ok = all(v for _, v in checks)
    for name, v in checks:
        print(("PASS " if v else "FAIL ") + name)
    print(("全部通过" if ok else "存在失败项") + f" · 产物留在 {out}")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="layer_split.py",
        description="把一张微缩世界成图拆成「分层 PNG + DXF 刀模 + 工厂 spec」，用于实体化交付。",
    )
    sub = ap.add_subparsers(dest="cmd")

    sp = sub.add_parser("split", help="执行分层并输出可投产文件")
    sp.add_argument("--image", required=True, help="成图路径（建议长边 ≥ 2000px）")
    sp.add_argument("--out", required=True, help="输出目录")
    sp.add_argument("--layers", type=int, default=5, help="层数 2–8，默认 5")
    sp.add_argument("--box-mm", type=parse_size, default=parse_size("200x150"),
                    help="成品视窗尺寸，如 200x150（毫米）")
    sp.add_argument("--bleed-mm", type=float, default=10.0, help="四周出血，默认 10mm")
    sp.add_argument("--gap-mm", type=float, default=6.0, help="层间距，默认 6mm")
    sp.add_argument("--view-distance-mm", type=float, default=DEFAULT_VIEW_MM,
                    help="观看距离，决定各层放大比例，默认 400mm")
    sp.add_argument("--dpi", type=int, default=300, help="印刷 dpi，默认 300")
    sp.add_argument("--cut", choices=("rect", "mask"), default="rect",
                    help="rect=圆角矩形（便宜好做）；mask=按画面的异形轮廓")
    sp.add_argument("--corner-mm", type=float, default=3.0, help="rect 模式的圆角半径")
    sp.add_argument("--grow-px", type=int, default=6, help="mask 模式的膨胀像素，保证单块")
    sp.add_argument("--depth", choices=("auto", "heuristic", "model"), default="auto",
                    help="auto=有深度模型就用，没有就降级；model=没有则报错")
    sp.add_argument("--min-width-mm", type=float, default=1.5,
                    help="最小可印/可切特征宽度，默认 1.5mm（亚克力 UV 打印的工艺下限）")
    sp.add_argument("--max-trim", type=float, default=0.08,
                    help="允许为达标削掉的面积比上限，默认 0.08（超过说明成品尺寸不够，该放大而非删细节）")
    sp.add_argument("--strict-width", action="store_true",
                    help="任一层实测最细特征低于 --min-width-mm 时以非零码退出，用于批量质检")
    sp.add_argument("--json", action="store_true")

    st = sub.add_parser("selftest", help="用合成场景跑一遍完整管线")
    st.add_argument("--json", action="store_true")

    bp = sub.add_parser("batch", help="批量质检：一批图按同一参数跑，列出哪几张做不出来")
    bp.add_argument("--images", nargs="+", required=True, help="一批成图路径")
    bp.add_argument("--out", required=True, help="输出根目录（每张图一个子目录）")
    bp.add_argument("--layers", type=int, default=4, help="层数 2–8，默认 4")
    bp.add_argument("--box-mm", type=parse_size, default=parse_size("200x150"), help="成品视窗尺寸")
    bp.add_argument("--cut", choices=("rect", "mask"), default="mask", help="批量筛图默认用异形刀模")
    bp.add_argument("--min-width-mm", type=float, default=1.5, help="最小可印特征宽度，默认 1.5mm")
    bp.add_argument("--max-trim", type=float, default=0.08, help="允许削幅上限，默认 0.08")
    bp.add_argument("--strict-width", action="store_true", help="有任一张不达标即非零退出")

    args = ap.parse_args(argv)
    if args.cmd == "split":
        return cmd_split(args)
    if args.cmd == "selftest":
        return cmd_selftest(args)
    if args.cmd == "batch":
        return cmd_batch(args)
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
