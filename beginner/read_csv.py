import csv
with open("data/tickets_dirty.csv", encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))
    print("行数", len(rows))
    print("第一行单号", rows[0]["ticket_id"])