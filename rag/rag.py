#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 0 到 1 的最小 RAG：文档 -> 切块 -> 检索 -> 生成 -> 评测 -> 服务。

只用 Python 标准库（BM25 关键词检索 + 可选 LLM 生成），零 pip 安装。
用法（都在 lab-kit 目录下执行，用 py 启动）：

  py rag/rag.py ingest [文档目录]          # 第 1 步：读文档、清洗、切块 -> rag/build/chunks.jsonl
  py rag/rag.py chunks [--n 3]             # 第 1 步抽查：看看切出来的块长什么样
  py rag/rag.py search "问题" [-k 3]        # 第 3 步：只看检索，不生成
  py rag/rag.py prompt "问题"               # 第 4 步：打印将要发给 LLM 的 prompt
  py rag/rag.py ask "问题" [-k 3]           # 第 5 步：检索 + 生成（有 key 走 LLM，没 key 走抽取式）
  py rag/rag.py eval rag/eval_set.csv      # 第 6 步：批量跑评估集 -> rag/build/pred_rag.csv
  py rag/rag.py serve [8010]               # 第 8~9 步：HTTP 服务 /health、/ask 与网页界面 /

LLM 配置（两种任选其一）：
  1) 环境变量：export LLM_API_KEY=sk-xxx   （可选 LLM_BASE_URL、LLM_MODEL）
  2) 文件：在 rag/llm_key.txt 第一行写 key（该文件已在 .gitignore，别提交）
默认接 DeepSeek 的 OpenAI 兼容接口：base=https://api.deepseek.com/v1 model=deepseek-chat
换通义：LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1  LLM_MODEL=qwen-plus
给同事访问：RAG_ACCESS_TOKEN=内部口令 py rag/rag.py serve 8010（详见 rag/README.md Step 9）
服务器部署：RAG_BIND / RAG_LOG_FILE 与完整步骤见 rag/DEPLOY.md
"""
import argparse
import csv
import io
import json
import math
import os
import re
import socket
import sys
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent        # lab-kit/rag
DEFAULT_DOCS = ROOT / "docs"                  # 你的文档放这里
BUILD = ROOT / "build"                        # 中间产物：chunks.jsonl、pred_rag.csv
KEY_FILE = ROOT / "llm_key.txt"               # 不想用环境变量就把 key 写这里（已 gitignore）
UI_FILE = ROOT / "app.html"                   # 给同事用的网页界面
ACCESS_TOKEN = os.environ.get("RAG_ACCESS_TOKEN", "")   # 设了才要求口令；空 = 不设防
BIND_HOST = os.environ.get("RAG_BIND", "0.0.0.0")     # 服务器配合反代时设 127.0.0.1
LOG_FILE = os.environ.get("RAG_LOG_FILE", "")         # 问答审计日志（JSONL），空 = 不记录

CHUNK_SIZE = 500      # 每块目标字数
OVERLAP = 80          # 相邻块重叠字数，防止答案被切在边界上
K1, B = 1.5, 0.75     # BM25 两个旋钮（经典默认值，别急着改）
# 检索覆盖率低于它就拒答；换文档必须用评估集重新标定（方法见 rag/README.md Step 7）
# 不想改代码就用环境变量覆盖：RAG_THRESHOLD=0.5 py rag/rag.py eval rag/eval_set.csv
COVERAGE_THRESHOLD = float(os.environ.get("RAG_THRESHOLD", "0.20"))
TOP_K = int(os.environ.get("RAG_TOP_K", "6"))  # 送给 LLM 的证据块数量；长案例跨多块，默认 6

REFUSE_TEXT = "资料中未找到相关内容，无法回答。"


# ---------------------------------------------------------------- 第 1 步：读文档
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def decode_text(raw: bytes) -> str:
    """Windows 上文件可能是 UTF-8（带/不带 BOM）或 GBK（记事本「ANSI」），逐个试。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_txt(p: Path) -> str:
    return decode_text(p.read_bytes())


