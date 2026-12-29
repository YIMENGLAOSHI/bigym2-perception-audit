#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全量抓取 + 感知层级分类（可断点续传）。

用法：
    python scripts/fetch_classify.py            # 抓全部并分类
    python scripts/fetch_classify.py --limit 50 # 先跑一小批
输出：
    raw/policies.csv, raw/policies/<task>/<session>/policy.py
    out/classified.jsonl   每行一份程序的静态判定
    out/MANIFEST.sha256    已下载文件的哈希清单
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.request

REPO = "SWIRL-Lab/bigym2-agent-rollouts"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(HERE, "raw")
OUT = os.path.join(HERE, "out")

CAM_KEYS = {"head", "left_wrist", "right_wrist"}
PRO_KEYS = {"low_dim_obs", "proprio", "proprioception"}
VISION_CALLS = {"image", "observe", "depth", "get_image", "render"}
DYN = {"getattr", "setattr", "eval", "exec", "__import__", "globals", "locals", "vars"}

# 随机性判据（v2：AST 版）。
# 旧版是子串匹配 "random." in src，实测把文里出现 "random." 却无任何随机调用的
# 程序也算成使用随机（389 份里 1 例假阳性），故改为按 AST 调用点判定。
RND_ATTRS = {"random", "randint", "choice", "choices", "shuffle", "sample", "uniform",
             "gauss", "normal", "rand", "randn", "permutation", "beta", "binomial",
             "poisson", "exponential", "random_sample", "default_rng", "RandomState"}
RND_HOSTS = {"random", "np", "numpy"}


def random_sites(tree, src):
    """返回 (真实随机调用行, 播种行)。只认宿主为 random / np / numpy 的调用与属性。"""
    rnd, seed = set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            host = getattr(n.func.value, "id", "") or getattr(n.func.value, "attr", "")
            attr = n.func.attr
            if host in RND_HOSTS:
                if attr in RND_ATTRS:
                    rnd.add(n.lineno)
                if attr in ("seed", "default_rng", "RandomState"):
                    seed.add(n.lineno)
        elif isinstance(n, ast.Attribute) and n.attr in RND_ATTRS:
            host = getattr(n.value, "id", "") or getattr(n.value, "attr", "")
            if host in RND_HOSTS:
                rnd.add(n.lineno)
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.name.split(".")[0] == "random":
                    rnd.add(n.lineno)
        elif isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "random":
            rnd.add(n.lineno)
    return sorted(rnd), sorted(seed)



def ensure_dirs():
    os.makedirs(os.path.join(RAW, "policies"), exist_ok=True)
    os.makedirs(OUT, exist_ok=True)


def get(url, tries=5, timeout=120):
    for k in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(
                url, headers={"User-Agent": "paudit"}), timeout=timeout).read()
        except Exception:
            if k == tries - 1:
                return None
            time.sleep(4 + 3 * k)
    return None


def hf_url(path, tree=False):
    if tree:
        return "https://huggingface.co/api/datasets/%s/tree/main/%s" % (
            urllib.parse.quote(REPO), urllib.parse.quote(path))
    return "https://huggingface.co/datasets/%s/resolve/main/%s" % (
        urllib.parse.quote(REPO), urllib.parse.quote(path))


def read_csv(raw_bytes):
    lines = [l for l in raw_bytes.decode("utf-8", "replace").splitlines() if l.strip()]
    hdr = [h.strip() for h in lines[0].split(",")]
    out = []
    for l in lines[1:]:
        parts = [p.strip() for p in l.split(",")]
        if len(parts) == len(hdr):
            out.append(dict(zip(hdr, parts)))
    return hdr, out


