#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""部署后冒烟测试：health / 网页首页 / 正例 / 范围外题。零第三方依赖。

用法：
  python3 deploy/smoke_test.py --url http://127.0.0.1:8010 --token 内部口令
  python3 deploy/smoke_test.py --url https://rag.example.com --token 内部口令
退出码 0 = 全部通过；1 = 有失败项。
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request

POSITIVE = "H100 SXM的功耗（TDP）"
NEGATIVE = "帮我预测下季度股价"


def get(url, timeout):
    t = time.time()
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace"), time.time() - t


def ask(base, question, token, timeout):
    body = json.dumps({"question": question}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base.rstrip("/") + "/ask", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "X-Token": token})
    t = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8")), time.time() - t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8010")
    ap.add_argument("--token", default="")
    ap.add_argument("--timeout", type=float, default=60)
    a = ap.parse_args()
    base = a.url.rstrip("/")
    results = []

    def record(name, ok, detail, elapsed=0):
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  {name}  ({elapsed:.2f}s)  {detail}")

    try:
        code, text, dt = get(base + "/health", a.timeout)
        d = json.loads(text)
        record("健康检查", code == 200 and d.get("status") == "ok",
               f"HTTP {code} status={d.get('status')} chunks={d.get('chunks')}", dt)
    except Exception as e:
        record("健康检查", False, str(e))

    try:
        code, text, dt = get(base + "/", a.timeout)
        record("网页首页", code == 200 and "<html" in text.lower(),
               f"HTTP {code} bytes={len(text.encode('utf-8'))}", dt)
    except Exception as e:
        record("网页首页", False, str(e))

    try:
        code, d, dt = ask(base, POSITIVE, a.token, a.timeout)
        record("正例应回答", code == 200 and not d.get("refused") and bool(d.get("cited_doc")),
               f"mode={d.get('mode')} refused={d.get('refused')} cited={d.get('cited_doc') or '-'}", dt)
    except urllib.error.HTTPError as e:
        record("正例应回答", False, f"HTTP {e.code} {e.read().decode('utf-8', 'replace')[:120]}")
    except Exception as e:
        record("正例应回答", False, str(e))

    try:
        code, d, dt = ask(base, NEGATIVE, a.token, a.timeout)
        record("范围外应拒答", code == 200 and d.get("refused") is True,
               f"refused={d.get('refused')} answer={str(d.get('answer'))[:30]}", dt)
    except Exception as e:
        record("范围外应拒答", False, str(e))

    print(f"\n{sum(results)}/{len(results)} 项通过：{base}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
