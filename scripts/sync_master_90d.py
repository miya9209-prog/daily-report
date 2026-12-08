"""Managed Cafe24 7/30/90-day snapshot with explicitly estimated margins.
No refund, advertising, logistics or historical COGS assumptions.
"""
from __future__ import annotations
import argparse
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from scripts.sync_master import serial, finite

TAB="PRODUCT_90D"
TITLE="상품별 7·30·90일 통합 성과"
HEADER=["Date","SKU","Product"]+[f"{n}일 {label}" for n in (7,30,90)
    for label in ("판매수량","주문수","조회수","장바구니","상품매출")]+[
    "현재 판매가","현재 공급가","원가 상태","90일 추정 상품마진액","7일 OpV","7일 장바구니율"]
FIELDS=("qty","orders","views","carts","revenue")
WIDTH=len(HEADER)

def amount(v):
    if v is None:
        return ""
    n=float(v)
    if not finite(n) or n<0:
        raise ValueError("Invalid source amount")
    return n

def snapshot(records,end):
    seen=set()
    out=[]
    for r in records:
        sku=str(r["product_no"])
        if not sku.isdigit() or int(sku)<=0 or sku in seen:
            raise ValueError("Invalid or duplicate product")
        seen.add(sku)
        metrics=[amount(r[f"{key}{n}"]) for n in (7,30,90) for key in FIELDS]
        if any(v=="" for v in metrics):
            raise ValueError("Missing source metric")
        price=amount(r["price"])
        cost=amount(r["cost"])
        if cost==0:
            cost=""
        cost_status="공급가 등록" if cost!="" else "공급가 미확인"
        margin=metrics[14]-metrics[10]*cost if cost!="" and metrics[10]>0 else ""
        opv=metrics[1]/metrics[2] if metrics[2]>0 else ""
        cart=metrics[3]/metrics[2] if metrics[2]>0 else ""
        out.append([serial(end),sku,r["name"] or "",*metrics,price,cost,cost_status,margin,opv,cart])
    if not out:
        raise ValueError("Empty product statistics")
    return sorted(out,key=lambda x:int(x[1]))

def same(a,b):
    if isinstance(a,(int,float)) and isinstance(b,(int,float)):
        return abs(a-b)<=1e-9*max(1,abs(a),abs(b))
    return a==b