def read_docx(p: Path) -> str:
    """零依赖读 .docx：docx 本质是 zip；正文在 word/document.xml，样式名在 word/styles.xml。
    表格按行合并（单元格用 | 分隔），否则每个单元格会变成独立一行，切块时同一型号的
    算力与功率容易被切到两块，检索只命中算力就答错功耗。"""
    with zipfile.ZipFile(p) as z:
        root = ET.fromstring(z.read("word/document.xml"))
        names = {}
        if "word/styles.xml" in z.namelist():
            for st in ET.fromstring(z.read("word/styles.xml")).iter(W + "style"):
                nm = st.find(W + "name")
                names[st.get(W + "styleId") or ""] = (nm.get(W + "val") or "").lower() if nm is not None else ""
    body = root.find(W + "body")

    def para_text(para):
        return "".join(t.text or "" for t in para.iter(W + "t")).strip()

    def para_line(para):
        s = para_text(para)
        if not s:
            return None
        sid, ppr = "", para.find(W + "pPr")
        if ppr is not None and ppr.find(W + "pStyle") is not None:
            sid = ppr.find(W + "pStyle").get(W + "val") or ""
        name = names.get(sid, "")
        if name.startswith(("toc", "目录")):
            return None                      # 目录行是重复的标题+页码，丢掉
        if name.startswith(("heading", "标题")):
            s = "## " + s
        return s

    lines = []
    for node in body if body is not None else root:
        if node.tag == W + "p":
            s = para_line(node)
            if s:
                lines.append(s)
        elif node.tag == W + "tbl":
            for tr in node.findall(W + "tr"):
                cells = [" ".join(filter(None, (para_text(pp) for pp in tc.iter(W + "p")))).strip()
                         for tc in tr.findall(W + "tc")]
                row = " | ".join(cells)
                if row.strip(" |"):
                    lines.append(row)
    return "\n".join(lines)


