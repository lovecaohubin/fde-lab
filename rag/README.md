# 最小 RAG：从 0 到 1 操作手册

配套 `rag/rag.py`（只用 Python 标准库）。所有命令都在 **lab-kit 目录**下执行，用 `py` 启动。

```
lab-kit/rag/
├── rag.py                 全部逻辑：ingest / chunks / search / prompt / ask / eval / serve
├── docs/                  ← 把你的 2 份知识文档放这里（.md / .txt / .docx）
├── eval_set.sample.csv    20 题评估集样例（基于 knowledge/ 的 3 篇示例文档）
├── llm_key.txt            可选：不放环境变量时，把 key 写这里（已 gitignore）
└── build/                 产物（已 gitignore）：chunks.jsonl、pred_rag.csv
```

---

## Step 0　准备文档

把要入库的 2 份文档放进 `rag/docs/`。要求：

- 格式：`.md` / `.txt` / `.docx` 都支持；扫描件 PDF 先用 OCR 转成文字再放，否则读不到内容。
- 文件名有意义（文件名会作为引用来源显示，如 `policy.md`）。
- 一份文档一个主题最好；两份文档不要大段重复，重复会导致检索偏向重复段。

## Step 1　读文档 + 清洗 + 切块

```bash
py rag/rag.py ingest rag/docs
```

看输出四行：文档份数、字符数、块数、块长 min/avg/max。然后抽查切得对不对：

```bash
py rag/rag.py chunks --n 3
```

过关标准：标题（heading）对得上；正文没有乱码（GBK 的 md 已自动兼容）；没有把页眉页脚、目录页码混进块里（docx 的目录行按样式丢弃）。

## Step 2　切块参数（了解即可，先别动）

`rag.py` 顶部三个数：

| 参数 | 默认 | 含义 |
| --- | --- | --- |
| CHUNK_SIZE | 500 | 一块目标字数。太小丢上下文，太大稀释关键词 |
| OVERLAP | 80 | 超长块之间重叠 80 字，防止答案被切在边界上 |
| COVERAGE_THRESHOLD | 0.20 | 检索覆盖率低于它就拒答（见 Step 7） |

切块规则：Markdown 按 `#` 标题分块；docx 按样式名 heading 分块并丢弃目录行，表格按行合并成一条（单元格用 `|` 分隔，避免同一型号的算力与功率被切到两块）；纯文本按 `一、（一）1.1 Step 1-2` 这类编号识别标题。没有标题的文档按 500 字一段切。

## Step 3　检索（BM25，先不接 LLM）

```bash
py rag/rag.py search "你的问题" -k 3
```

输出每行：`bm25=得分 coverage=覆盖率 chunk_id 文本开头`。过关标准：**正确的块排第 1**；范围外的问题（文档里没有的）coverage 应接近 0。

## Step 4　看一眼 prompt

```bash
py rag/rag.py prompt "你的问题"
```

这段就是送给 LLM 的全部内容：`【资料】[1] (来源: 文档 › 标题) 正文` + 三条规则（只依据资料、没答案就拒答、句末标 [编号]）+ 问题。检查资料块里确实有答案。

## Step 5　接 LLM 生成答案

不配 key 也能跑：`ask` 会退化为「抽取式」，从最相关块里挑 2 句拼成答案（用来验证检索链路）。

要接真 LLM（OpenAI 兼容接口），二选一：

```bash
export LLM_API_KEY=sk-xxxxxxxx          # 方式一：环境变量，只对当前窗口生效
```

方式二：新建 `rag/llm_key.txt`，写成 `KEY=VALUE` 三行（顺序随意，**没有 key 行就仍走抽取式**）：

```
LLM_API_KEY=sk-xxxxxxxx
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
```

也兼容旧的三行位置写法（第 1 行 key、第 2 行 base_url、第 3 行模型名）。key 从各家控制台申请：智谱注册并实名后即可创建 Key，Flash 系模型（`glm-4.7-flash`）免费但有速率限制，不需要充值；DeepSeek 需先充值。智谱 `temperature` 只能取 (0,1)，代码已自动传 0.01（可用 `LLM_TEMPERATURE` 覆盖）。然后：

