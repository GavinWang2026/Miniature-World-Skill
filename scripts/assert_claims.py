#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Gavin；HYHT-Team
"""把「文档里写的数字」与「证据文件里的数字」对撞。

为什么要有这个文件：上一轮评估的原话是「29 案的 actual 全是自述，没有一条能自动复跑」。
只给 evidence 指针不够——指针指得到，但没人会去核。这里把最容易漂的 10 个数字写成断言，
读 JSON → 比对 → 非零退出，verify.sh 第 11 项调用它。

选数字的标准：出现在 SKILL.md 正文或 manifest 里、且有人会拿去做决策的那些。
不选「一次性的实验流水账」。

用法：python3 scripts/assert_claims.py
"""
from __future__ import annotations

import json
import pathlib
import shlex
import sys

try:
    import yaml
except ImportError:  # 1.16.6：缺 PyYAML 时说清缺什么，别让 UnboundLocalError 顶锅
    sys.exit("[缺依赖] assert_claims 需要 PyYAML：pip install 'PyYAML>=6'\n"
             "         或 bash scripts/install_deps.sh（会自动装齐 reportlab/numpy/Pillow/PyYAML）")

ROOT = pathlib.Path(__file__).resolve().parent.parent
HERE = ROOT / "evals"

fails: list[str] = []
n_ok = 0