def clean(text: str) -> str:
    text = text.replace("\u3000", " ").replace("\xa0", " ").replace("\t", " ")
    text = re.sub(r"<[^>]{1,80}>", "", text)          # 去 HTML 残留
    text = re.sub(r"[ ]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def load_docs(docs_dir: Path):
    files = sorted([p for p in docs_dir.iterdir()
                    if p.suffix.lower() in (".md", ".txt", ".docx") and not p.name.startswith("~$")])
    if not files:
        sys.exit(f"没找到文档：{docs_dir} 里需要放 .md / .txt / .docx 文件")
    docs = []
    for p in files:
        text = read_docx(p) if p.suffix.lower() == ".docx" else read_txt(p)
        docs.append({"doc": p.name, "text": clean(text)})
    return docs


# ---------------------------------------------------------------- 第 2 步：切块
HEADING_RE = re.compile(
    r"^(#{1,6}\s|第[零一二三四五六七八九十百\d]+[章节条]|[一二三四五六七八九十]+、|"
    r"（[零一二三四五六七八九十\d]+）|\d+(?:\.\d+)*[、.．]|[A-Za-z]+\s*\d+[-–—]\d+)")


def is_heading(line: str) -> bool:
    s = line.strip()
    if s.startswith("#"):
        return True
    if len(s) > 30 or s.endswith(tuple("。！？；，.!?,;:：")):
        return False
    # 没有样式也没有 # 的纯文本：只认「第一章 / 一、/（一）/ 1.1 / A-1」这类编号开头的短行
    return bool(HEADING_RE.match(s))


def chunk_text(text: str):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    chunks, buf, blen, heading = [], [], 0, ""

    def flush(keep_overlap=True):
        nonlocal buf, blen
        t = "\n".join(buf).strip()
        if t:
            chunks.append({"heading": heading, "text": t})
        tail = t[-OVERLAP:] if keep_overlap and len(t) > OVERLAP else ""
        buf, blen = ([tail], len(tail)) if tail else ([], 0)

    for ln in lines:
        if is_heading(ln):          # 标题必开新块，且不把上一块的尾巴带过来
            if buf:
                flush(keep_overlap=False)
            heading = ln.lstrip("#").strip()
            continue
        buf.append(ln)
        blen += len(ln) + 1
        if blen >= CHUNK_SIZE:      # 超长才靠重叠把句子接起来
            flush()
    if buf:
        t = "\n".join(buf).strip()
        if t:
            chunks.append({"heading": heading, "text": t})
    return chunks


def build_chunks(docs):
    out = []
    for d in docs:
        for i, c in enumerate(chunk_text(d["text"])):
            out.append({"chunk_id": f"{d['doc']}#{i:02d}", "doc": d["doc"],
                        "heading": c["heading"], "text": c["text"]})
    return out


# ---------------------------------------------------------------- 第 3 步：检索（BM25）
def tokens(s: str):
    """中文按 2-gram 切（不装分词器的折中），英文数字按整词。返回列表（可有重复，用于词频）。"""
    out = []
    for seg in re.findall(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+", str(s).lower()):
        if re.fullmatch(r"[\u4e00-\u9fff]+", seg):
            if len(seg) == 1:
                out.append(seg)
            else:
                out.extend(seg[i:i + 2] for i in range(len(seg) - 1))
        elif len(seg) >= 2 or seg.isdigit():
            out.append(seg)
    return out


# 中文 2-gram 下「功耗」与「功率」互不相交，做最小同义扩展；只用于 BM25 打分，不参与覆盖率
QUERY_SYNONYMS = {"功耗": "功率", "功率": "功耗", "时延": "延迟", "延迟": "时延"}


class Index:
    def __init__(self, chunks):
        self.chunks = chunks
        self.tfs, self.dls, df = [], [], Counter()
        for c in chunks:
            tf = Counter(tokens(c["heading"] + "\n" + c["text"]))
            self.tfs.append(tf)
            self.dls.append(sum(tf.values()))
            df.update(tf.keys())
        self.n = len(chunks)
        self.avgdl = sum(self.dls) / max(self.n, 1)
        self.idf = {w: math.log(1 + (self.n - n + 0.5) / (n + 0.5)) for w, n in df.items()}

    def search(self, question, k=TOP_K):
        q = list(dict.fromkeys(tokens(question)))
        terms = list(dict.fromkeys(q + [w for a, b in QUERY_SYNONYMS.items() if a in q
                                       for w in tokens(b)]))
        res = []
        for i, c in enumerate(self.chunks):
            tf, dl = self.tfs[i], self.dls[i]
            s = 0.0
            for w in terms:
                f = tf.get(w, 0)
                if f:
                    s += self.idf[w] * f * (K1 + 1) / (f + K1 * (1 - B + B * dl / self.avgdl))
            coverage = sum(1 for w in q if w in tf) / max(len(q), 1)   # 问题被这块覆盖了多少
            res.append({"chunk": c, "bm25": round(s, 3), "coverage": round(coverage, 3)})
        res.sort(key=lambda x: (-x["bm25"], -x["coverage"]))
        return res[:k], (max((r["coverage"] for r in res), default=0.0))


# ---------------------------------------------------------------- 第 4 步：拼 prompt
def build_prompt(question: str, hits) -> str:
    blocks = []
    for i, h in enumerate(hits, 1):
        c = h["chunk"]
        src = f"{c['doc']} › {c['heading']}" if c["heading"] else c["doc"]
        blocks.append(f"[{i}]（来源：{src}）\n{c['text']}")
    return (
        "你是企业知识库问答助手。只能依据【资料】回答，禁止使用资料之外的知识。\n"
        "规则：\n"
        "1. 资料与问题主题相关时，必须基于资料作答：即使资料只是片段，也要写出能确认的部分并标 [编号]。\n"
        "   只有资料与问题完全无关时才回答：「" + REFUSE_TEXT + "」，不要猜测或编造。\n"
        "2. 用到的每一条资料，在句末用 [编号] 标注，例如 [1]。\n"
        "3. 数值必须对应问题所问的指标口径：区分算力（TFLOPS／PFLOPS）、功率（W／kW）、"
        "带宽（TB/s／GB/s）、显存（GB）、时延（s／ms）等不同量纲。\n"
        "   资料里只有别的指标数值（例如问功耗却只找到算力）时，明确说明资料未给出该指标，"
        "不得拿其他数值充当答案。\n"
        "4. 数值必须取自问题所指型号／对象对应的那一条资料，不得把其他型号或对象的数值套用过来。\n"
        "5. 用中文，先点明问题所问的概念或术语，再给结论，不超过 150 字。\n\n"
        "【资料】\n" + "\n\n".join(blocks) + "\n【资料结束】\n\n"
        "问题：" + question + "\n回答："
    )


# ---------------------------------------------------------------- 第 5 步：生成
def llm_config():
    """读 LLM 配置，环境变量优先，其次 rag/llm_key.txt。没有 key 时返回空串（调用方退化为抽取式）。

    llm_key.txt 支持两种写法：
      LLM_API_KEY=sk-xxx / LLM_BASE_URL=... / LLM_MODEL=...   （推荐，顺序随意）
      sk-xxx / https://... / deepseek-chat                    （旧的三行位置写法）
    """
    key = os.environ.get("LLM_API_KEY", "").strip()
    base = os.environ.get("LLM_BASE_URL", "").strip()
    model = os.environ.get("LLM_MODEL", "").strip()
    if KEY_FILE.exists():
        positional = []
        for line in decode_text(KEY_FILE.read_bytes()).splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith("export "):          # 防止把 bash 的 export 行原样贴进文件
                s = s[len("export "):].strip()
            name, sep, val = s.partition("=")
            name = name.strip().upper()
            if sep and name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
                if name == "LLM_API_KEY":
                    key = key or val.strip()
                elif name == "LLM_BASE_URL":
                    base = base or val.strip()
                else:
                    model = model or val.strip()
            else:
                positional.append(s)
        if positional:                       # 兼容三行位置写法
            key = key or positional[0]
            base = base or (positional[1] if len(positional) > 1 else "")
            model = model or (positional[2] if len(positional) > 2 else "")
    return key, (base or "https://api.deepseek.com/v1").rstrip("/"), model or "deepseek-chat"


def call_llm(prompt: str, timeout=90):
    key, base, model = llm_config()
    if not base.startswith(("http://", "https://")):
        sys.exit(f"LLM_BASE_URL 不合法：{base!r}。检查环境变量或 rag/llm_key.txt（应为 https://... 开头）")
    if not key or not key.isascii() or any(ch.isspace() for ch in key):
        sys.exit("LLM_API_KEY 没填或含中文/空白（可能还是占位符 sk-你的key）。请把 rag/llm_key.txt 里的 key 换成控制台复制的那串")
    # 智谱的 temperature 取值区间是 (0,1)，传 0 会被拒；其余厂商用 0 求稳定
    temp = os.environ.get("LLM_TEMPERATURE", "").strip()
    temp = float(temp) if temp else (0.01 if "bigmodel" in base else 0)
    body = {"model": model, "temperature": temp,
            "messages": [{"role": "user", "content": prompt}]}
    req = urllib.request.Request(base + "/chat/completions",
                                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                headers={"Content-Type": "application/json",
                                         "Authorization": "Bearer " + key}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:            # 401 key 错、402 余额不足、404 路径/模型名错
        detail = e.read().decode("utf-8", "replace")[:200]
        sys.exit(f"LLM 接口返回 HTTP {e.code}：{detail}")
    except urllib.error.URLError as e:             # 网络不通、DNS、超时
        sys.exit(f"连不上 LLM 接口 {base}：{e.reason}")
    return data["choices"][0]["message"]["content"].strip()


def extractive_answer(question: str, hits):
    """没配 LLM 时的退路：从最相关块里挑与问题重合最高的 2 句。"""
    q = set(tokens(question))
    c = hits[0]["chunk"]
    sents = [s.strip() for s in re.split(r"(?<=[。！？!?\n])", c["text"]) if s.strip()]
    top = sorted(range(len(sents)), key=lambda i: -len(q & set(tokens(sents[i]))))[:2]
    picked = "".join(sents[i] for i in sorted(top))
    src = f"《{c['doc']}》" + (f"「{c['heading']}」" if c["heading"] else "")
    return f"根据{src}：{picked}"


def ask(question: str, index: "Index", k: int = TOP_K, use_llm=None):
    hits, best_cov = index.search(question, k)
    if not hits or best_cov < COVERAGE_THRESHOLD:
        return {"question": question, "answer": REFUSE_TEXT, "refused": True,
                "cited_doc": "", "citations": [], "mode": "none",
                "coverage": best_cov}
    key, _, _ = llm_config()
    use_llm = bool(key) if use_llm is None else use_llm
    if use_llm:
        text = call_llm(build_prompt(question, hits))
        mode = "llm"
        nums = [int(n) for n in re.findall(r"\[(\d+)\]", text) if 1 <= int(n) <= len(hits)]
        cited = [hits[n - 1]["chunk"] for n in dict.fromkeys(nums)] or [hits[0]["chunk"]]
    else:
        text = extractive_answer(question, hits)
        mode = "extractive"
        cited = [hits[0]["chunk"]]
    t = text.strip()
    refused = t.startswith("资料中未找到") or t == REFUSE_TEXT
    return {"question": question, "answer": text, "refused": refused,
            "cited_doc": "" if refused else cited[0]["doc"], "mode": mode,
            "citations": [{"chunk_id": c["chunk_id"], "doc": c["doc"],
                           "heading": c["heading"]} for c in cited],
            "coverage": best_cov,
            "hits": [{"chunk_id": h["chunk"]["chunk_id"], "bm25": h["bm25"],
                      "coverage": h["coverage"]} for h in hits]}


# ---------------------------------------------------------------- 落盘与读取
def save_chunks(chunks):
    BUILD.mkdir(parents=True, exist_ok=True)
    p = BUILD / "chunks.jsonl"
    with p.open("w", encoding="utf-8", newline="\n") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    return p


def load_index():
    p = BUILD / "chunks.jsonl"
    if not p.exists():
        sys.exit("还没切块：先执行  py rag/rag.py ingest rag/docs")
    chunks = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    return Index(chunks)


# ---------------------------------------------------------------- 子命令
def cmd_ingest(args):
    docs_dir = Path(args.docs).resolve() if args.docs else DEFAULT_DOCS
    docs = load_docs(docs_dir)
    chunks = build_chunks(docs)
    if not chunks:
        sys.exit(f"没切出任何块：{docs_dir} 里的文档是空的，或全是无法识别的格式")
    p = save_chunks(chunks)
    sizes = [len(c["text"]) for c in chunks]
    print(f"文档 {len(docs)} 份：{[d['doc'] for d in docs]}")
    print(f"字符数：{[len(d['text']) for d in docs]}")
    print(f"切块 {len(chunks)} 块，块长 min/avg/max = {min(sizes)}/{sum(sizes)//len(sizes)}/{max(sizes)}")
    print(f"已写入：{p}")
    for c in chunks[:3]:
        print(f"  {c['chunk_id']}  [{c['heading']}]  {c['text'][:40].replace(chr(10), ' ')}...")


def cmd_chunks(args):
    idx = load_index()
    for c in idx.chunks[:args.n]:
        print(f"--- {c['chunk_id']} 标题「{c['heading']}」 {len(c['text'])} 字")
        print(c["text"][:300])


def cmd_search(args):
    idx = load_index()
    hits, _ = idx.search(args.question, args.k)
    for r in hits:
        c = r["chunk"]
        print(f"bm25={r['bm25']:<7} coverage={r['coverage']:<5} {c['chunk_id']}  {c['text'][:50].replace(chr(10), ' ')}")


def cmd_prompt(args):
    idx = load_index()
    hits, _ = idx.search(args.question, args.k)
    print(build_prompt(args.question, hits))


def cmd_ask(args):
    idx = load_index()
    out = ask(args.question, idx, args.k, use_llm=args.llm)
    print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_eval(args):
    idx = load_index()
    text = decode_text(Path(args.eval_set).read_bytes())
    rows = list(csv.DictReader(io.StringIO(text, newline="")))
    preds = []
    for r in rows:
        out = ask(r["question"], idx, args.k, use_llm=args.llm)
        preds.append({"id": r["id"], "answer": out["answer"],
                      "refused": "Y" if out["refused"] else "N", "cited_doc": out["cited_doc"]})
        print(f"{r['id']}  refused={preds[-1]['refused']}  cited={out['cited_doc'] or '-':12} "
              f"cov={out['coverage']:.2f}  {out['answer'][:30]}")
    BUILD.mkdir(parents=True, exist_ok=True)
    p = Path(args.out) if args.out else BUILD / "pred_rag.csv"
    try:
        with p.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=["id", "answer", "refused", "cited_doc"])
            w.writeheader()
            w.writerows(preds)
    except PermissionError:
        sys.exit(f"写不了 {p}：文件可能被 Excel/WPS 打开。关掉它重试，或用 --out 换个输出路径")
    print(f"已写入预测：{p}")
    print(f"下一步打分：py score_eval.py --eval {args.eval_set} --pred {p}")


def audit(question: str, out: dict):
    """可选审计日志：一行一问，便于复盘与合规检查；写日志失败不影响问答。"""
    if not LOG_FILE:
        return
    rec = {"ts": datetime.now().isoformat(timespec="seconds"), "question": question,
           "refused": out["refused"], "cited_doc": out["cited_doc"],
           "mode": out["mode"], "coverage": out["coverage"]}
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


class Handler(BaseHTTPRequestHandler):
    index = None

    def _send_raw(self, body: bytes, content_type: str, code=200):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send(self, obj, code=200):
        self._send_raw(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8", code)

    def do_GET(self):
        if self.path == "/health":
            self._send({"status": "ok", "chunks": len(self.index.chunks)})
        elif self.path in ("/", "/app.html") and UI_FILE.exists():
            self._send_raw(UI_FILE.read_bytes(), "text/html; charset=utf-8")
        else:
            self._send({"error": "not found"}, 404)

    def do_POST(self):
        if self.path != "/ask":
            self._send({"error": "not found"}, 404)
            return
        if ACCESS_TOKEN and self.headers.get("X-Token", "") != ACCESS_TOKEN:
            self._send({"error": "口令不对"}, 401)
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            q = body.get("question", "")
            if not isinstance(q, str) or not q.strip():
                self._send({"error": "question 必填"}, 400)
                return
            out = ask(q, self.index)
            out.pop("hits", None)
            audit(q, out)
            self._send(out)
        except (ValueError, UnicodeDecodeError) as e:
            self._send({"error": f"bad request: {e}"}, 400)

    def log_message(self, *args):
        pass


def cmd_serve(args):
    Handler.index = load_index()
    # 局域网直连用 0.0.0.0；服务器配合 nginx 反代时用 RAG_BIND=127.0.0.1 收紧
    if BIND_HOST in ("0.0.0.0", "::"):
        ip = socket.gethostbyname(socket.gethostname())
        print(f"同事访问：http://{ip}:{args.port}  （同一局域网）")
    else:
        print(f"仅监听 {BIND_HOST}:{args.port}  （由 nginx 反代对外）")
    print(f"chunks={len(Handler.index.chunks)}  LLM={'on' if llm_config()[0] else 'off/抽取式'}  "
          f"口令={'已开启' if ACCESS_TOKEN else '未设置'}  审计日志={LOG_FILE or '关闭'}")
    ThreadingHTTPServer((BIND_HOST, args.port), Handler).serve_forever()


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="最小 RAG：ingest -> search -> ask -> eval -> serve")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("ingest"); p.add_argument("docs", nargs="?", default=None)
    p = sub.add_parser("chunks"); p.add_argument("--n", type=int, default=3)
    for name in ("search", "prompt", "ask"):
        p = sub.add_parser(name); p.add_argument("question"); p.add_argument("-k", type=int, default=TOP_K)
        if name != "prompt":
            p.add_argument("--llm", dest="llm", action="store_true", default=None)
            p.add_argument("--no-llm", dest="llm", action="store_false")
    p = sub.add_parser("eval"); p.add_argument("eval_set"); p.add_argument("-k", type=int, default=TOP_K)
    p.add_argument("--out", default=None, help="预测结果输出路径（默认 rag/build/pred_rag.csv）")
    p.add_argument("--llm", dest="llm", action="store_true", default=None)
    p.add_argument("--no-llm", dest="llm", action="store_false")
    p = sub.add_parser("serve"); p.add_argument("port", nargs="?", type=int, default=8010)
    a = ap.parse_args()
    {"ingest": cmd_ingest, "chunks": cmd_chunks, "search": cmd_search, "prompt": cmd_prompt,
     "ask": cmd_ask, "eval": cmd_eval, "serve": cmd_serve}.get(a.cmd, lambda x: ap.print_help())(a)


if __name__ == "__main__":
    main()
