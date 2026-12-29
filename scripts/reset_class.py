import json
import statistics

R = [json.loads(l) for l in open(r"D:\github-music\bigym2-perception-audit\out\classified.jsonl", encoding="utf-8")]

FIXTURE = {"drawer_top_close", "drawer_top_open", "wall_cupboard_close", "wall_cupboard_open",
           "dishwasher_close"}
REACH = {"reach_target_single", "reach_target_dual", "reach_target_multi_modal"}


def cls(t):
    if t in FIXTURE:
        return "fixture(目标位姿确定)"
    if t in REACH:
        return "reach(目标位置随机)"
    return "freeobj(被抓物体位置随机)"


print("按【随机化的量是否落在动作目标上】重新分层——这才是决定要不要视觉的变量\n")
print("%-28s %6s %8s %10s %10s" % ("任务类", "程序", "无视觉", "无视觉≥90", "无视觉≥90率"))
tot = {}
for c in ("fixture(目标位姿确定)", "reach(目标位置随机)", "freeobj(被抓物体位置随机)"):
    g = [r for r in R if cls(r["task"]) == c]
    blind_all = [r for r in g if r["tier"] in ("proprio_only", "no_perception")]
    clean = [r for r in g if r["tier"] in ("proprio_only", "no_perception") and not r.get("suspect")]
    bh = [r for r in clean if r["success_rate"] >= 90]
    tot[c] = (len(g), len(blind_all), len(bh))
    rate = "%.1f%%" % (100 * len(bh) / len(clean)) if clean else "n/a"
    print("%-28s %6d %8d %10d %10s" % (c, len(g), len(blind_all), len(bh), rate))

print("\n每类里无视觉 SR≥90 的均值 SR 与视觉均值 SR：")
for c in tot:
    g = [r for r in R if cls(r["task"]) == c]
    b = [r["success_rate"] for r in g if r["tier"] in ("proprio_only", "no_perception") and not r.get("suspect")]
    v = [r["success_rate"] for r in g if r["tier"] == "vision"]
    print("  %-28s 无视觉均值 %5.1f (n=%d) | 视觉均值 %5.1f (n=%d)"
          % (c, statistics.mean(b) if b else -1, len(b), statistics.mean(v) if v else -1, len(v)))

print("\n关键判据：freeobj（被抓物体位置随机）类里，无视觉程序最好能做到多少？")
FO = "freeobj(被抓物体位置随机)"
FX = "fixture(目标位姿确定)"
fo = [r for r in R if cls(r["task"]) == FO and r["tier"] in ("proprio_only", "no_perception")]
print("  freeobj 无视觉程序 %d 份，SR≥50 的 %d 份，SR≥90 的 %d 份，最高 SR = %s"
      % (len(fo), sum(1 for r in fo if r["success_rate"] >= 50),
         sum(1 for r in fo if r["success_rate"] >= 90),
         max([r["success_rate"] for r in fo], default="n/a")))
print("\nfixture 类里视觉是否带来增益？")
fx = [r for r in R if cls(r["task"]) == FX]
fv = [r["success_rate"] for r in fx if r["tier"] == "vision"]
fb = [r["success_rate"] for r in fx if r["tier"] in ("proprio_only", "no_perception")]
print("  fixture: 视觉 n=%d 均值 %.1f | 无视觉 n=%d 均值 %.1f"
      % (len(fv), statistics.mean(fv) if fv else -1, len(fb), statistics.mean(fb) if fb else -1))
assert len(fo) > 0 and len(fx) > 0, "分层字符串不匹配，脚本失效"
print("\n判定：决定要不要视觉的变量不是论文的 fixed/randomised 标签，")
print("      而是【被随机化的量是否落在动作目标上】。")
