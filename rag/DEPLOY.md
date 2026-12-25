# 部署到一台服务器：完整步骤

把 `rag.py` 从「你电脑上的一个进程」变成「公司同事能稳定访问的服务」。所有命令可直接复制，括号里的值需要你替换。

## 0. 假设与边界

| 项 | 本方案的假设 |
| --- | --- |
| 服务器 | 一台 Linux（Ubuntu 22.04+/CentOS/麒麟/统信均可），有 systemd |
| 部署目录 | `/opt/rag` |
| 运行账号 | 系统账号 `rag`（无登录权限） |
| 端口 | 应用 `8010`，nginx 对外 `80`/`443` |
| 域名 | `rag.example.com`（换成公司域名；没有域名就直接用 IP + 80） |
| Python | 3.9+，只用标准库，无需 pip 安装任何包 |
| 模型 | 智谱 OpenAI 兼容接口，key 由服务器环境变量注入 |

Windows Server 的步骤见附录 A；不想装 nginx 的最小版见附录 B。云主机与内网服务器步骤完全相同，只是防火墙改为安全组。

**规模参考（本机实测）**：1 份 docx、112395 字、341 个知识块，`chunks.jsonl` 约 373 KB，索引全部在内存；`app.html` 约 16 KB。2 核 4 GB 的机器足够，瓶颈在模型接口而不在本机算力。

## 1. 准备清单

出发前确认这 7 项：

1. 服务器的 IP、可登录的普通账号（有 sudo）、SSH 端口。
2. 一个智谱 API key（形如 `id.secret`），以及余额/免费额度。
3. 一个内部访问口令（同事打开网页要填一次，浏览器本地保存）。
4. 域名与证书（可选；没有就用 IP 访问 HTTP，仅限内网）。
5. 防火墙/安全组能放行 80/443；8010 不对外。
6. 知识文档最终版（放进 `rag/docs/`）。
7. 评估集 `rag/eval_set.fixed.csv`（20 题，用于迁移后验收）。

## 2. 在本机打包

在 `lab-kit` 目录执行。**排除密钥文件、备份文件和评测中间产物**：

```bash
tar -czf rag-deploy.tar.gz \
  --exclude='llm_key.txt*' \
  --exclude='build/pred_*' \
  --exclude='__pycache__' \
  rag/

tar -tzf rag-deploy.tar.gz | head -20
```

`tar -tzf` 用来确认包里**没有** `llm_key.txt` 或 `.bak`。传到服务器：

```bash
scp rag-deploy.tar.gz 你的账号@服务器IP:/tmp/
```

## 3. 服务器初始化

```bash
sudo useradd -r -s /usr/sbin/nologin rag
sudo mkdir -p /opt/rag /etc/rag /var/log/rag
sudo tar -xzf /tmp/rag-deploy.tar.gz -C /opt
sudo chown -R rag:rag /opt/rag /var/log/rag
python3 --version
ls /opt/rag
```

`/opt/rag/` 下应有 `rag.py`、`app.html`、`docs/`、`build/`（含 `chunks.jsonl`）、`deploy/`、`DEPLOY.md`。

**在服务器上重建一次索引**（保证切块结果与服务器环境一致，不依赖 Windows 生成的产物）：

```bash
cd /opt/rag
sudo -u rag python3 rag.py ingest rag/docs
```

预期：`文档 1 份`、`切块 341 块`，块长 `20/355/828`。数字对不上说明文档版本不同，先核对 `docs/` 内容。

## 4. 写配置（key 只放这里）

```bash
sudo tee /etc/rag/rag.env > /dev/null <<'EOF'
LLM_API_KEY=换成你的key
LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4
LLM_MODEL=glm-4-flash
RAG_ACCESS_TOKEN=换成内部口令
RAG_BIND=127.0.0.1
RAG_TOP_K=6
RAG_THRESHOLD=0.5
RAG_LOG_FILE=/var/log/rag/ask.jsonl
EOF
sudo chown root:rag /etc/rag/rag.env
sudo chmod 640 /etc/rag/rag.env
```

| 变量 | 作用 |
| --- | --- |
| `LLM_API_KEY` | 模型密钥；**不要写进仓库、不要打进镜像、不要发群里** |
| `LLM_BASE_URL` / `LLM_MODEL` | 接口地址与模型编码 |
| `RAG_ACCESS_TOKEN` | 网页访问口令；`/ask` 校验 `X-Token` 头，错返回 401 |
| `RAG_BIND` | `127.0.0.1` 表示只由 nginx 反代对外，8010 不直接暴露 |
| `RAG_TOP_K` | 送进 prompt 的证据块数，默认 6（案例型问题跨多块） |
| `RAG_THRESHOLD` | 拒答覆盖率阈值；按评估集标定，当前文档实测取 0.5 |
| `RAG_LOG_FILE` | 问答审计日志（JSONL，一行一问），空则不记录 |

