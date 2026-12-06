"""Publish completed Cafe24 daily KPI rows to the existing MASTER sheet.

Read-only DB; updates only owned input cells, never spill formulas or ads/refunds.
Usage: python -m scripts.sync_master --dry-run
"""
from __future__ import annotations
import argparse
import math
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

HEADER = ["Date", "Gross Sales", "Refunds", "Net Sales", "Orders", "Visitors",
          "CVR", "AOV", "Refund Rate", "Ad Spend", "Meta Revenue", "Meta ROAS",
          "New Buyers", "Repeat Buyers", "Cart→Checkout", "Detail→Cart", "Notes"]
EPOCH = date(1899, 12, 30)
FIRST_DAY = date(2026, 10, 28)
NOTE = "Cafe24 Analytics 실결제·주문·방문 기준 / 환불 별도 미연동"


def serial(day):
    return (day - EPOCH).days


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def plan(rows, records, start, end, capacity):
    if not rows or rows[0] != HEADER:
        raise ValueError("DAILY_KPI header mismatch; no write")
    expected = [(start + timedelta(days=i)) for i in range((end-start).days+1)]
    by_date = {r["date"]: r for r in records}
    if len(by_date) != len(records) or set(by_date) != set(expected):
        raise ValueError("Incomplete Cafe24 date coverage; no write")
    keys = {}
    occupied = set()
    for index, row in enumerate(rows[1:], 2):
        row = row + [""] * (len(HEADER)-len(row))
        if not row[0]:
            if any(row[c] not in ("", None) for c in (1,2,4,5,9,10,12,13,14,15,16)):
                raise ValueError("Undated input row; no write")
            continue
        if not finite(row[0]) or int(row[0]) != row[0]:
            raise ValueError("Date must be a numeric Sheets date; no write")
        d = EPOCH + timedelta(days=int(row[0]))
        if d in keys:
            raise ValueError("Duplicate DAILY_KPI date; no write")
        keys[d] = index
        occupied.add(index)
    if list(keys) != sorted(keys):
        raise ValueError("DAILY_KPI dates are not ascending; no write")
    next_row = max(occupied, default=1) + 1
    writes = []
    def cell(row, col, value):
        writes.append({"range": f"DAILY_KPI!{col}{row}", "values": [[value]]})
    for d in expected:
        rec = by_date[d]
        if not all(finite(rec[k]) and rec[k] >= 0 for k in ("paid_amount","purchase_count","visitors")):
            raise ValueError(f"Missing required Cafe24 metric on {d}; no write")
        if d in keys:
            index = keys[d]
            old = rows[index-1] + [""] * (len(HEADER)-len(rows[index-1]))
        else:
            if keys and d < max(keys):
                raise ValueError("Missing earlier date inside populated sheet; no write")
            index = next_row
            next_row += 1
            if index > capacity:
                raise ValueError("DAILY_KPI grid capacity exceeded; no write")
            old = [""] * len(HEADER)
            cell(index, "A", serial(d))
            keys[d] = index
        rate = rec.get("view_to_cart_rate")
        if finite(rate) and not 0 <= rate <= 100:
            rate = None
        for col, pos, value in (("B",1,rec["paid_amount"]),("E",4,rec["purchase_count"]),
                                ("F",5,rec["visitors"]),("P",15,rate/100 if finite(rate) else None)):
            if isinstance(old[pos], str) and old[pos].startswith("="):
                raise ValueError("Unexpected input formula; no write")
            if value is not None and old[pos] != value:
                cell(index, col, value)
        if not old[16]:
            cell(index, "Q", NOTE)
    return writes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    sheet_id = os.getenv("MASTER_SHEET_ID", "").strip()
    if not sheet_id:
        raise RuntimeError("Set MASTER_SHEET_ID repository variable")
    from sqlalchemy import text
    from misharp.db import engine, qualified_table_name
    from misharp.config import get_settings
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build

    end = datetime.now(ZoneInfo("Asia/Seoul")).date() - timedelta(days=1)
    start = max(FIRST_DAY, end - timedelta(days=89))
    if end < start:
        raise RuntimeError("No closed dates")
    table = qualified_table_name("daily_conditions")
    with engine.connect() as conn:
        result = conn.execute(text(f"""
            SELECT date, paid_amount, purchase_count, visitors,
                   CASE WHEN sources->>'cafe24_products' = 'analytics_api'
                        THEN view_to_cart_rate ELSE NULL END AS view_to_cart_rate
            FROM {table}
            WHERE date BETWEEN :start AND :end
              AND sources->>'cafe24' = 'analytics_api'
            ORDER BY date
        """), {"start": start, "end": end})
        records = [dict(r) for r in result.mappings()]
    credentials = Credentials.from_service_account_info(
        get_settings().google_service_account_info,
        scopes=["https://www.googleapis.com/auth/spreadsheets"],
    )
    api = build("sheets", "v4", credentials=credentials, cache_discovery=False).spreadsheets()
    meta = api.get(spreadsheetId=sheet_id, fields="sheets(properties(title,gridProperties))").execute()
    props = next(s["properties"] for s in meta["sheets"] if s["properties"]["title"] == "DAILY_KPI")
    capacity = props["gridProperties"]["rowCount"]
    values = api.values()
    def read():
        return values.get(spreadsheetId=sheet_id, range=f"DAILY_KPI!A1:Q{capacity}",
                          valueRenderOption="FORMULA", dateTimeRenderOption="SERIAL_NUMBER").execute().get("values", [])
    rows = read()
    writes = plan(rows, records, start, end, capacity)
    print(f"MASTER DAILY_KPI: {start}~{end}; {len(records)} verified days; {len(writes)} cell updates; dry_run={args.dry_run}")
    if args.dry_run or not writes:
        return
    values.batchUpdate(spreadsheetId=sheet_id, body={"valueInputOption":"RAW", "data":writes}).execute()
    if plan(read(), records, start, end, capacity):
        raise RuntimeError("MASTER readback mismatch")
    print("MASTER DAILY_KPI readback verified")


if __name__ == "__main__":
    main()