def load(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def claim(cond: bool, msg: str) -> None:
    global n_ok
    if cond:
        n_ok += 1
        print(f"  [ok] {msg}")
    else:
        fails.append(msg)
        print(f"  [FAIL] {msg}")


def main() -> int:
    print("文档数字 ↔ 证据文件")

    # 1. 路由：冻结口径的本版数字与区间
    ci = load("evals/holdout/routing_ci.json")
    r = ci["rounds"]["holdout_r2_v115"]["judges"]["qwen2.5:14b"]
    claim(r["n"] == 64 and r["accuracy"] == 0.7656,
          f"70 条集冻结口径 = 0.7656 / n=64（实测 {r['accuracy']} / n={r['n']}）")
    claim([round(x, 3) for x in r["ci95"]] == [0.649, 0.853],
          f"Wilson 区间 [0.649, 0.853]（实测 {r['ci95']}）")

    # 1b. 第二判官（qwen3 14b）复核：不是平台判官，但至少不是单判官
    cj = load("evals/holdout/cross_qwen3_summary.json")
    claim(cj["probes_70"]["accuracy"] == 0.8438 and cj["batch5"]["accuracy"] == 0.9615,
          f"qwen3 14b 第二判官：70 条 0.8438 / batch5 0.9615（实测 {cj['probes_70']['accuracy']} / {cj['batch5']['accuracy']}）")
    claim(cj["probes_70"]["n"] == 64 and cj["batch5"]["n"] == 26,
          f"qwen3 判官样本数 70/26（实测 {cj['probes_70']['n']} / {cj['batch5']['n']}）")

    # 2. 路由：本域口径（剔除 8 条已迁出探针）
    rs = load("evals/holdout/rescore_v115.json")
    b70 = rs["batches"]["70 条 · 预注册留出集"]["B_in_domain"]["v1_15_0"]
    b30 = rs["batches"]["30 条 · 描述定稿后新写"]["B_in_domain"]["v1_15_0"]
    claim(b70["accuracy"] == 0.8033 and b70["n"] == 61,
          f"70 条集本域口径 = 0.8033 / n=61（实测 {b70['accuracy']} / n={b70['n']}）")
    claim(b30["accuracy"] == 0.8182 and b30["n"] == 22,
          f"30 条集本域口径 = 0.8182 / n=22（实测 {b30['accuracy']} / n={b30['n']}）")

    # 3. 拆域验收：8 条迁出探针必须全部判 route_no
    mv = rs["moved_out_count"]
    hits = (rs["batches"]["70 条 · 预注册留出集"]["moved_out_behavior_v1_15"]["answered_route_no"]
            + rs["batches"]["30 条 · 描述定稿后新写"]["moved_out_behavior_v1_15"]["answered_route_no"])
    claim(mv == 8 and hits == 8, f"迁出探针 {mv} 条，判 route_no {hits} 条（应 8/8）")

    # 4. 交叉校验：summary.json 不许和 rescore 各写一份
    s = load("evals/holdout/summary.json")
    sb = s["batch_4_v1_15_0"]["B_in_domain"]["holdout70"]
    claim(sb["accuracy"] == b70["accuracy"] and sb["n"] == b70["n"],
          "summary.json 的 batch_4 与本域口径同源（不能两处各写一个数）")

    # 5. 投放：375→750 是唯一单向配对
    d = load("evals/delivery/result.json")
    p375 = d["paired"]["M375→D750"]
    claim(p375["up"] == 6 and p375["down"] == 0 and p375["same"] == 4,
          f"375→750 配对 6 升 4 同 0 降（实测 {p375['up']}/{p375['same']}/{p375['down']}）")
    claim(abs(p375["mean_delta"] - 0.7) < 1e-9, f"375→750 均升 0.70 档（实测 {p375['mean_delta']}）")

    # 6. 投放：三档均分（文档写 3.10 / 3.00 / 3.10）
    means = [d["by_spec"][k]["mean_score"] for k in ("D750", "W1200", "R1500")]
    claim(means == [3.1, 3.0, 3.1], f"750/1200/1500 均分 3.10/3.00/3.10（实测 {means}）")

    # 7. 判读线 47–93px 是 B/C 混区，不是「五官可辨」单一档
    band = next(b for b in d["px_to_level_uncapped"] if b["band"].startswith("47–93"))
    claim(band["levels"] == {"C": 5, "B": 5, "D": 1},
          f"47–93px 为 B/C 混区 C5/B5/D1（实测 {band['levels']}）")

    # 8. 画布上限实测区间（v1.14.0 的 768 已被否）
    lad = load("evals/delivery/channel_ladder.json")
    claim("1024–1280" in json.dumps(lad, ensure_ascii=False),
          "channel_ladder.json 给出的上限区间含 1024–1280")

    # 9. 文档与证据不许互相打脸：768 只许以「已被否」的形态出现
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    bad = [ln for ln in skill.splitlines()
           if "768" in ln and not any(w in ln for w in ("不是 768", "反推", "对不上", "已否"))]
    claim(not bad, f"SKILL.md 里的 768 只出现在「已否」语境（违规行 {len(bad)}）")
    claim("1024–1280" in skill, "SKILL.md 写了实测上限 1024–1280")

    # 10. 体积构成：图片占比回到 20% 以内（1.14.0 是 41%）
    # 只统计 manifest 里列的文件 —— 第一版按 rglob 扫目录，把跑脚本留下的 __pycache__
    # 也算进分母，占比被稀释成 16.4%（真实 19.3%）。偏差方向对自己有利，所以必须改。
    files = [f for f in load("manifest.json")["files"] if (ROOT / f).is_file()]
    imgs = sum((ROOT / f).stat().st_size for f in files if f.endswith(".png"))
    total = sum((ROOT / f).stat().st_size for f in files)
    share = imgs / total * 100
    # 1.16.11 起 examples/ 的产物图也计入分母，占比线由 20% 调到 25%，同时把
    # 「装饰资产」的硬上限（第 16 项 250KB）单独保留 —— 只放宽比例、不放宽资产。
    claim(share < 25, f"图片占包体 {share:.1f}% < 25%（总 {total / 1024:.0f} KB，按 manifest 计；1.16.11 起含 examples/）")

    # 11. 评估案的 evidence 覆盖率（挡「只有自述没有指针」回潮）
    ev = load("evals/evals.json")["cases"]
    covered = sum(1 for c in ev if c.get("evidence"))
    claim(covered == len(ev), f"评估案 {covered}/{len(ev)} 条带 evidence 指针")

    # 12. v1.16.1 描述重写：新边界显著改善，老题零回归
    ci16 = load("evals/holdout/routing_ci.json")
    b5o = ci16["rounds"]["batch5_v115"]["judges"]["qwen2.5:14b"]
    b5n = ci16["rounds"]["batch5_v1161"]["judges"]["qwen2.5:14b"]
    claim(b5o["accuracy"] == 0.6154 and b5n["accuracy"] == 0.8846,
          f"batch5 新边界 0.6154 → 0.8846（实测 {b5o['accuracy']} → {b5n['accuracy']}）")
    eff = ci16["description_effect_v1_16_1"]
    claim(eff["batch5"]["fixed"] == 7 and eff["batch5"]["broken"] == 0
          and eff["batch5"]["mcnemar_exact_p"] == 0.0156,
          f"batch5 配对 修 {eff['batch5']['fixed']} 破 {eff['batch5']['broken']} "
          f"p={eff['batch5']['mcnemar_exact_p']}")
    net_old = eff["holdout70"]["net"] + eff["holdout_r3"]["net"]
    claim(net_old == 0, f"老题净变化 {net_old:+d}（应为 0：重写只在它该改的地方改，没伤原有能力）")

    # 13. 拆域在描述重写后仍然干净 —— 这是这一轮最担心被破坏的东西
    mvset = set(load("evals/holdout/rescore_v115.json")["moved_out_probes"])
    mv16 = 0
    for f in ("holdout70_v1161_qwen.json", "holdout_r3_v1161_qwen.json"):
        rows16 = load(f"evals/holdout/{f}")["judges"][0]["rows"]
        mv16 += sum(1 for r in rows16 if r["query"] in mvset and r["decision"] == "route_no")
    claim(mv16 == 8, f"重写后迁出探针仍判 route_no {mv16}/8（询价单写重了，但报价折算没被吸回来）")

    # 14. 新包第一次有路由实测：数字必须与对方结果文件一致，不能只信 summary 里抄的一份
    qc20 = s["batch_5_v1_16_1"]["results"]["quote_compare_20"]
    other = ROOT.parent / "quote-compare"
    qc_file = other / "evals/holdout" / "holdout20_qc_v101_qwen.json"
    if qc_file.is_file():
        qj = json.loads(qc_file.read_text(encoding="utf-8"))["judges"][0]
        claim(qc20["accuracy"] == qj["accuracy"] and qc20["n"] == qj["n"],
              f"跨包核对：quote-compare 20 条 {qj['positives_hit']} 正 / {qj['negatives_hit']} 负 = {qj['accuracy']}")
    else:
        print("  [skip] 未找到并排的 quote-compare，跳过跨包核对（单包分发时属正常）")

    # 15. 跨包对抗：互抢与都不接各剩几条，不许悄悄变好
    adv = load("evals/holdout/adversarial_result_v1161.json")
    claim(adv["tally"]["both_yes"] == 1 and adv["tally"]["both_no"] == 2 and adv["tally"]["ok"] == 5,
          f"对抗 8 条：互抢 {adv['tally']['both_yes']} / 都不接 {adv['tally']['both_no']} / 干净 {adv['tally']['ok']}")

    # 16. 图片绝对体积 —— 上面第 10 项用的是「占包体比例」，加证据文件会让分母变大、
    # 占比自动变小，是个会自己变宽松的断言。补一条绝对值，堵掉这个后门。
    # 阈值 250KB 来自实测：icon 57KB + 口径示意框 183KB = 235KB，而后者是写实人像，
    # 减色到 16 色只降到 100KB 但文字糊、JPEG 反而更大（见 CHANGELOG 1.16.1 第七节）。
    # 所以阈值贴着实测天花板设，语义是「不许再加新图」，不是「这张图还有优化空间」。
    # 1.16.11 拆成两类：assets/ 是装饰性资产（天花板一分不让），examples/ 是可复现产物图
    # （独立上限 200KB，且必须能由 examples/reproduce.sh 重新生成）。
    # 为什么拆：合并算会逼两种不同性质的东西互相挤额度 —— 要么删掉产物图让交付变差，
    # 要么抬总阈值连装饰图一起放松。拆开是更严，不是更松。
    def _kb(prefix: str) -> int:
        return sum((ROOT / f).stat().st_size for f in files
                   if f.startswith(prefix) and f.endswith(".png"))

    assets_bytes, examples_bytes = _kb("assets/"), _kb("examples/")
    claim(assets_bytes < 250_000,
          f"assets/ 装饰图 {assets_bytes / 1024:.0f} KB < 250 KB（实测天花板，语义仍是不许新增装饰图）")
    claim(examples_bytes < 200_000,
          f"examples/ 产物图 {examples_bytes / 1024:.0f} KB < 200 KB（且须能由 reproduce.sh 重新生成）")

    # 17. 可机判的案子逐条执行

    # 上一版被批评的是「31 案的 actual 全是散文，只有 15 个数字被断言化」。
    # 指针只是让人能找到证据，断言才逼人维护证据。这一项把 evals.json 里带 check 的案子
    # 真的跑一遍：退出码不符就红。故意不覆盖路由类与判断类 —— 那些只能人读，
    # 给它们硬编断言比没有断言更坏（会变成「假绿」）。
    # 注意：这里绝不执行 verify.sh —— 它是本脚本的调用方，会无限递归。
    import subprocess

    try:
        import reportlab  # noqa: F401
        has_reportlab = True
    except ImportError:
        has_reportlab = False
    checked = [(c["id"], c["check"]) for c in ev if c.get("check")]
    for cid, chk in checked:
        if cid == "happy-04" and not has_reportlab:
            print("  [skip] 案 happy-04 的 check：缺 reportlab（install_deps.sh 后重跑）")
            continue
        try:
            cmd = chk["run"]
            if cmd.startswith("python3 "):
                cmd = shlex.quote(sys.executable) + " " + cmd[len("python3 "):]
            r = subprocess.run(cmd, shell=True, cwd=str(ROOT),
                               capture_output=True, text=True, timeout=300)
            code = r.returncode
            tail = (r.stderr or r.stdout).strip().splitlines()[-1:] or [""]
        except subprocess.TimeoutExpired:
            code, tail = "timeout", ["超时"]
        claim(code == chk["expect_exit"],
              f"案 {cid} 的 check 退出码 {code}（应 {chk['expect_exit']}）"
              + ("" if code == chk["expect_exit"] else f" :: {tail[0][:100]}"))
    claim(len(checked) >= 9, f"可机判评估案 {len(checked)} 条（≥9，其余只能人读）")

    # 18. 引用路由数字的「前提」必须成立：描述上下文指纹必须在台账里对得上，
    #     且旧指纹必须明确标 stale、旧存档逐字节保留。
    #
    # 1.16.x 时这里要求「当前 sha == 跑批 sha」，那是因为描述没变。2.0.0 加了地标域，
    # 描述必须变——正确处置不是改断言放水，而是把换代写进台账：
    # ① current.sha256 = 当前实算；② historical 里旧 sha 标 stale；③ 旧存档不改数字；
    # ④ 新路由记录带着新 sha 且注明判官口径。谁下次改描述不重跑，这里就红。
    import hashlib

    try:
        skill_text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        meta = yaml.safe_load(skill_text.split("---")[1])
        ctx = "\n\n".join(str(meta.get(k, "")) for k in
                          ("description", "description_zh", "description_en")).strip()
        ctx_sha = hashlib.sha256(ctx.encode("utf-8")).hexdigest()
        reg = load("evals/holdout/description_context_registry.json")
        claim(reg["current"]["sha256"] == ctx_sha
              and reg["current"]["version"] == load("manifest.json")["version"],
              f"当前描述指纹已在台账登记（{ctx_sha[:16]}…，{len(ctx)} 字符）"
              "——改描述不更新台账就会红")
        old = load("evals/holdout/batch5_v118_qwen.json")["description_context_sha256"]
        claim(any(h["sha256"] == old and h.get("status") == "stale"
                  for h in reg["historical"]),
              f"旧指纹 {old[:16]}… 已标 stale（1.16.x 数字不再作为本版结论）")
        v2 = load("evals/holdout/v2_landmark_route.json")
        claim(v2["description_context_sha256"] == ctx_sha
              and v2.get("judge_kind") == "custom_prompt_for_this_skill"
              and v2["summary"]["scored"] == 18,
              "新路由记录与当前描述同指纹、判官口径写明、18 条探针全在")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"描述上下文 sha 校验无法执行：{type(exc).__name__}: {exc}")

    # 19. 询价单回填区的结构（1.16.2）
    # 这条盯的不是「有没有 8 栏」，而是计价口径有没有混。旧版把刀模与打样写在
    # 同一格，两种口径（按版一次性 / 按件）合在一起，报价回来必然摊错单价。
    if not has_reportlab:
        print("  [skip] 回填区 8 栏 / quote_pack selftest：缺 reportlab（install_deps.sh 后重跑）")
    else:
        try:
            sys.path.insert(0, str(ROOT / "scripts"))
            import quote_pack as qp

            labels = [k for k, _ in qp.quote_rows(50)]
            joined = "".join(labels)
            three = all(w in joined for w in ("一次性", "按件", "按单"))
            sep = (any("刀模" in k and "打样" not in k for k in labels)
                   and any("打样" in k and "刀模" not in k for k in labels))
            claim(len(labels) == 8 and three and sep,
                  f"回填区 {len(labels)} 栏、口径三分={three}、刀模与打样分栏={sep}"
                  "（8 栏是 A4 横向右半栏的实测上限）")
        except Exception as exc:  # noqa: BLE001
            claim(False, f"quote_rows 读取失败：{type(exc).__name__}: {exc}")

    # 20. 文档里的 selftest 项数必须等于实际项数（防「文档写 17、实际 15」）
    if not has_reportlab:
        print("  [skip] quote_pack selftest 项数：缺 reportlab")
    else:
        try:
            r = subprocess.run([sys.executable, "scripts/quote_pack.py", "selftest", "--json"],
                               cwd=str(ROOT), capture_output=True, text=True, timeout=300)
            payload = json.loads(r.stdout[r.stdout.index("{"):])
            actual = payload["total"]
            passed = payload["passed"]
            import re

            m = re.search(r"quote_pack (\d+)", (ROOT / "SKILL.md").read_text(encoding="utf-8"))
            doc_n = int(m.group(1)) if m else -1
            claim(actual == passed and doc_n == actual,
                  f"quote_pack selftest {passed}/{actual} 全过，且 SKILL.md 写的项数 {doc_n} 与实际一致")
        except Exception as exc:  # noqa: BLE001
            claim(False, f"selftest 复核失败：{type(exc).__name__}: {exc}")

    # 21. 判据句必须还在：表格可以被重排，但那条「能填一个数的进回填栏」的判据
    #     是这张表的全部意义，删了表就退化成装饰。
    try:
        pb = (ROOT / "references/delivery-playbook.md").read_text(encoding="utf-8")
        claim("能填一个数" in pb and "进回填栏" in pb,
              "playbook 第六节仍保留「能填一个数的进回填栏 / 只能填含不含的进文字要求」判据")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"判据句校验失败：{type(exc).__name__}: {exc}")

    # 22b. 当前判读线三处一致：SKILL / recipe-library.current_thresholds / forge list
    try:
        sk = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        cur = load("references/recipe-library.json")["unified_caliber"]["current_thresholds"]["face_box_px"]
        cli = subprocess.run([sys.executable, "scripts/forge.py", "list"],
                             cwd=str(ROOT), capture_output=True, text=True, timeout=120).stdout
        want = {"readable": "42–80", "split": "80–124", "main": "124–216"}
        claim(all(cur[k] == v for k, v in want.items()),
              f"current_thresholds 为 42–80 / 80–124 / 124–216（实测 {cur}）")
        claim(all(v in sk for v in want.values()), "SKILL.md 含 42–80 / 80–124 / 124–216")
        claim(all(v in cli for v in ("42–80", "80–124", "124–216")),
              "forge.py list 输出与 SKILL/current_thresholds 同一套阈值")
        claim("85–216" not in cli, "forge.py list 不再输出历史 85–216 当当前阈值")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"判读线一致性校验失败：{type(exc).__name__}: {exc}")

    # 22c. 描述预算：英文 ≤1024，且贴顶时明确提示
    try:
        meta = yaml.safe_load((ROOT / "SKILL.md").read_text(encoding="utf-8").split("---")[1])
        lens = {k: len(str(meta.get(k, ""))) for k in ("description", "description_zh", "description_en")}
        claim(lens["description"] <= 1024 and lens["description_en"] <= 1024,
              f"描述长度 ≤1024（{lens}）")
        # 1.16.8：改为「必须留余量」。原断言要求 description_en >= 1000（贴顶才合格），
        # 等于把这个隐患写成了标准——一旦贴到 1016，下次想改一个字就必然超限，
        # 而改描述又要作废三批数字。方向反了：留白才是对的。
        claim(lens["description_en"] <= 1000,
              f"英文描述留余量 ≥24 字符（{lens['description_en']}，预算 1024）"
              "——贴顶会让下次改动被迫连带重跑三批探针")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"描述预算校验失败：{type(exc).__name__}: {exc}")

    # 22d. 入口描述不许把比价请求吸进来（1.16.12 修：agents/openai.yaml 写「并比价」）
    try:
        agent = (ROOT / "agents/openai.yaml").read_text(encoding="utf-8")
        claim("并比价" not in agent and "让报价对得上款" in agent,
              "入口描述不含「并比价」，与 verify 第 10 项和 1.15.0 拆域决定同口径")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"入口描述校验失败：{type(exc).__name__}: {exc}")

    # 22e. 门禁项数：SKILL.md 曾写 11、README 写 13，verify.sh 实际 13（1.16.12 修）
    try:
        import re as _re

        vsh = (ROOT / "scripts/verify.sh").read_text(encoding="utf-8")
        totals = {b for _, b in _re.findall(r'ok "(\d+)/(\d+)', vsh)}
        sk = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        rd = (ROOT / "README.md").read_text(encoding="utf-8")
        claim(totals == {"13"} and "跑完全部 13 项" in sk and "十三道门" in rd,
              f"门禁 13 项：verify.sh 报 {sorted(totals)}，SKILL.md 与 README 同口径")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"门禁项数校验失败：{type(exc).__name__}: {exc}")

    # 22f. 评测存档数：README 曾写「33 个批次存档」，实测 20 份 / 22 条 judge（1.16.12 修）
    try:
        hd = ROOT / "evals/holdout"
        qwen_archives = set(hd.glob("*_qwen.json")) | set((hd / "archive").glob("*_qwen.json"))
        archives = qwen_archives | set(hd.glob("cross_qwen3_*.json"))
        # judge 记录数按 recount.py --check 的口径：只数 qwen 存档里的 judges，
        # cross_qwen3_* 是跨后端汇总（另 2 条），不进 recount，也不进 README 的 22。
        n_judge = 0
        for p in qwen_archives:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict) and "judges" in d:
                n_judge += len(d["judges"])
        rd = (ROOT / "README.md").read_text(encoding="utf-8")
        claim(len(archives) == 20 and n_judge == 22
              and "22 条 judge 记录 / 20 份存档" in rd,
              f"评测存档 {len(archives)} 份 / judge 记录 {n_judge} 条，README 同口径")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"评测存档数校验失败：{type(exc).__name__}: {exc}")

    # 22g. 描述字数三处一致：SKILL.md 实算 / manifest.description_budget / known_limits 文案。
    #      2.0.0 去掉了写死的 984——台账数字必须从源文件推出来，不然下次换代又会漂。
    try:
        mf = load("manifest.json")
        mlim = mf["known_limits"][9]
        budget = mf["description_budget"]
        meta = yaml.safe_load((ROOT / "SKILL.md").read_text(encoding="utf-8").split("---")[1])
        lens = {k: len(str(meta.get(k, ""))) for k in ("description", "description_zh", "description_en")}
        want = f"{lens['description']} / {lens['description_zh']} / {lens['description_en']}"
        claim(all(budget[k] == lens[k] for k in lens)
              and budget["headroom_en"] == budget["budget"] - lens["description_en"]
              and want in mlim and "1016" not in mlim,
              f"描述字数三处一致（{want}，英文余 {budget['headroom_en']}）")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"known_limits 数字校验失败：{type(exc).__name__}: {exc}")

    # 22h. SPDX 脚本数用自动计数，不许台账自己写（1.16.12 修：17→18）
    try:
        scripts = [q for base in ("scripts", "evals") for q in (ROOT / base).rglob("*")
                   if q.suffix in (".py", ".sh")]
        with_spdx = [q for q in scripts
                     if "SPDX-License-Identifier: MIT" in q.read_text(encoding="utf-8", errors="ignore")]
        ledger = load("manifest.json")["licensing"]["spdx_headers"]
        claim(len(scripts) == len(with_spdx) == 20 and "20 个脚本" in ledger,
              f"SPDX 头 {len(with_spdx)}/{len(scripts)} 个脚本，manifest 台账写 20")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"SPDX 计数校验失败：{type(exc).__name__}: {exc}")

    # 22i. 复现前置：reproduce 必须强制锁定环境，README 必须写明 PDF 元数据例外
    try:
        rp = (ROOT / "examples/reproduce.sh").read_text(encoding="utf-8")
        er = (ROOT / "examples/README.md").read_text(encoding="utf-8")
        dd = (ROOT / "scripts/doctor.py").read_text(encoding="utf-8")
        claim("--require-lock" in rp and "--require-lock" in dd
              and "requirements.lock.txt" in er and "元数据时间戳" in er,
              "复现前置：reproduce.sh 调 doctor --require-lock，README 写明锁定环境与 PDF 例外")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"复现前置校验失败：{type(exc).__name__}: {exc}")

    # 22j. 文件数口径：哈希数 / 包内数差额只许是根 manifest（2.0.0 起 112 / 113）
    try:
        c = load("manifest.json")["counts"]
        dist = (ROOT / "DISTRIBUTION.md").read_text(encoding="utf-8")
        claim(c["files_hashed"] == len(load("manifest.json")["files"]) == 112
              and c["files_total"] == 113 and "113 个文件" in dist and "112" in dist,
              f"文件数口径：哈希 {c['files_hashed']} / 包内 {c['files_total']}，DISTRIBUTION 写清差额")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"文件数口径校验失败：{type(exc).__name__}: {exc}")

    # 22k. 2.0.0 地标域文件必须都在，且属于“加能力不改老判据”
    try:
        mf = load("manifest.json")
        files = set(mf["files"])
        need = {"scripts/landmark.py", "scripts/verify_landmark.sh",
                "references/landmark-library.json", "references/landmark-playbook.md",
                "templates/landmark-series.template.md", "evals/landmark_cases.json",
                "evals/holdout/v2_landmark_route.json"}
        claim(need <= files, f"地标域 {len(need)} 个文件全部入清单（缺 {sorted(need - files)}）")
        lib = load("references/landmark-library.json")
        claim(len(lib["landmarks"]) >= 12 and len(lib["layouts"]) >= 9
              and len(lib["palettes"]) >= 8,
              f"地标库规模：{len(lib['landmarks'])} 地标 / {len(lib['layouts'])} 骨架 / {len(lib['palettes'])} 配色")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"地标域文件校验失败：{type(exc).__name__}: {exc}")

    # 22. 版本三处一致：manifest / SKILL.md / CHANGELOG 都有同一个版本号
    try:
        ver = load("manifest.json")["version"]
        chl = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        skill_v = yaml.safe_load(
            (ROOT / "SKILL.md").read_text(encoding="utf-8").split("---")[1]).get("version")
        claim(str(skill_v) == ver and f"## {ver}" in chl
              and load("manifest.json")["changelog_meta"]["latest"] == ver,
              f"版本四处一致：manifest={ver} / SKILL.md={skill_v} / CHANGELOG / changelog_meta.latest")
    except Exception as exc:  # noqa: BLE001
        claim(False, f"版本一致性校验失败：{type(exc).__name__}: {exc}")

    print()
    if fails:
        print(f"失败 {len(fails)} 项：")
        for f in fails:
            print("  -", f)
        return 1
    print(f"全部对上（{n_ok} 项）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
