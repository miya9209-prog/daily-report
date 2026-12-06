"""Refresh shared product catalog using DAILY REPORT's existing OAuth.
Order audit reads only a small completed-date window and logs counts, never
customer identifiers or raw payloads. It does not yet write order or refund data.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

def money(value):
    if value is None or value == "":
        return None
    try:
        v = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("Invalid product amount") from None
    if not v.is_finite() or v < 0:
        raise ValueError("Invalid product amount")
    return float(v)

def timestamp(value):
    if not value:
        return None
    d = datetime.fromisoformat(str(value).replace("Z","+00:00"))
    return d.replace(tzinfo=None)

def normalize(p):
    n = str(p.get("product_no") or "")
    if not n.isdigit() or int(n) <= 0:
        raise ValueError("Invalid product ID")
    name = p.get("product_name")
    if not isinstance(name,str) or not name.strip():
        raise ValueError("Missing product name")
    def flag(k):
        v=p.get(k)
        if v is None or v=="":
            return None
        if v not in ("T","F"):
            raise ValueError("Unexpected product flag")
        return v
    return dict(product_no=n,product_name=name,product_code=p.get("product_code"),
                supplier_name=p.get("supplier_name"),supply_price=money(p.get("supply_price")),
                selling_price=money(p.get("price") if p.get("price") is not None else p.get("selling_price")),
                retail_price=money(p.get("retail_price")),display=flag("display"),selling=flag("selling"),
                image_url=p.get("detail_image") or p.get("list_image"),
                cafe24_created_at=timestamp(p.get("created_date")),cafe24_updated_at=timestamp(p.get("updated_date")))

def collect_catalog(client,shop_no):
    result=[]
    cursor=0
    seen=set()
    for _ in range(2000):
        payload=client.get("/products",{"shop_no":shop_no,"since_product_no":cursor,"limit":100})
        page=payload.get("products")
        if not isinstance(page,list):
            raise ValueError("Unexpected catalog response")
        if not page:
            break
        rows=[normalize(p) for p in page]
        ids=[int(p["product_no"]) for p in rows]
        if len(ids)!=len(set(ids)) or min(ids)<=cursor or seen.intersection(ids):
            raise ValueError("Catalog pagination repeated/out of order")
        seen.update(ids)
        result.extend(rows)
        cursor=max(ids)
        if len(page)<100:
            break
    else:
        raise RuntimeError("Catalog page limit exceeded")
    if not result:
        raise ValueError("Empty catalog; no write")
    return result

def save_catalog(engine,rows):
    from sqlalchemy import text
    # Only source-owned fields; retain MD names, categories, actual stock and
    # older product rows. Missing API fields must not erase existing values.
    cols=("product_no","product_name","product_code","supplier_name","supply_price","selling_price","retail_price","display","selling","image_url","cafe24_created_at","cafe24_updated_at")
    values=",".join(":"+c for c in cols)
    updates=",".join(f"{c}=COALESCE(EXCLUDED.{c},products.{c})" for c in cols if c!="product_no")
    sql=text(f"INSERT INTO public.products ({','.join(cols)},created_at,updated_at) VALUES ({values},timezone('UTC',now()),timezone('UTC',now())) ON CONFLICT(product_no) DO UPDATE SET {updates},updated_at=timezone('UTC',now())")
    with engine.begin() as conn:
        previous=conn.execute(text("SELECT count(*) FROM public.products WHERE product_no IS NOT NULL")).scalar_one()
        if previous and len(rows)<previous*0.8:
            raise ValueError("Catalog unusually small; no write")
        for i in range(0,len(rows),500):
            conn.execute(sql,rows[i:i+500])
    return len(rows)

def audit_orders(client,shop_no,day):
    # Only count response structure. No order identifiers or personal fields
    # are written to logs or storage. Verify item embedding before ingestion.
    from collections import Counter
    statuses=Counter()
    seen=set()
    items=0
    missing=0
    quantity=0
    paid_count=0
    claim_fields=set()
    for offset in range(0,5001,100):
        payload=client.get("/orders",{"shop_no":shop_no,"start_date":day.isoformat(),"end_date":day.isoformat(),"date_type":"order_date","embed":"items","limit":100,"offset":offset})
        rows=payload.get("orders")
        if not isinstance(rows,list):
            raise ValueError("Unexpected orders response")
        for order in rows:
            oid=order.get("order_id")
            if not oid or oid in seen:
                raise ValueError("Missing or repeated order key")
            seen.add(oid)
            if order.get("paid")=="T":
                paid_count+=1
            it=order.get("items")
            if not isinstance(it,list) or not it:
                missing+=1
                continue
            for item in it:
                items+=1
                status=str(item.get("order_status") or "missing")
                if status!="missing" and not (len(status)<=8 and status.isalnum()):
                    status="other"
                statuses[status]+=1
                qty=item.get("quantity")
                if qty is not None:
                    quantity+=int(qty)
                claim_fields.update(k for k in ("claim_quantity","claim_type","order_status","status_code","cancel_date","return_date","refund_date","claim_reason_type") if k in item)
        if len(rows)<100:
            break
    else:
        raise RuntimeError("Order page cap exceeded")
    return dict(day=day.isoformat(),orders=len(seen),paid_orders=paid_count,items=items,quantity=quantity,
                missing_items=missing,statuses=dict(statuses),claim_fields=sorted(claim_fields))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--catalog",action="store_true")
    p.add_argument("--orders-audit",action="store_true")
    p.add_argument("--dry-run",action="store_true")
    args=p.parse_args()
    from misharp.config import get_settings
    from misharp.db import engine
    from misharp.connectors.cafe24_admin import Cafe24AdminClient
    cfg=get_settings()
    client=Cafe24AdminClient()
    if args.orders_audit:
        day=datetime.now(ZoneInfo("Asia/Seoul")).date()-timedelta(days=1)
        for i in range(7):
            audit=audit_orders(client,cfg.cafe24_shop_no,day-timedelta(days=i))
            print("ORDER AUDIT",audit["day"],"items_complete",audit["missing_items"]==0,"has_orders",audit["orders"]>0,"status_codes",sorted(audit["statuses"]),"claim_fields",audit["claim_fields"])
    if args.catalog:
        rows=collect_catalog(client,cfg.cafe24_shop_no)
        print("CATALOG",len(rows),"products", "dry_run",args.dry_run)
        if not args.dry_run:
            print("CATALOG SAVED",save_catalog(engine,rows))

if __name__=="__main__":
    main()