模板见 `deploy/rag.env.example`。

## 5. 前台自检（先别急着交给 systemd）

用同一个环境文件手动起一次，确认能跑通再常驻：

```bash
cd /opt/rag
sudo -u rag bash -c 'set -a; source /etc/rag/rag.env; set +a; exec python3 rag.py serve 8010'
```

另开一个窗口：

```bash
curl -s http://127.0.0.1:8010/health          # {"status":"ok","chunks":341}
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8010/   # 200
printf '{"question":"H100 SXM的功耗（TDP）"}' | \
  curl -s -X POST http://127.0.0.1:8010/ask -H "Content-Type: application/json" \
       -H "X-Token: 换成内部口令" --data-binary @-
tail -n 1 /var/log/rag/ask.jsonl
```

预期：health 返回 341 块；网页 200；提问返回 `"mode": "llm"`、`"refused": false`、答案为 700W；审计日志落一行含 `ts/question/refused/cited_doc/mode/coverage`。**这一步失败就不要往下做**，按第 10 节排查。确认无误后 Ctrl+C 停掉前台进程。

## 6. 交给 systemd 常驻

复制 `deploy/rag.service` 到 `/etc/systemd/system/rag.service`，或直接用：

```bash
sudo cp /opt/rag/deploy/rag.service /etc/systemd/system/rag.service
sudo systemctl daemon-reload
sudo systemctl enable --now rag
sudo systemctl status rag --no-pager
sudo journalctl -u rag -n 30 --no-pager
```

`Restart=always` 保证崩溃后 5 秒自动拉起；开机自启由 `enable` 保证。验证重启后仍可用：

```bash
sudo systemctl restart rag
curl -s http://127.0.0.1:8010/health
```

## 7. nginx 反代 + HTTPS + 收紧端口

安装 nginx 后用 `deploy/nginx.conf` 作参考（把 `rag.example.com`、证书路径换成你的）：

```bash
sudo cp /opt/rag/deploy/nginx.conf /etc/nginx/conf.d/rag.conf
sudo nginx -t && sudo systemctl reload nginx
```

要点：

- `proxy_pass http://127.0.0.1:8010`，`proxy_read_timeout 120s`（模型可能慢）；`client_max_body_size 64k`（请求体很小）。
- HTTPS 段放开 443 与证书两行，80 段做跳转；内网证书可用公司 CA 签发。
- 想在 nginx 层再加一道门禁，用 `auth_basic` 或 `allow/deny` IP 白名单；应用层已有 `RAG_ACCESS_TOKEN`，两者可叠加。
- 防火墙只放行 80/443：

```bash
sudo ufw allow 80/tcp && sudo ufw allow 443/tcp && sudo ufw deny 8010/tcp
# CentOS/麒麟：
# sudo firewall-cmd --permanent --add-service=http --add-service=https && sudo firewall-cmd --reload
```

因为 `RAG_BIND=127.0.0.1`，8010 本来就只在本机监听，外部扫不到。

## 8. 验收

先跑自检脚本（零依赖，可在服务器或任意能访问域名的机器上跑）：

```bash
python3 /opt/rag/deploy/smoke_test.py --url http://rag.example.com --token 换成内部口令
```

四项检查：health、网页首页、正例（应回答）、范围外题（应拒答），打印 PASS/FAIL 与耗时。

再跑 20 题评估集，**确认迁移没有让效果退化**：

```bash
cd /opt/rag
sudo -u rag bash -c 'set -a; source /etc/rag/rag.env; set +a; exec python3 rag.py eval rag/eval_set.fixed.csv --no-llm --out /tmp/pred_baseline.csv'
sudo -u rag bash -c 'set -a; source /etc/rag/rag.env; set +a; exec python3 rag.py eval rag/eval_set.fixed.csv --out /tmp/pred_llm.csv'
```

把 `score_eval.py` 也拷到服务器（它在 `lab-kit/` 根目录，不在 `rag/` 包里）。**在本机执行**：

```bash
scp score_eval.py 你的账号@服务器IP:/opt/rag/
```

然后在服务器上：

