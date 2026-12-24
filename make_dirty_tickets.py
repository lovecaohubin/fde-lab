#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""实验 B1：生成可复现的脏工单数据（标准库，无需安装依赖）。
用法：py make_dirty_tickets.py [输出目录]   （Git Bash；本机 python3 可能落到商店空壳）
固定随机种子 20261224，保证每人拿到的数据与统计一致。
"""
import csv
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

SEED = 20261224
N = 200
random.seed(SEED)

CATEGORIES = ["退换货", "退货", "退款", "账单", "账号", "物流", "故障", "咨询"]
CHANNELS = ["web", "App", "APP", "电话", "微信小程序", "邮件"]
REGIONS = ["华南", "华东", "华北", "西南"]
STATUSES = ["open", "OPEN", "已关闭", "closed", "处理中", "CLOSED"]
SUBJECTS = {
    "退换货": "商品尺码不符想换货", "退货": "申请退货未收到退款", "退款": "重复扣款要求退回",
    "账单": "发票金额与订单不一致", "账号": "手机号变更后无法登录",
    "物流": "快递显示签收但未收到", "故障": "控制台打开报错 500", "咨询": "企业版报价与私有化部署咨询",
}

def fmt_date(d):
    """故意混用 4 种日期格式。"""
    style = random.randrange(4)
    patterns = ["%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%Y.%m.%d"]
    return d.strftime(patterns[style]), style

def fmt_amount(v):
    """故意混用 4 种金额写法，含 N/A。"""
    style = random.randrange(5)
    if style == 0:
        return f"{v:.2f}"
    if style == 1:
        return f"¥{v:,.2f}"
    if style == 2:
        return f"{v:.2f} 元"
    if style == 3:
        return "N/A"
    return f" {v:.0f} "

def main():
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "tickets_dirty.csv"
    base = datetime(2026, 9, 1)
    rows = []
    stats = {"duplicate_id": 0, "missing_customer": 0, "missing_assignee": 0,
             "amount_na": 0, "html_in_body": 0}
    date_styles = [0, 0, 0, 0]
    for i in range(N):
        cat = random.choice(CATEGORIES)
        d = base + timedelta(days=random.randrange(90))
        body = f"客户反馈：{SUBJECTS[cat]}。<br>请尽快处理，联系电话见备注。"
        if "<br>" in body:
            stats["html_in_body"] += 1
        customer = "" if random.random() < 0.08 else f"客户{random.randrange(1, 60):03d}"
        if not customer:
            stats["missing_customer"] += 1
        assignee = "" if random.random() < 0.12 else random.choice(["张三", "李四", "王五", "赵六"])
        if not assignee:
            stats["missing_assignee"] += 1
        amount = fmt_amount(round(random.uniform(20, 4800), 2))
        if amount.strip() == "N/A":
            stats["amount_na"] += 1
        tid = f"TK{1000 + i}"
        if i > 0 and random.random() < 0.04:
            tid = rows[i - 1]["ticket_id"]  # 重复单号
            stats["duplicate_id"] += 1
        created, style = fmt_date(d)
        date_styles[style] += 1
        rows.append({
            "ticket_id": tid,
            "created_at": created,
            "customer": customer,
            "channel": random.choice(CHANNELS),
            "category": cat,
            "subject": SUBJECTS[cat],
            "body": body,
            "status": random.choice(STATUSES),
            "priority": random.choice(["P1", "P2", "P3", "高", "中", "低"]),
            "assignee": assignee,
            "region": random.choice(REGIONS),
            "amount": amount,
            "phone": f"13{random.randrange(100000000, 999999999)}",
        })
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"输出：{path.resolve()}")
    print(f"行数：{len(rows)}（不含表头）")
    for k, v in stats.items():
        print(f"{k}: {v}")
    print(f"日期格式分布（%Y-%m-%d / %Y/%m/%d / %d-%m-%Y / %Y.%m.%d）: {date_styles}")
    return path

if __name__ == "__main__":
    main()
