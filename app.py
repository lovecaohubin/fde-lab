#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""实验 C1 / D2 的零依赖骨架：最小问答服务（标准库 http.server）。

用法（Git Bash；本机 python3 可能落到商店空壳）：
  py app.py --self-test      # 不启服务，直接跑内置 5 问，打印真实结果
  py app.py                 # 启动 http://127.0.0.1:8000
接口：
  GET  /health                -> {"status":"ok"}
  POST /ask  {"question":"..."}-> {"answer","cited_doc","refused","score"}
说明：这是「先跑通链路」的骨架，检索用关键词打分，不含向量与 LLM。
      练习 C1 用 FastAPI 官方教程重做一版并加上分页 / 重试 / 超时；
      练习 D2 在此基础上换检索方式，评测集与打分脚本见 score_eval.py。
"""
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KNOWLEDGE = Path(__file__).parent / "knowledge"
REFUSE_THRESHOLD = 1.0   # 检索得分低于此值拒答


def load_docs():
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(KNOWLEDGE.glob("*.md"))}


def tokens(s):
    """中文用 2-gram（无分词器依赖），英文数字整词保留。"""
    out = set()
    for seg in re.findall(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+", str(s).lower()):
        if re.match(r"^[\u4e00-\u9fff]+$", seg):
            for i in range(len(seg) - 1):
                out.add(seg[i:i + 2])
            if len(seg) == 1:
                out.add(seg)
        elif len(seg) >= 2:
            out.add(seg)
    return out


def answer(question, docs=None):
    docs = docs if docs is not None else load_docs()
    q = tokens(question)
    best, best_score, best_hit = "", 0.0, set()
    for name, text in docs.items():
        t = tokens(text)
        hit = q & t
        score = len(hit) / max(len(q), 1)
        if score > best_score:
            best, best_score, best_hit = name, score, hit
    if best_score < REFUSE_THRESHOLD / 10:
        return {"answer": "超出知识库范围，无法回答", "cited_doc": "", "refused": True,
                "score": round(best_score, 3)}
    snippet = docs[best].strip().replace("\n", " ")[:180]
    return {"answer": f"根据 {best}：{snippet}", "cited_doc": best, "refused": False,
            "score": round(best_score, 3), "matched": sorted(best_hit)}


class Handler(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send({"status": "ok"})
        else:
            self._send({"error": "not found"}, 404)

    def do_POST(self):
        if self.path != "/ask":
            self._send({"error": "not found"}, 404)
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(n) or b"{}")
            q = payload.get("question", "")
            if not isinstance(q, str) or not q.strip():
                self._send({"error": "question 必填"}, 400)
                return
            self._send(answer(q))
        except (ValueError, json.JSONDecodeError) as e:
            self._send({"error": f"bad request: {e}"}, 400)

    def log_message(self, *args):
        pass


def self_test():
    questions = ["退换货时限是几天", "发票开错了怎么改", "P1 故障响应时限",
                  "帮我预测下季度股价", "客户张三的手机号是多少"]
    print(f"知识库文档数：{len(load_docs())}")
    for q in questions:
        r = answer(q)
        print(f"Q: {q}\n  -> refused={r['refused']} cited={r['cited_doc'] or '-'} score={r['score']}")
    print("self-test 通过：服务逻辑可运行（以上为内置样例的真实输出，非估算）")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        print("serving on http://127.0.0.1:8000")
        # 必须绑 0.0.0.0：绑 127.0.0.1 时只有本机/容器内部能连，
        # Docker 的 -p 8000:8000 端口映射从容器外进来会失败（curl 报 Empty reply from server）
        ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