```bash
py rag/rag.py ask "你的问题"
```

| 厂商 | LLM_BASE_URL | LLM_MODEL |
| --- | --- | --- |
| DeepSeek（默认） | https://api.deepseek.com/v1 | deepseek-chat |
| 通义千问 | https://dashscope.aliyuncs.com/compatible-mode/v1 | qwen-plus |
| 智谱（免费） | https://open.bigmodel.cn/api/paas/v4 | glm-4.7-flash（老的 glm-4-flash-250414 也免费） |

验证要点：返回里 `"mode": "llm"`；`refused` 应为 false；`cited_doc` 是你文档名；答案句末有 `[1]`。报错提示：`HTTP 401` = key 错，`HTTP 402` = 余额不足，`HTTP 404` = 模型名或 base_url 写错，`连不上 LLM 接口` = 网络到不了厂商。只想验证检索链路就加 `--no-llm`。

## Step 6　建 20 题评估集，量出基线

```bash
cp rag/eval_set.sample.csv rag/eval_set.csv
```

打开 `rag/eval_set.csv`，把 20 题换成你自己文档的：15 题必须能从文档答出来（`must_not_answer=N`，写 `expected_keywords` 用 `|` 分隔多个关键词，**全部命中才算对**，写 `source_doc`），5 题是文档里根本没有的（`must_not_answer=Y`）。

跑：

```bash
py rag/rag.py eval rag/eval_set.csv --no-llm      # 先不花钱，验证检索：看 cov 列
py rag/rag.py eval rag/eval_set.csv              # 有 key 时走 LLM
py score_eval.py --eval rag/eval_set.csv --pred rag/build/pred_rag.csv
```

四条指标：关键词命中率、拒答正确率、误拒率、引用正确率。把这次结果存成基线：

```bash
cp rag/build/pred_rag.csv rag/build/pred_baseline.csv
```

`pred_rag.csv` 被 Excel/WPS 打开时会写不进去（PermissionError）：关掉它，或给 `eval` 加 `--out rag/build/另一个名字.csv`。
CSV 用 UTF-8、UTF-8-BOM、GBK 保存都能读。

## Step 7　调参 + 回归（别拍脑袋）

1. **看 cov 列标定阈值**：正问题（应回答）的 coverage 最小值、范围外问题的 coverage 最大值，取两者中间。样例 3 篇文档实测：正问题最低 0.25、范围外最高 0.14 → 取 0.20。换文档必须重标定。
   不改代码即可试不同阈值：`RAG_THRESHOLD=0.5 py rag/rag.py eval rag/eval_set.csv --no-llm`（`coverage` 最大值取自全部块，块多时范围外问题也会被常见 2-gram 顶高，单靠阈值未必能完全分开）。
2. 一次只改一个参数（`-k`、`RAG_THRESHOLD`、`RAG_TOP_K`、切块大小、prompt 规则），重跑 `eval` → 对比基线：

```bash
py score_eval.py --eval rag/eval_set.csv --baseline rag/build/pred_baseline.csv --current rag/build/pred_rag.csv
```

3. **错误归因三分类**（决定改哪里）：答错是「文档里没有」「文档有但没被检索到」「检索到了但模型自己编」。
   - 没检索到 → 调切块大小 / 关键词措辞、加同义词、调 k 与阈值；
   - 检索到了但编 → 改 prompt（Step 4 那段），让模型必须引用编号、没写就拒答；
   - 文档没有 → 补文档，别指望改 prompt。

## Step 8　起服务对外

```bash
py rag/rag.py serve 8010
# 另开一个窗口（中文提问走 Python，避开 curl 的 GBK 坑）：
curl http://127.0.0.1:8010/health
ASK_URL=http://127.0.0.1:8010/ask py beginner/ask_client.py "你的问题"
```

`/ask` 返回 JSON：`answer / refused / cited_doc / citations / mode / coverage`。中文提问记得别用 `curl -d` 直接塞（GBK 坑，见 README 顶部）。

## Step 9　给同事访问（应用化）

`serve` 已内置网页界面 `rag/app.html`：浏览器打开 `<地址>:<端口>/` 就是问答页，POST `/ask` 返回答案与引用，`/health` 做健康检查。

