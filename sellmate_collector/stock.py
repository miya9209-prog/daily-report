"""Validate and aggregate a Sellmate stock-list export without inventing option codes."""
import argparse
import json
import os
from datetime import date
from collections import Counter
from pathlib import Path
from products import read_csv


def aggregate(stock_file, product_file):
    _, products = read_csv(product_file)
    headers, stock = read_csv(stock_file)
    needed={'상품명','공급처','옵션명','현재재고','가용재고','미발송주문수','재고금액'}
    if not needed.issubset(headers) or not stock:
        raise ValueError('Unexpected stock-list schema')
    keys=Counter((p['상품명'].strip(),p['공급처'].strip()) for p in products)
    by_key={(p['상품명'].strip(),p['공급처'].strip()):p['상품일련번호'].strip() for p in products if keys[(p['상품명'].strip(),p['공급처'].strip())]==1}
    result={}; seen=set()
    for s in stock:
        key=(s['상품명'].strip(),s['공급처'].strip())
        if not by_key.get(key):
            raise ValueError('Missing or ambiguous product match')
        pid=by_key[key]; identity=(pid,s['옵션명'].strip())
        if identity in seen:
            raise ValueError('Duplicate stock option row')
        seen.add(identity)
        qty,available,pending,value=[int(s[k].strip().replace(',','')) for k in ('현재재고','가용재고','미발송주문수','재고금액')]
        if min(qty,pending,value)<0 or qty-pending!=available:
            raise ValueError('Stock arithmetic failed')
        a=result.setdefault(pid,[pid,0,0,0,0,0])
        for i,v in enumerate((qty,available,pending,value,1),1):a[i]+=v
    return list(result.values())


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--stock',type=Path,required=True);p.add_argument('--products',type=Path,required=True);p.add_argument('--summary',action='store_true');p.add_argument('--snapshot-date',type=date.fromisoformat);p.add_argument('--apply',action='store_true');a=p.parse_args()
    rows=aggregate(a.stock,a.products)
    print(json.dumps({'products':len(rows),'qty':sum(r[1] for r in rows),'available':sum(r[2] for r in rows),'pending':sum(r[3] for r in rows),'value':sum(r[4] for r in rows),'option_rows':sum(r[5] for r in rows)}))
    if a.apply:
        if not a.snapshot_date:p.error('--snapshot-date required for writes')
        import psycopg
        url=os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://',1)
        with psycopg.connect(url) as conn:
            with conn.cursor() as cur:
                cur.executemany('''INSERT INTO daily_report.sellmate_stock_snapshots
                  (snapshot_date,sellmate_product_id,stock_qty,available_qty,pending_qty,stock_value,option_count)
                  VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (snapshot_date,sellmate_product_id) DO NOTHING''',
                  [(a.snapshot_date,*r) for r in rows])
                print(f'Inserted stock rows: {cur.rowcount}')