```bash
python3 score_eval.py --eval rag/eval_set.fixed.csv --pred /tmp/pred_baseline.csv
python3 score_eval.py --eval rag/eval_set.fixed.csv --baseline /tmp/pred_baseline.csv --current /tmp/pred_llm.csv
```

**本机迁移前实测基线**（2026-12-25，RAG_THRESHOLD=0.5）：抽取式 `93.3% / 100.0% / 6.7% / 93.3%`；LLM `60.0% / 100.0% / 6.7% / 93.3%`。服务器上数字应一致；不一致说明文档、切块或配置不同。

四维验收：

| 维度 | 判据 |
| --- | --- |
| 效果 | 20 题四指标不低于迁移前基线 |
| 效率 | 从同事机器发起 `/ask` 的耗时与 P95（**服务器上实测后填入**，本机没有压测数据，不编） |
| 使用 | 审计日志有真实提问、覆盖各主题；越权/范围外题被拒答 |
| 合规 | key 只在 `/etc/rag/rag.env`（640，root:rag）、口令已开、日志可追溯、8010 不对外 |

## 9. 日常运维

| 场景 | 操作 |
| --- | --- |
| 更新知识文档 | 覆盖 `/opt/rag/docs/` → `sudo -u rag python3 rag.py ingest rag/docs` → `sudo systemctl restart rag`（索引在启动时载入，没有热更新） |
| 轮换 key / 改口令 | 改 `/etc/rag/rag.env`（保持 root:rag 640）→ `sudo systemctl restart rag`；口令变更后通知同事在网页里重填 |
| 日志轮转 | 把 `deploy/logrotate` 复制到 `/etc/logrotate.d/rag` 管 `/var/log/rag/ask.jsonl`（保留 30 天），journal 由 systemd 自己管 |
| 备份 | 定期备份 `/opt/rag/docs/`、`/opt/rag/build/chunks.jsonl`、`/etc/rag/rag.env`（异地加密） |
| 监控 | 每 1 分钟 `curl -fsS http://127.0.0.1:8010/health`，失败就告警；同时看 `systemctl is-active rag` |
| 回滚 | 保留上一版 `chunks.jsonl`，出问题时覆盖回去并 `restart`，不需要回滚代码 |

## 10. 故障排查

| 现象 | 排查 |
| --- | --- |
| health 不通 | `systemctl status rag`、`journalctl -u rag -n 50`；确认 `chunks.jsonl` 存在、`rag` 用户有读权限 |
| 网页 502 | nginx 起来了但后端没起；看 `nginx -t`、`curl 127.0.0.1:8010/health` |
| 401「口令不对」 | `RAG_ACCESS_TOKEN` 与网页里填的不一致；`systemctl show rag -p Environment` 看不到 EnvironmentFile 内容，直接核对 `/etc/rag/rag.env` |
| `HTTP 401 令牌已过期或验证不正确` | key 错或已轮换（这是模型厂商返回的 401，与网页口令的 401 不同） |
| `HTTP 404` / `429` | 404 多为 `LLM_BASE_URL`/模型名写错；429 是免费模型限流，降低并发并加重试 |
| 审计日志不写 | `/var/log/rag` 属主是 `rag`、磁盘可写；`RAG_LOG_FILE` 路径正确 |
| 效果比基线差 | 先跑 `--no-llm` 看是不是检索问题；再看 `RAG_TOP_K`、阈值、prompt 是否被改过 |
| 中文乱码 | 文档/CSV 用 UTF-8 或 GBK 都能读；若整页乱码检查 nginx 是否返回了 `text/html; charset=utf-8` |

## 附录 A：Windows Server

1. 装 Python 3.12，把 `rag/` 放到 `C:\rag`。
2. 用 [nssm](https://nssm.cc/) 注册服务：`nssm install RAGService "C:\Python312\python.exe" "C:\rag\rag.py serve 8010"`，在 nssm 的 Environment 页填第 4 节那些变量（或用系统环境变量），`nssm start RAGService`。
3. IIS 装 ARR 做反向代理，或直接用附录 B 的最小版。
4. 防火墙入站放行 8010（或只放行 80/443）。

## 附录 B：不装 nginx 的最小版

适合 5 人以内、可信内网、没有域名：把 `RAG_BIND` 改成 `0.0.0.0`、删掉 `RAG_LOG_FILE` 之外的复杂项，防火墙只放行 8010，同事访问 `http://服务器IP:8010`。**必须有 `RAG_ACCESS_TOKEN`**，且没有 HTTPS，口令在 HTTP 明文传输，仅限内网试用。