def classify(src):
    """静态感知层级判定。

    返回 dict，含 tier / 证据 / suspect 标记（可能误判的程序单独标，不隐藏）。
    """
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return {"tier": "unparsable", "why": "SyntaxError: %s" % e.msg, "nlines": src.count("\n")}

    strs, attrs, calls, mods = set(), set(), set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            strs.add(n.value)
        elif isinstance(n, ast.Attribute):
            attrs.add(n.attr.lower())
        elif isinstance(n, ast.Call):
            if isinstance(n.func, ast.Attribute):
                calls.add(n.func.attr.lower())
            elif isinstance(n.func, ast.Name):
                calls.add(n.func.id.lower())
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            mods.add(n.module.split(".")[0])

    cam_keys = bool(strs & CAM_KEYS)
    vision_calls = bool(calls & VISION_CALLS)
    img_attr = any(w in a for a in attrs for w in ("image", "rgb", "camera", "frame"))
    uses_cv2 = "cv2" in mods
    uses_pil = bool(mods & {"PIL", "pillow"})

    proprio = bool(strs & PRO_KEYS) or any("proprio" in a for a in attrs)

    vision = cam_keys or vision_calls or img_attr
    if vision:
        tier = "vision"
    elif proprio:
        tier = "proprio_only"
    else:
        tier = "no_perception"

    # 反向核验：判为无视觉却用了图像库/动态派发 → 标 suspect，结论里单列
    suspect = []
    if not vision:
        if uses_cv2:
            suspect.append("imports cv2 but no camera key/call")
        if uses_pil:
            suspect.append("imports PIL")
        if calls & {"imread", "imdecode", "cvtColor", "COLOR_RGB2HSV"}:
            suspect.append("image-processing call")
    if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in DYN for n in ast.walk(tree)):
        suspect.append("dynamic dispatch (getattr/eval) — static analysis may miss paths")

    rnd_lines, seed_lines = random_sites(tree, src)

    return {
        "tier": tier, "cam_keys": cam_keys, "vision_calls": vision_calls, "img_attr": img_attr,
        "uses_cv2": uses_cv2, "proprio": proprio, "suspect": suspect,
        "nlines": src.count("\n"),
        "uses_time": bool(mods & {"time", "datetime"}) or "perf_counter" in calls,
        # v2：AST 判定。旧子串判据保留为 *_substr，用于暴露两者差异。
        "uses_random": bool(rnd_lines),
        "random_lines": rnd_lines,
        "random_seeded": bool(seed_lines),
        "seed_lines": seed_lines,
        "uses_random_substr": bool(mods & {"random"}) or "np.random" in src or "random." in src,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    ensure_dirs()

    cfp = os.path.join(RAW, "policies.csv")
    if not os.path.exists(cfp):
        b = get(hf_url("policies.csv"))
        if b is None:
            print("policies.csv 下载失败", file=sys.stderr)
            return 2
        open(cfp, "wb").write(b)
    hdr, rows = read_csv(open(cfp, "rb").read())
    print("policies.csv: %d 行, %d 列" % (len(rows), len(hdr)))

    done, res = 0, []
    jf = open(os.path.join(OUT, "classified.jsonl"), "a", encoding="utf-8")
    for i, r in enumerate(rows):
        path = r.get("files", "")
        if not path.endswith("policy.py"):
            continue
        if args.limit and done >= args.limit:
            break
        local = os.path.join(RAW, path.replace("/", os.sep))
        if os.path.exists(local) and os.path.getsize(local) > 0:
            src = open(local, encoding="utf-8", errors="replace").read()
        else:
            b = get(hf_url(path))
            if b is None:
                res.append({"row": r, "tier": "download_failed"})
                continue
            os.makedirs(os.path.dirname(local), exist_ok=True)
            open(local, "wb").write(b)
            src = b.decode("utf-8", "replace")
            time.sleep(0.15)
        c = classify(src)
        c.update({"task": r["task"], "agent": r["agent"], "session": r["session"],
                  "success_rate": float(r.get("success_rate") or 0),
                  "policy_lines_csv": int(r["policy_lines"]) if r.get("policy_lines", "").isdigit() else None,
                  "cost_usd": float(r["cost_usd"]) if r.get("cost_usd") else None,
                  "budget_used": r.get("budget_used"), "harness": r.get("harness"),
                  "harness_version": r.get("harness_version"), "effort": r.get("effort"),
                  "sha256": hashlib.sha256(src.encode()).hexdigest()})
        jf.write(json.dumps(c, ensure_ascii=False) + "\n")
        res.append(c)
        done += 1
        if done % 25 == 0:
            jf.flush()
            print("  已处理 %d" % done)
    jf.close()

    # 哈希清单
    with open(os.path.join(OUT, "MANIFEST.sha256"), "w", encoding="utf-8") as fh:
        for dp, _, fn in os.walk(os.path.join(RAW, "policies")):
            for f in fn:
                p = os.path.join(dp, f)
                fh.write("%s  %s\n" % (hashlib.sha256(open(p, "rb").read()).hexdigest(),
                                       os.path.relpath(p, HERE).replace("\\", "/")))
    print("\n本次处理 %d 份，累计 jsonl 行数 %d" % (done, sum(1 for _ in open(os.path.join(OUT, "classified.jsonl"), encoding="utf-8"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