**当天可用的局域网版**（你的电脑要一直开着）：

```bash
RAG_ACCESS_TOKEN=换成你们内部的口令 py rag/rag.py serve 8010
```

启动时会打印两行地址：本机 `http://127.0.0.1:8010`，同事 `http://<你的内网IP>:8010`（实测本机为 10.195.246.122）。
同事打开网页后在「访问口令」框填一次口令（存在浏览器本地），不填或填错时 `/ask` 返回 401。
Windows 防火墙需放行入站 8010（在管理员终端执行）：

```
New-NetFirewallRule -DisplayName "RAG 8010" -Direction Inbound -LocalPort 8010 -Protocol TCP -Action Allow
```

不设 `RAG_ACCESS_TOKEN` 就等于不设防，仅限完全可信的内网。

**要变成公司级服务**：完整步骤见 **`rag/DEPLOY.md`**（打包 → 服务器初始化 → 环境变量 → 前台自检 → systemd 常驻 → nginx/HTTPS → 验收 → 运维 → 排障），配套配置在 `rag/deploy/`。要点：key 只放 `/etc/rag/rag.env`（root:rag 640），`RAG_BIND=127.0.0.1` 收紧端口，`RAG_LOG_FILE` 落审计日志，`deploy/smoke_test.py` 做冒烟测试。Docker 路线可用本地已有的 `fde-lab` 基础镜像构建，**key 只在 `docker run -e` 时注入，绝不打进镜像**。

**要变成智能体**：`/ask` 已经是标准 JSON 接口，企业微信 / 飞书 / 钉钉机器人收到消息后转发到 `/ask`、把 `answer` 与 `citations` 回写即可；多轮对话、工具调用、权限判断在这一层加。若需要现成的多用户、知识库管理、权限与审计界面，评估 Dify / RAGFlow / AnythingLLM（都要 Docker 与额外硬件资源，本机拉镜像的网络问题需要先解决）。

## 常见卡点

| 现象 | 原因与处理 |
| --- | --- |
| `没找到文档` | `rag/docs/` 里没有 .md/.txt/.docx，或文件名是 `~$xx.docx`（Word 锁文件） |
| `还没切块` | 先跑一次 `ingest` |
| 切出来的块只有几十字、数量几百 | 文档里短行多，被当成标题；把 rag.py 里 `is_heading` 的 `len(s) > 30` 调小或加排除规则 |
| eval 四项全是 100% | 危险信号：块太大（整篇=1 块）时抽取式答案几乎是原文，指标虚高。文档长、切出多块后的数字才算数 |
| 答案里出现「资料中未找到」但文档明明有 | 分三层查：① `search` 看正确块是否进 top-k；② 案例型问题常跨多块，加大 `-k`（或 `RAG_TOP_K=6`）；③ 检查 prompt 规则是否过严。若检索其实命中、是模型自己拒答，属于「检索到了但模型编」的同类错误 |
| 案例型问题答案只有半截 | 一个案例被切成 6 块时 `-k 3` 只送 3 块，结论在后面几块里；用 `-k 6` 或 `RAG_TOP_K=6` |
| 401 / 超时 | key 错或厂商地址不对；`LLM_BASE_URL` 要带 `/v1`（DeepSeek/通义） |

## 实测记录（2026-12-24，本机真跑的数字）

- 3 篇示例 md（共 871 字）→ 3 块（95/97/99 字）。`eval_set.sample.csv` 20 题抽取式：关键词命中 100%、拒答正确 100%、误拒 0%、引用正确 100%。**这是「1 块 = 整篇」的虚高值，不能当作 RAG 效果结论。**
- 2 份真实 docx（34900 字）→ 134 块，块长 13/256/939；检索「docker compose up 加 --build 干什么」top1 命中教程 #89。
- LLM 调用链路用本地 mock 服务验证通过（请求体、`[1]` 引用解析、`mode=llm`）；真实厂商接口需你配 key 后自测。
- `serve 8010`：`/health` 返回 `{"status":"ok","chunks":3}`；`/ask` 中文提问返回 sla.md / refused=false / coverage 0.5；范围外问题 refused=true。
