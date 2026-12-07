#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""路由准确率的置信区间（Wilson 区间 + 配对差值区间）。

为什么需要它：v1.13.0 只报了 0.7273 这一个点估计，而留出集只有 22 条计分——
单条错就动 4.5 个点。没有区间，这个数字无法用于任何决策（既不能证明达标，也不能证明不达标）。

Wilson 而不是 Wald：样本小、比例接近 0.5 时 Wald 区间会越界（<0 或 >1），Wilson 不会。
配对差值用 Wald 近似（两轮同一批探针时，按配对二项差算）。
"""
from __future__ import annotations

import json
import math
import pathlib


__all__ = ["main", "wilson", "mcnemar"]


class _Here(type(pathlib.Path())):
    """`here / "name"`：本目录没有就去 archive/ 找（1.16.9 历史批次归档后仍可配对检验）。

    用子类而不是批量改 21 处 `here / "x"`：那种替换会改坏 `(here / "x").exists()`
    这类表达式，少一个括号就是语法错，而 CI 脚本的语法错最难被发现。
    """

    def __truediv__(self, key):
        direct = super().__truediv__(key)
        if isinstance(key, str) and not direct.exists():
            archived = pathlib.Path(self) / "archive" / key
            if archived.exists():
                return archived
        return direct

import sys


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - half) / d, (c + half) / d)


def wilson_halfwidth(k: int, n: int) -> float:
    lo, hi = wilson(k, n)
    return (hi - lo) / 2 * 100


def summarize(paths: dict[str, pathlib.Path]) -> dict:
    out = {"rounds": {}, "note": "Wilson 95% 区间；n 为实际计分条数（不含边界题与基础设施失败）"}
    for label, p in paths.items():
        if not p.exists():
            out["rounds"][label] = {"missing": str(p)}
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        judges = {}
        for j in d["judges"]:
            n = j["n"]
            k = round(j["accuracy"] * n)
            pos_hit, pos_n = (int(x) for x in j["positives_hit"].split("/"))
            neg_hit, neg_n = (int(x) for x in j["negatives_hit"].split("/"))
            lo, hi = wilson(k, n)
            plo, phi = wilson(pos_hit, pos_n)
            nlo, nhi = wilson(neg_hit, neg_n)
            judges[j["model"]] = {
                "n": n, "hits": k, "accuracy": j["accuracy"],
                "ci95": [round(lo, 4), round(hi, 4)],
                "halfwidth_pp": round((hi - lo) / 2 * 100, 1),
                "balanced_accuracy": j["balanced_accuracy"],
                "sensitivity": {"hit": pos_hit, "n": pos_n, "ci95": [round(plo, 4), round(phi, 4)]},
                "specificity": {"hit": neg_hit, "n": neg_n, "ci95": [round(nlo, 4), round(nhi, 4)]},
                "n_infra_fail": j.get("n_infra_fail", 0),
                "n_boundary": j.get("n_boundary", 0),
                "unstable": j["unstable"],
                "errors": j["errors"],
            }
        out["rounds"][label] = {
            "file": str(p.name), "skill_version": d.get("skill_version"),
            "context_chars": d.get("description_context_chars"),
            "context_sha256": d.get("description_context_sha256", "")[:16],
            "prompt_sha256": d.get("judge_prompt_sha256", "")[:16],
            "judges": judges,
        }
    return out


def paired_gap(a: dict, b: dict, model: str) -> dict:
    """两轮同一批探针的配对差（这里只做近似：按 accuracy 之差 + 联合区间）。"""
    ja, jb = a["rounds"]["in_sample"]["judges"][model], b["rounds"]["holdout"]["judges"][model]
    na, nb = ja["n"], jb["n"]
    pa, pb = ja["accuracy"], jb["accuracy"]
    se = math.sqrt(pa * (1 - pa) / na + pb * (1 - pb) / nb)
    diff = pb - pa
    return {"model": model, "in_sample": pa, "holdout": pb, "gap": round(diff, 4),
            "gap_ci95": [round(diff - 1.96 * se, 4), round(diff + 1.96 * se, 4)],
            "significant": abs(diff) > 1.96 * se,
            "note": "两组独立样本（32 条 vs 64 条），用两比例差的近似区间，不是配对检验"}


def mcnemar(path_a: pathlib.Path, path_b: pathlib.Path, model: str) -> dict:
    """同一批探针、同一判官、只换描述：逐条配对，用 McNemar 精确检验。

    为什么不用两比例差：v1.14.0 改的是描述，探针一条没动，两个结果是配对的。
    忽略配对会把区间放大 ~1.4 倍，容易得出「不显著 = 没效果」的错误结论。
    这里 b/c 只有 3/1 这种量级，精确二项比卡方近似可靠。
    """
    a = json.loads(path_a.read_text(encoding="utf-8"))
    b = json.loads(path_b.read_text(encoding="utf-8"))
    ja = next(j for j in a["judges"] if j["model"] == model)
    jb = next((j for j in b["judges"] if j["model"] == model), None)
    if jb is None:
        return {"model": model, "missing": "该判官未在新描述下重跑"}
    ra = {r["query"]: r for r in ja["rows"]}
    rb = {r["query"]: r for r in jb["rows"]}
    both_ok = both_bad = a_ok_b_bad = a_bad_b_ok = 0
    flips = []
    for q in ra:
        if q not in rb or ra[q].get("boundary"):
            continue
        x, y = bool(ra[q].get("match")), bool(rb[q].get("match"))
        if x and y:
            both_ok += 1
        elif not x and not y:
            both_bad += 1
        elif x and not y:
            a_ok_b_bad += 1
            flips.append({"dir": "break", "query": q, "category": ra[q]["category"]})
        else:
            a_bad_b_ok += 1
            flips.append({"dir": "fix", "query": q, "category": ra[q]["category"]})
    n_disc = a_ok_b_bad + a_bad_b_ok
    if n_disc == 0:
        p = 1.0
    else:
        k = min(a_ok_b_bad, a_bad_b_ok)
        p = 2 * sum(math.comb(n_disc, i) for i in range(k + 1)) / (2 ** n_disc)
        p = min(1.0, p)
    return {
        "model": model, "n_paired": both_ok + both_bad + n_disc,
        "both_correct": both_ok, "both_wrong": both_bad,
        "fixed": a_bad_b_ok, "broken": a_ok_b_bad,
        "net": a_bad_b_ok - a_ok_b_bad,
        "mcnemar_exact_p": round(p, 4),
        "significant": p < 0.05,
        "flips": flips,
        "note": "同一批探针、同一判官、只换描述；精确二项 McNemar（双侧）",
    }


def main() -> int:
    here = _Here(pathlib.Path(__file__).resolve().parent)  # type: ignore[assignment]
    paths = {
        "in_sample": here / "insample_qwen.json",
        "holdout_r1": here / "holdout_qwen.json",
        "holdout_r2": here / "holdout70_qwen.json",
        "holdout_r2_v114": here / "holdout70_v114_qwen.json",
        "holdout_r2_v115": here / "holdout70_v115_qwen.json",
        "holdout_r3": here / "holdout_r3_qwen.json",
        "holdout_r3_v115": here / "holdout_r3_v115_qwen.json",
        # v1.16.1：描述从「出图 + 附带」重写成「四件事」结构
        "batch5_v115": here / "batch5_v115_qwen.json",
        "batch5_v1161": here / "batch5_v1161_qwen.json",
        "holdout_r2_v1161": here / "holdout70_v1161_qwen.json",
        "holdout_r3_v1161": here / "holdout_r3_v1161_qwen.json",
    }
    s = summarize(paths)
    if "holdout_r2" in s["rounds"] and "judges" in s["rounds"]["holdout_r2"]:
        s["gaps_vs_in_sample"] = [
            paired_gap(s, {"rounds": {"holdout": s["rounds"]["holdout_r2"]}}, m)
            for m in s["rounds"]["holdout_r2"]["judges"]
        ]
    # v1.13.0 → v1.14.0：探针与判官都不动，只换描述，可做真正的配对检验
    if (here / "holdout70_v114_qwen.json").exists():
        s["description_effect"] = {
            "design": "holdout70（预注册，v1.13.0 下冻结）在新描述 v1.14.0 下重跑，逐条配对",
            "mcnemar": [mcnemar(here / "holdout70_qwen.json", here / "holdout70_v114_qwen.json", m)
                        for m in ("qwen2.5:14b", "qwen2.5:3b")],
        }
    # v1.14.0 → v1.15.0：只换了描述（报价入口迁出），两批探针都逐条配对。
    # 注意这里的「broken」不等于退步：其中 8 条是报价折算探针，按新域本来就该判 route_no，
    # 所以本文件只给冻结口径；本域口径见 rescore_v115.py。
    if (here / "holdout70_v115_qwen.json").exists():
        s["description_effect_v1_15_0"] = {
            "design": "同一批判官、同一批探针，只换描述；两批探针分别配对",
            "note": "broken 里含 3 条（70 集）与 1 条（r3）是报价折算探针，按新域应当判 route_no，"
                    "属预期结果不是退步。本域口径见 rescore_v115.json。",
            "holdout70": mcnemar(here / "holdout70_v114_qwen.json", here / "holdout70_v115_qwen.json",
                                 "qwen2.5:14b"),
            "holdout_r3": mcnemar(here / "holdout_r3_qwen.json", here / "holdout_r3_v115_qwen.json",
                                  "qwen2.5:14b"),
        }
    # v1.15.0 → v1.16.1：描述重写（四件事结构）。
    # 这一轮的重点不是「涨了多少」，而是「只在它该改善的地方改善」：
    # batch5（专测新边界）应当显著上升，老题应当持平——如果老题掉了，说明重写伤到了本来对的东西。
    if (here / "batch5_v1161_qwen.json").exists():
        s["description_effect_v1_16_1"] = {
            "design": "同一批探针、同一判官（qwen2.5:14b）、只换描述；三批分别配对",
            "what_changed": "描述从「主体是出图，后面附带合规/分层/询价单」重写成「本技能管四件事：出图、人像精度、"
                            "工艺可行性、可投产与询价」；并补回「只出一张也行」与「诊断已有提示词哪句写坏了」。",
            "batch5": mcnemar(here / "batch5_v115_qwen.json", here / "batch5_v1161_qwen.json", "qwen2.5:14b"),
            "holdout70": mcnemar(here / "holdout70_v115_qwen.json", here / "holdout70_v1161_qwen.json",
                                 "qwen2.5:14b"),
            "holdout_r3": mcnemar(here / "holdout_r3_v115_qwen.json", here / "holdout_r3_v1161_qwen.json",
                                  "qwen2.5:14b"),
            "reading_rule": "batch5 是专门为新边界写的题，它的提升才说明「补上缺失的三件事」有效；"
                            "老两批净 0 说明没有伤到原有能力。若老题显著下降，这个改法就该被否掉。",
        }
    (here / "routing_ci.json").write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")

    for label, r in s["rounds"].items():
        if "missing" in r:
            continue
        print(f"\n[{label}] ctx {r['context_chars']} sha {r['context_sha256']} ver {r['skill_version']}")
        for m, j in r["judges"].items():
            lo, hi = j["ci95"]
            print(f"  {m:<14} {j['hits']}/{j['n']} = {j['accuracy']:.4f}  95%CI [{lo:.3f}, {hi:.3f}] "
                  f"±{j['halfwidth_pp']}pp  平衡 {j['balanced_accuracy']}")
    for g in s.get("gaps_vs_in_sample", []):
        print(f"  样本内→留出 {g['model']}: {g['gap']:+.4f}  区间 {g['gap_ci95']}  显著={g['significant']}")
    if "description_effect" in s:
        print("\n[描述改版效应 · 配对 McNemar]")
        for m in s["description_effect"]["mcnemar"]:
            if "missing" in m:
                print(f"  {m['model']:<14} {m['missing']}")
                continue
            print(f"  {m['model']:<14} {m['both_correct']}对/{m['both_wrong']}错  修 {m['fixed']} 破 {m['broken']} "
                  f"净 {m['net']:+d}  p={m['mcnemar_exact_p']:.4f} 显著={m['significant']}")
    if "description_effect_v1_15_0" in s:
        print("\n[描述改版效应 v1.14.0 → v1.15.0 · 冻结口径]")
        for k in ("holdout70", "holdout_r3"):
            m = s["description_effect_v1_15_0"][k]
            print(f"  {k:<11} {m['both_correct']}对/{m['both_wrong']}错  修 {m['fixed']} 破 {m['broken']} "
                  f"净 {m['net']:+d}  p={m['mcnemar_exact_p']:.4f}")
            for f in m["flips"]:
                print(f"      {f['dir']:<5} [{f['category']}] {f['query'][:44]}")
    if "description_effect_v1_16_1" in s:
        print("\n[描述重写 v1.15.0 → v1.16.1 · 三批分别配对]")
        for k in ("batch5", "holdout70", "holdout_r3"):
            m = s["description_effect_v1_16_1"][k]
            print(f"  {k:<11} {m['both_correct']}对/{m['both_wrong']}错  修 {m['fixed']} 破 {m['broken']} "
                  f"净 {m['net']:+d}  p={m['mcnemar_exact_p']:.4f} 显著={m['significant']}")
            for f in m["flips"]:
                print(f"      {f['dir']:<5} [{f['category']}] {f['query'][:44]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