def plan(existing,new,capacity):
    if len(existing)<3 or not existing[0] or existing[0][0]!=TITLE or existing[2]!=HEADER:
        raise ValueError("PRODUCT_90D layout mismatch")
    if len(new)+3>capacity:
        raise ValueError("PRODUCT_90D capacity exceeded")
    old=[(row+[""]*WIDTH)[:WIDTH] for row in existing[3:]]
    if any(len(row)!=WIDTH for row in new):
        raise ValueError("Snapshot width mismatch")
    count=max(len(old),len(new))
    desired=[list(row) for row in new]+[[""]*WIDTH for _ in range(count-len(new))]
    previous=old+[[""]*WIDTH for _ in range(count-len(old))]
    # The existing user-supplied V formula is row-local and remains valid
    # when product rows refresh. Reject every other unexpected formula.
    protected=set()
    for i,row in enumerate(previous):
        n=i+4
        expected=f'=IF(OR(T{n}="",N{n}="",R{n}=""),"",R{n}-N{n}*T{n})'
        for j,v in enumerate(row):
            if isinstance(v,str) and v.startswith("="):
                if j!=21 or v!=expected:
                    raise ValueError("Unexpected formula in managed product snapshot")
                protected.add(i)
                desired[i][21]=v
    updates=[]
    # Only change the two non-formula column blocks; update literal margins
    # individually, never send a formula cell in a RAW write.
    for i in range(0,count,300):
        j=min(i+300,count)
        for a,b,left,right in ((0,21,"A","U"),(22,24,"W","X")):
            if any(not same(previous[k][l],desired[k][l]) for k in range(i,j) for l in range(a,b)):
                updates.append({"range":f"{TAB}!{left}{4+i}:{right}{3+j}","values":[row[a:b] for row in desired[i:j]]})
        for k in range(i,j):
            if k not in protected and not same(previous[k][21],desired[k][21]):
                updates.append({"range":f"{TAB}!V{k+4}","values":[[desired[k][21]]]})
    return updates

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--dry-run",action="store_true")
    args=p.parse_args()
    sheet_id=os.getenv("MASTER_SHEET_ID","").strip()
    if not sheet_id:
        raise RuntimeError("MASTER_SHEET_ID missing")
    from sqlalchemy import text
    from misharp.db import engine, qualified_table_name
    from misharp.config import get_settings
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build
    end=datetime.now(ZoneInfo("Asia/Seoul")).date()-timedelta(days=1)
    start=end-timedelta(days=89)
    daily=qualified_table_name("daily_conditions")
    product=qualified_table_name("product_sales_daily")
    params={"start":start,"end":end,"d7":end-timedelta(days=6),"d30":end-timedelta(days=29),"fresh":end-timedelta(days=7)}
    cols=("sold_qty","order_count","product_views","add_cart_count","order_amount")
    aggregates=",".join(f"coalesce(sum({col}) filter(where date>=:{bound}),0) as {key}{n}"
        for n,bound in ((7,"d7"),(30,"d30"),(90,"start")) for col,key in zip(cols,FIELDS))
    with engine.connect() as conn:
        days=conn.execute(text(f"SELECT count(*) FROM {daily} WHERE date BETWEEN :start AND :end AND sources->>'cafe24_products'='analytics_api'"),params).scalar_one()
        if days!=90:
            raise RuntimeError("Incomplete 90-day source coverage")
        missing=conn.execute(text(f"SELECT count(*) FROM {product} WHERE date BETWEEN :start AND :end AND product_no>0 AND ("+" OR ".join(c+" IS NULL" for c in cols)+")"),params).scalar_one()
        if missing:
            raise RuntimeError("Missing source product metrics")
        records=[dict(r) for r in conn.execute(text(f"""
          WITH a AS (
            SELECT product_no,
              (array_agg(product_name ORDER BY date DESC) FILTER (WHERE product_name IS NOT NULL AND product_name<>''))[1] AS name,
              {aggregates}
            FROM {product} WHERE date BETWEEN :start AND :end AND product_no>0 GROUP BY product_no
          )
          SELECT a.*, CASE WHEN p.updated_at>=:fresh THEN p.selling_price END AS price,
          CASE WHEN p.updated_at>=:fresh AND p.supply_price>0 THEN p.supply_price END AS cost
          FROM a LEFT JOIN public.products p ON p.product_no=a.product_no::text ORDER BY a.product_no
        """),params).mappings()]
    new=snapshot(records,end)
    credentials=Credentials.from_service_account_info(get_settings().google_service_account_info,
         scopes=["https://www.googleapis.com/auth/spreadsheets"])
    api=build("sheets","v4",credentials=credentials,cache_discovery=False).spreadsheets()
    meta=api.get(spreadsheetId=sheet_id,fields="sheets(properties(title,gridProperties))").execute()
    capacity=next(s["properties"]["gridProperties"]["rowCount"] for s in meta["sheets"] if s["properties"]["title"]==TAB)
    values=api.values()
    def read():
        return values.get(spreadsheetId=sheet_id,range=f"{TAB}!A1:X{capacity}",valueRenderOption="FORMULA",dateTimeRenderOption="SERIAL_NUMBER").execute().get("values",[])
    changes=plan(read(),new,capacity)
    print("PRODUCT_90D verified coverage",days,"dry_run",args.dry_run,"requires_update",bool(changes))
    if args.dry_run or not changes:
        return
    values.batchUpdate(spreadsheetId=sheet_id,body={"valueInputOption":"RAW","data":changes}).execute()
    if plan(read(),new,capacity):
        raise RuntimeError("PRODUCT_90D readback mismatch")
    print("PRODUCT_90D readback verified")

if __name__=="__main__":
    main()
