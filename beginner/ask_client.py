# -*- coding: utf-8 -*-
"""问一问本地问答服务（UTF-8 安全，替掉在 Git Bash 里手敲 curl 的坑）。

为什么需要它：
  git bash 调用 curl.exe 时，命令行里的中文会被转成 GBK（0xcd 0xbb ...）发出去，
  服务端按 UTF-8 解码就会报：
    {"error": "bad request: 'utf-8' codec can't decode byte 0xcd ..."}
  本脚本用 Python 发请求，请求体由 Python 自己编码成 UTF-8，不会出现这个问题。

用法（在 lab-kit 目录下）：
  py beginner/ask_client.py "退换货时限是几天"
  py beginner/ask_client.py "发票开错了怎么改"
  py beginner/ask_client.py "帮我预测下季度股价"     # 预期被拒答
"""
import json
import os
import sys
import urllib.error
import urllib.request

URL = os.environ.get("ASK_URL", "http://127.0.0.1:8000/ask")   # 换端口：ASK_URL=http://127.0.0.1:8010/ask


def ask(question, url=URL, timeout=10):
    # 关键：ensure_ascii=False 后手动 encode("utf-8")，字节流一定是 UTF-8
    body = json.dumps({"question": question}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if len(sys.argv) < 2:
        print('用法: py beginner/ask_client.py "你的问题"')
        return 2
    question = " ".join(sys.argv[1:])
    try:
        code, data = ask(question)
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')}")
        return 1
    except Exception as e:  # 连不上 / 超时：先确认容器在跑 (docker compose ps)
        print(f"请求失败: {e}")
        print("排查: docker compose ps 看状态，docker compose logs --tail=20 看日志")
        return 1
    print(f"HTTP {code}  问题: {question}")
    print(f"  是否拒答 : {data.get('refused')}")
    print(f"  引用文档 : {data.get('cited_doc') or '-'}")
    score = data.get('score') if data.get('score') is not None else data.get('coverage')
    print(f"  检索得分 : {score}  ({data.get('mode', '-')})")
    print(f"  回答     : {data.get('answer', '')[:200]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
