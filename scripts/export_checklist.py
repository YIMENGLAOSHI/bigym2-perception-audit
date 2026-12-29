#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""导出复核清单 CSV：41 份无外部感知 SR≥90 + 4 份子串命中随机的程序（含 1 例假阳性）。

每行带任务名、agent、session、SR、文件路径、sha256 前 12 位与**源码证据行号**，
供他人逐行复核，不必重跑仿真。

动机：fetch_classify 旧版 uses_random 是子串匹配（"random." in src），
会把文里出现 "random." 却无任何随机调用的程序误判成使用随机。
现 classify() 已改 AST 判定，本脚本再独立复扫一次并断言两者一致——
**不用同一份代码自证自己**。本脚本同时报告是否播种：只有未播种随机
才破坏固定 seed 评测的可复现性，实测 3/3 全部已播种。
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


print("=== 一、复核『使用随机』声明（按新 schema 显式取字段） ===")
# 复核对象 = 旧子串判据命中 ∪ AST 判据命中。
# 只遍历 uses_random 会把假阳性那条自己过滤掉，从而看不到判据本身的错误——这曾是本脚本的 bug。
flagged = [r for r in R if r.get("uses_random_substr") or r.get("uses_random")]
rows = []
for r in flagged:
    rnd, seed, obs, img, cam, src = evidence(r["path"])
    real = bool(rnd)                      # 本脚本独立 AST 复扫，不信任落盘字段
    if real != bool(r.get("uses_random")):
        print("    !! 落盘字段与本脚本 AST 复扫不一致：%s" % r["path"])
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
                 "note": "AST 确认使用随机" if real else "子串假阳性：AST 未找到随机调用（旧判据过宽）"})
    if not real:
        print("    >>> 假阳性：子串命中但无真实随机调用")

n_sub = sum(1 for r in R if r.get("uses_random_substr"))
n_ast = sum(1 for r in R if r.get("uses_random"))
n_real = sum(1 for x in rows if x["note"].startswith("AST 确认"))
n_seed = sum(1 for r in R if r.get("uses_random") and r.get("random_seeded"))
print("\n  小结：旧子串判据命中 %d 份，AST 判据命中 %d 份，本脚本 AST 复扫确认 %d 份，"
      "假阳性 %d 份；已播种 %d 份 / 未播种 %d 份"
      % (n_sub, n_ast, n_real, n_sub - n_real, n_seed, n_real - n_seed))
assert n_sub == 4, "旧子串判据命中数变化：%d" % n_sub
assert n_ast == 3 and n_real == 3, "AST 真随机份数变化：落盘 %d / 复扫 %d" % (n_ast, n_real)
assert n_seed == 3, "已播种份数变化：%d" % n_seed
assert len(rows) == 4 and sum(1 for x in rows if x["evidence_lines"] == "NONE") == 1, \
    "清单未同时收录 3 例真随机与 1 例假阳性"

print("\n=== 二、41 份无外部感知 SR≥90 ===")
blind = [r for r in R if r["tier"] in ("proprio_only", "no_perception")
         and not r.get("suspect") and r["success_rate"] >= 90]
assert len(blind) == 41, len(blind)
for r in blind:
    rnd, seed, obs, img, cam, src = evidence(r["path"])
    assert not cam and not img, "清洗后不应出现视觉证据：%s" % r["path"]
    note = ("读取本体感知(low_dim_obs 等)的行号；无相机键/无图像调用（已断言）"
            if r["tier"] == "proprio_only" else
            "不读任何观测——纯程序化动作；无相机键/无图像调用（已断言）")
    rows.append({"list": "blind_sr90", "task": r["task"], "agent": r["agent"], "session": r["session"],
                 "tier": r["tier"], "success_rate": r["success_rate"], "file": r["path"],
                 "evidence_lines": ";".join(map(str, obs)) or "NONE(不读任何观测)",
                 "seeded_lines": "n/a", "sha256_12": r["sha256"][:12],
                 "note": note})
assert sum(1 for x in rows if x["list"] == "blind_sr90") == 41
print("blind_sr90 中 proprio_only %d 份 / no_perception %d 份" % (
    sum(1 for x in rows if x["list"] == "blind_sr90" and x["tier"] == "proprio_only"),
    sum(1 for x in rows if x["list"] == "blind_sr90" and x["tier"] == "no_perception")))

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
