"""Refresh the current Cafe24 seven-day product snapshot in MASTER.
Keep stable product-number rows; never move manual inputs or write formulas.
Block stale date-sensitive enrichments rather than treating them as current.
"""
from __future__ import annotations
import argparse
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from scripts.sync_master import serial, finite

HEADER = ["Date","SKU","Product","Category","Detail Views","Cart Adds","Orders","Revenue","OpV","Cart Rate","AOV","Stock","Ad Exposure","7D Ad Spend","7D Ad Revenue","ROAS","Cancel+Return","New Product","Candidate Flag","7D Sold Qty"]
OWNED = {0:"A",1:"B",2:"C",4:"E",5:"F",6:"G",7:"H",19:"T"}
TIME_SENSITIVE = (11,12,13,14,16,17)
TAB = "PRODUCT_7D"

def key(value):
    s = str(value)
    if not s.isdigit() or int(s) <= 0:
        raise ValueError("Invalid product number; no write")
    return str(int(s))

def plan(rows, records, end, capacity):
    if not rows or rows[0] != HEADER:
        raise ValueError("PRODUCT_7D header mismatch; no write")
    if not records:
        raise ValueError("No source product rows; no write")
    current = {}
    for r in records:
        k = key(r["product_no"])
        if k in current or not all(finite(r[c]) and r[c] >= 0 for c in ("views","carts","orders","revenue","sold_qty")):
            raise ValueError("Invalid or duplicate source product; no write")
        current[k] = r
    existing = {}
    last = 1
    for i, values in enumerate(rows[1:], 2):
        row = values + [""] * (len(HEADER)-len(values))
        if not row[1]:
            if any(row[c] not in ("",None) for c in (0,2,3,4,5,6,7,19,*TIME_SENSITIVE)):
                raise ValueError("Unkeyed product input; no write")
            continue
        k = key(row[1])
        if k in existing:
            raise ValueError("Duplicate product in MASTER; no write")
        if any(isinstance(row[c],str) and row[c].startswith("=") for c in OWNED):
            raise ValueError("Unexpected formula in product inputs; no write")
        if row[0] != serial(end) and any(row[c] not in ("",None) for c in TIME_SENSITIVE):
            raise ValueError("Date-sensitive manual product data must be reconciled first; no write")
        existing[k] = (i,row)
        last = i
    updates = []
    def put(index, col, value):
        updates.append({"range":f"{TAB}!{col}{index}","values":[[value]]})
    for k, (i,row) in existing.items():
        if k not in current:
            for c in (0,4,5,6,7,19):
                if row[c] not in ("",None):
                    put(i,OWNED[c],"")
    for k,r in sorted(current.items(),key=lambda item:int(item[0])):
        if k in existing:
            i,row = existing[k]
        else:
            last += 1
            i,row = last,[""]*len(HEADER)
        if i>capacity:
            raise ValueError("PRODUCT_7D grid capacity exceeded; expand before export")
        desired = {0:serial(end),1:k,2:r["product_name"] or "",4:r["views"],5:r["carts"],6:r["orders"],7:r["revenue"],19:r["sold_qty"]}
        for c,v in desired.items():
            if row[c]!=v:
                put(i,OWNED[c],v)
    return updates

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--dry-run",action="store_true")
    args=parser.parse_args()
    sheet_id=os.getenv("MASTER_SHEET_ID","").strip()
    if not sheet_id:
        raise RuntimeError("Set MASTER_SHEET_ID repository variable")
    from sqlalchemy import text
    from misharp.db import engine, qualified_table_name
    from misharp.config import get_settings
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build
    end=datetime.now(ZoneInfo("Asia/Seoul")).date()-timedelta(days=1)
    start=end-timedelta(days=6)
    daily=qualified_table_name("daily_conditions")
    product=qualified_table_name("product_sales_daily")
    params={"start":start,"end":end}
    with engine.connect() as conn:
        days=conn.execute(text(f"""
          SELECT count(*) FROM {daily} WHERE date BETWEEN :start AND :end
          AND sources->>'cafe24_products'='analytics_api'
        """),params).scalar_one()
        if days!=7:
            raise RuntimeError("Incomplete seven-day Cafe24 coverage")
        stats=conn.execute(text(f"""
          SELECT product_no,
          (array_agg(product_name ORDER BY date DESC) FILTER
            (WHERE product_name IS NOT NULL AND product_name<>''))[1] AS product_name,
          sum(product_views) AS views,sum(add_cart_count) AS carts,
          sum(order_count) AS orders,sum(order_amount) AS revenue,sum(sold_qty) AS sold_qty
          FROM {product} WHERE date BETWEEN :start AND :end AND product_no>0
          GROUP BY product_no ORDER BY product_no
        """),params)
        records=[dict(r) for r in stats.mappings()]
    credentials=Credentials.from_service_account_info(
        get_settings().google_service_account_info,
        scopes=["https://www.googleapis.com/auth/spreadsheets"])
    api=build("sheets","v4",credentials=credentials,cache_discovery=False).spreadsheets()
    meta=api.get(spreadsheetId=sheet_id,fields="sheets(properties(title,gridProperties))").execute()
    capacity=next(s["properties"]["gridProperties"]["rowCount"] for s in meta["sheets"] if s["properties"]["title"]==TAB)
    values=api.values()
    def read():
        return values.get(spreadsheetId=sheet_id,range=f"{TAB}!A1:T{capacity}",valueRenderOption="FORMULA",dateTimeRenderOption="SERIAL_NUMBER").execute().get("values",[])
    changes=plan(read(),records,end,capacity)
    print(f"PRODUCT_7D: {start}~{end}; {len(records)} products; {len(changes)} cell updates; dry_run={args.dry_run}")
    if args.dry_run or not changes:
        return
    values.batchUpdate(spreadsheetId=sheet_id,body={"valueInputOption":"RAW","data":changes}).execute()
    if plan(read(),records,end,capacity):
        raise RuntimeError("PRODUCT_7D readback mismatch")
    print("PRODUCT_7D readback verified")

if __name__=="__main__":
    main()
