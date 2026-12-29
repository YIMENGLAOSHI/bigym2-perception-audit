#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""导出复核清单 CSV，并用 AST 重新校验『使用随机』那 4 份。

动机：fetch_classify 的 uses_random 是子串匹配（"random." in src），
会把注释/docstring 里的 "no randomness." 误判成使用随机。本脚本改用
真实 AST 调用点取 lineno，并报告是否播种（seeded）——只有未播种的随机
才破坏固定 seed 评测的可复现性。
"""
import ast
import csv
import hashlib
import io
import json
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(HERE, "raw")
OUT = os.path.join(HERE, "out")

R = [json.loads(l) for l in io.open(os.path.join(OUT, "classified.jsonl"), encoding="utf-8")]

CAM_KEYS = {"head", "left_wrist", "right_wrist"}
VISION_CALLS = {"image", "observe", "depth", "get_image", "render"}
PRO_KEYS = {"low_dim_obs", "proprio", "proprioception"}
RND_ATTRS = {"random", "randint", "choice", "choices", "shuffle", "sample",
             "uniform", "gauss", "normal", "rand", "randn", "random_integers",
             "permutation", "beta", "binomial", "poisson"}


def local(path):
    return os.path.join(RAW, path.replace("policies", os.path.join("policies"), 1)) if False else os.path.join(RAW, path)


def evidence(path):
    """返回 (随机调用行, 播种行, 观测读取行, 图像库行, 视觉键行)。"""
    fp = local(path)
    src = io.open(fp, encoding="utf-8", errors="replace").read()
    tree = ast.parse(src)
    rnd, seed, obs, img, cam = [], [], [], [], []
    for n in ast.walk(tree):
        if isinstance(n, (ast.Str, ast.Constant)) and isinstance(getattr(n, "value", None), str):
            if n.value in PRO_KEYS:
                obs.append(n.lineno)
            if n.value in CAM_KEYS:
                cam.append(n.lineno)
        elif isinstance(n, ast.Attribute):
            a = n.attr.lower()
            base = getattr(n.value, "id", "") or getattr(n.value, "attr", "")
            if a in RND_ATTRS and ("random" in base.lower() or base in ("np", "numpy", "random")):
                rnd.append(n.lineno)
            if a in ("seed", "default_rng", "RandomState") and ("random" in (base.lower() or "")):
                seed.append(n.lineno)
            if any(w in a for w in ("image", "rgb", "camera", "frame")):
                img.append(n.lineno)
        elif isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Attribute) and f.attr.lower() in RND_ATTRS:
                who = getattr(f.value, "id", "") or getattr(f.value, "attr", "")
                if "random" in who.lower() or who in ("np", "numpy"):
                    rnd.append(f.lineno)
            if isinstance(f, ast.Attribute) and f.attr in ("default_rng", "RandomState", "seed"):
                who = getattr(f.value, "id", "") or ""
                if who.lower() in ("np", "numpy", "random"):
                    rnd.append(f.lineno)
        elif isinstance(n, ast.ImportFrom) and n.module and n.module.split(".")[0] == "random":
            rnd.append(n.lineno)
    # imports of random / numpy.random 模块本身
    lines = src.split("\n")
    for i, l in enumerate(lines, 1):
        s = l.strip()
        if s.startswith("import random") or s.startswith("from random import"):
            rnd.append(i)
    uniq = lambda xs: sorted(set(xs))
    return uniq(rnd), uniq(seed), uniq(obs), uniq(img), uniq(cam), src


print("=== 一、复核已发布结论『4/389 使用随机』 ===")
flagged = [r for r in R if r.get("uses_random")]
rows = []
for r in flagged:
    rnd, seed, obs, img, cam, src = evidence(r["path"])
    # 真随机调用 vs 仅子串命中
    real = bool(rnd)
    print("\n  %s / %s / %s  SR=%s  tier=%s" % (r["task"], r["agent"], r["session"], r["success_rate"], r["tier"]))
    print("    AST 真随机调用行: %s" % (rnd or "无"))
    print("    播种行          : %s" % (seed or "无"))
    for ln in rnd[:4]:
        print("      L%-4d %s" % (ln, src.split("\n")[ln - 1].strip()[:88]))
    rows.append({"list": "random_usage", "task": r["task"], "agent": r["agent"], "session": r["session"],
                 "tier": r["tier"], "success_rate": r["success_rate"], "file": r["path"],
                 "evidence_lines": ";".join(map(str, rnd)) or "NONE",
                 "seeded_lines": ";".join(map(str, seed)) or "no",
                 "sha256_12": r["sha256"][:12],
                 "note": "AST 确认使用随机" if real else "子串假阳性：AST 未找到随机调用（原 uses_random 判据过宽）"})
    if not real:
        print("    >>> 假阳性：子串命中但无真实随机调用")

n_real = sum(1 for x in rows if x["note"].startswith("AST 确认"))
print("\n  小结：子串命中 %d 份，AST 确认真用随机 %d 份，假阳性 %d 份"
      % (len(rows), n_real, len(rows) - n_real))

print("\n=== 二、41 份无外部感知 SR≥90 ===")
blind = [r for r in R if r["tier"] in ("proprio_only", "no_perception")
         and not r.get("suspect") and r["success_rate"] >= 90]
assert len(blind) == 41, len(blind)
for r in blind:
    rnd, seed, obs, img, cam, src = evidence(r["path"])
    assert not cam and not img, "清洗后不应出现视觉证据：%s" % r["path"]
    rows.append({"list": "blind_sr90", "task": r["task"], "agent": r["agent"], "session": r["session"],
                 "tier": r["tier"], "success_rate": r["success_rate"], "file": r["path"],
                 "evidence_lines": ";".join(map(str, obs)) or "NONE(不读任何观测)",
                 "seeded_lines": "n/a", "sha256_12": r["sha256"][:12],
                 "note": "读本体感知的行号；无任何相机键/图像调用（已断言）"})

cols = ["list", "task", "agent", "session", "tier", "success_rate", "file",
        "evidence_lines", "seeded_lines", "sha256_12", "note"]
dst = os.path.join(OUT, "ablation_checklist.csv")
with io.open(dst, "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=cols)
    w.writeheader()
    for x in sorted(rows, key=lambda y: (y["list"], y["task"], y["session"])):
        w.writerow(x)
print("\n写出 %s：%d 行（blind_sr90 %d + random_usage %d）"
      % (dst, len(rows), sum(1 for x in rows if x["list"] == "blind_sr90"),
         sum(1 for x in rows if x["list"] == "random_usage")))
print("字节 =", os.path.getsize(dst))
