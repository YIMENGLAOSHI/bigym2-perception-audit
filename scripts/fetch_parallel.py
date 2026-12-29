#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""并发抓取 + 分类（断点续传）。串行版 413 个要 40 分钟，这里 8 线程。"""
import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_classify import REPO, RAW, OUT, classify, ensure_dirs, read_csv  # noqa: E402

UA = {"User-Agent": "paudit"}


def get(url, tries=4, timeout=90):
    for k in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()
        except Exception:
            if k == tries - 1:
                return None
            time.sleep(3 + 2 * k)
    return None


def tree(prefix):
    """递归列 HF 数据集目录。"""
    out, sub = [], ""
    for _ in range(400):
        u = ("https://huggingface.co/api/datasets/%s/tree/main/%s?recursive=false&cursor=%s"
             % (urllib.parse.quote(REPO), urllib.parse.quote(prefix + sub), urllib.parse.quote(out and "" or "")))
        d = get(u)
        if d is None:
            break
        try:
            j = json.loads(d)
        except Exception:
            break
        for x in j:
            if x["type"] == "directory":
                out.extend(tree(x["path"]))
            elif x["path"].endswith("policy.py"):
                out.append(x["path"])
        break  # 单层，不处理分页（目录数远小于 1000）
    return out


def work(path):
    local = os.path.join(RAW, path.replace("/", os.sep))
    src = None
    if os.path.exists(local) and os.path.getsize(local) > 0:
        src = open(local, encoding="utf-8", errors="replace").read()
    else:
        b = get("https://huggingface.co/datasets/%s/resolve/main/%s" % (
            urllib.parse.quote(REPO), urllib.parse.quote(path)))
        if b is None:
            return path, None
        os.makedirs(os.path.dirname(local), exist_ok=True)
        open(local, "wb").write(b)
        src = b.decode("utf-8", "replace")
    c = classify(src)
    c["sha256"] = hashlib.sha256(src.encode()).hexdigest()
    c["path"] = path
    return path, c


def main():
    ensure_dirs()
    cfp = os.path.join(RAW, "policies.csv")
    if not os.path.exists(cfp):
        b = get("https://huggingface.co/datasets/%s/resolve/main/policies.csv" % urllib.parse.quote(REPO))
        open(cfp, "wb").write(b)
    _, rows = read_csv(open(cfp, "rb").read())
    meta = {}
    for r in rows:
        meta[r.get("files", "").replace("\\", "/")] = r
    print("policies.csv 行 = %d" % len(rows))

    paths = [r["files"].replace("\\", "/") for r in rows if r.get("files", "").endswith("policy.py")]
    paths = sorted(set(paths))
    print("用 CSV 路径，待取 policy.py = %d" % len(paths))

    t0 = time.time()
    res = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(work, p) for p in paths]
        for i, fu in enumerate(as_completed(futs), 1):
            p, c = fu.result()
            if c:
                res[p] = c
            if i % 50 == 0:
                print("  %d/%d  已用 %.0fs  失败 %d" % (i, len(paths), time.time() - t0, len(paths) - len(res)))

    with open(os.path.join(OUT, "classified.jsonl"), "w", encoding="utf-8") as fh:
        for p, c in res.items():
            m = meta.get(p, {})
            c.update({"task": m.get("task"), "agent": m.get("agent"), "session": m.get("session"),
                      "success_rate": float(m.get("success_rate") or 0),
                      "policy_lines_csv": int(m["policy_lines"]) if str(m.get("policy_lines", "")).isdigit() else None,
                      "cost_usd": float(m["cost_usd"]) if m.get("cost_usd") else None,
                      "budget_used": m.get("budget_used"), "harness": m.get("harness"),
                      "harness_version": m.get("harness_version"), "effort": m.get("effort"),
                      "model": m.get("model"), "files": p})
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")

    with open(os.path.join(OUT, "MANIFEST.sha256"), "w", encoding="utf-8") as fh:
        for dp, _, fn in os.walk(os.path.join(RAW, "policies")):
            for f in fn:
                q = os.path.join(dp, f)
                fh.write("%s  %s\n" % (hashlib.sha256(open(q, "rb").read()).hexdigest(),
                                       os.path.relpath(q, os.path.dirname(HERE_ROOT) if False else RAW).replace("\\", "/")))
    print("\n完成：分类 %d 份，未取到 %d 份，用时 %.0fs" % (len(res), len(paths) - len(res), time.time() - t0))


HERE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    main()
