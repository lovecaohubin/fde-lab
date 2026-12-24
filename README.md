# FDE 实操实验脚手架（lab-kit）

配套《FDE 工程师实操练习手册》。全部脚本只用 Python 标准库，无需 pip 安装。
Python 3.11+，工作目录为 lab-kit/。

> 命令写法：本机 Git Bash 里用 `py` 启动 Python（实测 `py --version` → Python 3.12.10）。
> 本机 `python3` 可能落到 Windows 应用商店的空壳、没有任何输出；容器内（Dockerfile、docker exec）仍是 `python3`，不要替换。
> 详见《FDE 实操零基础手把手教程》Step 0-1 与「命令写法」说明段。

## 目录

| 文件 | 对应实验 | 作用 |
| --- | --- | --- |
| make_dirty_tickets.py | B1 | 生成 200 条可复现的脏工单数据到 data/ |
| discovery_template.md | A1 | 一页需求文档填空模板 |
| app.py | C1 / D2 | 零依赖最小问答服务骨架，/health 与 /ask |
| knowledge/*.md | D2 | 3 份示例知识文档；练习时换成自己的 10–30 份真实文档 |
| score_eval.py | D1 / D4 | 评估集模板生成、打分、回归对比 |
| Dockerfile / docker-compose.yml | F1 | 最小容器与健康检查 |
| requirements.txt | C1 进阶 | FastAPI 版依赖清单（骨架不必需） |
| data/ | — | 脚本运行产物，已生成 tickets_dirty.csv 与 eval_set_template.csv |

## 运行顺序（可直接复制）

```
py make_dirty_tickets.py data
py score_eval.py --init data
py score_eval.py --self-test
py app.py --self-test
docker compose up --build
curl http://127.0.0.1:8000/health
curl -X POST http://127.0.0.1:8000/ask -H "Content-Type: application/json" -d "{\"question\":\"退换货时限是几天\"}"
```

## 本机实测结果（2026-12-24，非估算）

- make_dirty_tickets.py：200 行；重复单号 11、缺客户 12、缺处理人 25、金额 N/A 39、body 含 HTML 200；日期格式分布 60/41/50/49。
- score_eval.py --self-test：baseline 关键词命中率 100.0% / 拒答正确率 0.0% / 引用正确率 100.0%；current 75.0% / 100.0% / 100.0%；回归退步题 Q06，拒答修复题 Q04、Q05。
- app.py --self-test：3 份文档；3 问命中（得分 0.429 / 0.429 / 0.833，分别指向 policy.md、billing.md、sla.md），2 问拒答（0.0）。

## 两个已踩过的坑（写进手册正文）

1. 关键词评测直接 `in` 比较会被空格、全半角、大小写坑出假阴性：score_eval.py 的 norm() 做了归一化，修复前 baseline 命中率被误算成 50%。
2. 中文没有空格分词，整句当一个 token 会导致检索永远不命中：app.py 的 tokens() 改用 2-gram。

## 边界说明

- 这是「先跑通链路」的骨架，检索是关键词打分，不含向量与 LLM；不要把它当生产实现。
- Docker 与 FastAPI 进阶版本机未实测运行，手册中已标注；离线演练前先 `pip download -r requirements.txt -d wheels/`。
