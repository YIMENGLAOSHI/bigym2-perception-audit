#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交叉表：任务复位类型 × 感知层级 × 成功率。

复位类型依据 BiGym 2.0 论文 Limitations 原文：
  "Dishwasher closing and wall-cupboard tasks reset to fixed initial states as
   deterministic execution checks, while other tasks randomise object placements per seed."
  —— 因此 dishwasher_close / wall_cupboard_open / wall_cupboard_close 记为 fixed，
     其余记为 randomised。该映射是对外部论文陈述的转录，不是本审计的实测。
"""
import json
import os
import statistics
from collections import defaultdict

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROWS = [json.loads(l) for l in open(os.path.join(HERE, "out", "classified.jsonl"), encoding="utf-8")]

FIXED = {"dishwasher_close", "wall_cupboard_open", "wall_cupboard_close"}
TIERS = ("vision", "proprio_only", "no_perception", "unparsable")


def reset_of(task):
    return "fixed" if task in FIXED else "randomised"


print("样本 = %d 份程序 | 任务 = %d 个 | agent = %d 个" % (
    len(ROWS), len({r["task"] for r in ROWS}), len({r["agent"] for r in ROWS})))
print("CSV 行 413 → 去重后唯一 policy.py = %d（差 %d 行共用同一文件）" % (len(ROWS), 413 - len(ROWS)))

print("\n=== 一、总体感知层级 ===")
agg = defaultdict(list)
for r in ROWS:
    agg[r["tier"]].append(r["success_rate"])
print("%-16s %6s %10s %10s %10s" % ("层级", "份数", "均值SR", "SR≥50%", "SR=0"))
for t in TIERS:
    v = agg.get(t)
    if not v:
        continue
    print("%-16s %6d %10.2f %9.1f%% %9.1f%%" % (
        t, len(v), statistics.mean(v), 100 * sum(1 for x in v if x >= 50) / len(v),
        100 * sum(1 for x in v if x == 0) / len(v)))

print("\n=== 二、关键交叉：复位类型 × 感知层级 × 成功率 ===")
cell = defaultdict(list)
for r in ROWS:
    cell[(reset_of(r["task"]), r["tier"])].append(r["success_rate"])
print("%-12s %-16s %6s %10s %12s %12s" % ("复位", "层级", "份数", "均值SR", "SR≥50 占比", "SR≥90 占比"))
for (rs, t) in sorted(cell):
    v = cell[(rs, t)]
    print("%-12s %-16s %6d %10.2f %11.1f%% %11.1f%%" % (
        rs, t, len(v), statistics.mean(v),
        100 * sum(1 for x in v if x >= 50) / len(v), 100 * sum(1 for x in v if x >= 90) / len(v)))

print("\n=== 三、核心问题：无外部感知的满分策略有多少？ ===")
blind_high = [r for r in ROWS if r["tier"] in ("proprio_only", "no_perception") and r["success_rate"] >= 90]
blind_high_fixed = [r for r in blind_high if reset_of(r["task"]) == "fixed"]
blind_high_rand = [r for r in blind_high if reset_of(r["task"]) == "randomised"]
print("  SR≥90 且不使用任何外部感知：共 %d 份" % len(blind_high))
print("    其中在【固定初值】任务上：%d 份" % len(blind_high_fixed))
print("    其中在【随机化初值】任务上：%d 份  ← 若为 0，说明无感知策略只在确定性任务上有效" % len(blind_high_rand))
for r in blind_high_rand[:8]:
    print("      ! %s / %s / %s SR=%.1f tier=%s" % (r["task"], r["agent"], r["session"], r["success_rate"], r["tier"]))

print("\n  固定初值任务中，各层级的 SR≥90 比例：")
for t in TIERS:
    v = [r["success_rate"] for r in ROWS if reset_of(r["task"]) == "fixed" and r["tier"] == t]
    if v:
        print("    %-16s %3d 份，SR≥90 占 %.1f%%" % (t, len(v), 100 * sum(1 for x in v if x >= 90) / len(v)))
print("  随机化初值任务中，各层级的 SR≥90 比例：")
for t in TIERS:
    v = [r["success_rate"] for r in ROWS if reset_of(r["task"]) == "randomised" and r["tier"] == t]
    if v:
        print("    %-16s %3d 份，SR≥90 占 %.1f%%" % (t, len(v), 100 * sum(1 for x in v if x >= 90) / len(v)))

print("\n=== 四、自我声明核验（AST 判定；旧子串判据一并列出以暴露差异） ===")
nt = sum(1 for r in ROWS if r.get("uses_time"))
nr = sum(1 for r in ROWS if r.get("uses_random"))
ns = sum(1 for r in ROWS if r.get("uses_random_substr"))
seeded = sum(1 for r in ROWS if r.get("uses_random") and r.get("random_seeded"))
print("  使用 time/datetime/perf_counter 的程序：%d / %d" % (nt, len(ROWS)))
print("  使用随机（AST 确认）的程序            ：%d / %d" % (nr, len(ROWS)))
print("    其中已显式播种                      ：%d / %d" % (seeded, nr))
print("    未播种（真正破坏可复现性）          ：%d / %d" % (nr - seeded, len(ROWS)))
print("  旧子串判据命中（含假阳性）            ：%d / %d  → 假阳性 %d 份"
      % (ns, len(ROWS), ns - nr))
for r in ROWS:
    if r.get("uses_random"):
        print("      %s / %s / %s  SR=%.1f  随机行=%s  播种行=%s"
              % (r["task"], r["agent"], r["session"], r["success_rate"],
                 r.get("random_lines"), r.get("seed_lines")))

print("\n=== 五、分类可靠性（suspect 标记）===")
sus = [r for r in ROWS if r.get("suspect")]
print("  被标 suspect 的程序：%d / %d (%.1f%%)" % (len(sus), len(ROWS), 100 * len(sus) / len(ROWS)))
why = defaultdict(int)
for r in sus:
    for w in r["suspect"]:
        why[w.split(" —")[0]] += 1
for k, v in sorted(why.items(), key=lambda x: -x[1]):
    print("     %-46s %d" % (k, v))
blind_sus = [r for r in sus if r["tier"] != "vision"]
print("  其中被判为非视觉却带 suspect：%d 份 → 这些不应计入『无视觉』结论" % len(blind_sus))
clean_blind = [r for r in ROWS if r["tier"] in ("proprio_only", "no_perception") and not r.get("suspect")]
print("  清洗后『确无外部感知』的程序：%d 份（占 %.1f%%）" % (len(clean_blind), 100 * len(clean_blind) / len(ROWS)))
cb_fixed = [r for r in clean_blind if reset_of(r["task"]) == "fixed" and r["success_rate"] >= 90]
cb_rand = [r for r in clean_blind if reset_of(r["task"]) == "randomised" and r["success_rate"] >= 90]
print("  其中 SR≥90：固定初值任务 %d 份 | 随机化初值任务 %d 份" % (len(cb_fixed), len(cb_rand)))

print("\n=== 六、单位成功成本（CSV 自带 cost_usd）===")
paid = [r for r in ROWS if r.get("cost_usd")]
if paid:
    print("  有成本记录的程序：%d 份，均值 $%.2f" % (len(paid), statistics.mean(r["cost_usd"] for r in paid)))
    for t in TIERS:
        v = [r for r in paid if r["tier"] == t]
        if v:
            sr = statistics.mean(r["success_rate"] for r in v)
            c = statistics.mean(r["cost_usd"] for r in v)
            print("    %-16s 均值成本 $%6.2f | 均值SR %5.1f | 每 100%% 成功率的成本 ≈ $%.1f"
                  % (t, c, sr, c / max(sr, 1) * 100))

json.dump({"n": len(ROWS), "tiers": {t: len(agg.get(t, [])) for t in TIERS}},
          open(os.path.join(HERE, "out", "summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
