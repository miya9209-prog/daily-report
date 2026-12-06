"""Read-only Cafe24 claims/refunds. Export aggregate metrics, never customer/order IDs.
30-day closed order-date cohort; completed statuses per Cafe24 Admin docs.
Refunds use actual completed refund_date, separately from the order cohort.
"""
from __future__ import annotations
import argparse
import os
import re
from collections import Counter,defaultdict
from datetime import datetime,timedelta
from decimal import Decimal,InvalidOperation
from zoneinfo import ZoneInfo
from scripts.sync_master import serial
from scripts.sync_master_90d import same

CLAIMS="CLAIMS_30D"
REFUNDS="REFUND_DAILY"
CLAIM_TITLE="최근 30일 결제 확인 주문상품별 취소·반품"
REFUND_TITLE="환불 완료일별 실제 환불액"
CLAIM_HEADER=["Date","SKU","Product","결제 확인 주문상품 건수","취소완료 건수","반품완료 건수","취소·반품 중복","취소+반품률","진행중 클레임 건수","주요 사유 코드"]
REFUND_HEADER=["Date","실제 환불액","환불완료 건수","통화"]
C_DONE={"C40","C41","C42","C43"}
R_DONE={"R40","R41","R42","R43"}
C_PENDING={"C00","C10","C34","C35","C36"}
R_PENDING={"R00","R10","R12","R13","R20","R30","R31","R34","R35","R36"}
UNPAID={"N00","C47","C48","C49"}
KNOWN_OTHER={"C11","R11","E00","E10","E11","E12","E13","E20","E30","E31","E32","E33","E34","E35","E36","E40","E41","E50","E51","N01","N02","N03","N10","N20","N21","N22","N30","N40","N50"}

def local_day(value):
    if not value:
        raise ValueError('Missing source date')
    dt=datetime.fromisoformat(str(value).replace('Z','+00:00'))
    if dt.tzinfo is not None:
        dt=dt.astimezone(ZoneInfo('Asia/Seoul'))
    return dt.date()

def order_pages(client,shop,day):
    seen=set()
    for offset in range(0,5001,100):
        raw=client.get("/orders",{"shop_no":shop,"start_date":day.isoformat(),"end_date":day.isoformat(),"date_type":"order_date","embed":"items","limit":100,"offset":offset})
        batch=raw.get("orders") if isinstance(raw,dict) else None
        if not isinstance(batch,list):
            raise ValueError("Unexpected orders response")
        for order in batch:
            if local_day(order.get('order_date'))!=day:
                raise ValueError('Order date outside requested cohort')
            key=order.get("order_id")
            if not key or key in seen:
                raise ValueError("Duplicate or missing order key")
            seen.add(key)
            yield order
        if len(batch)<100:
            return
    raise ValueError("Order pagination cap exceeded")

def claims_for_orders(orders):
    # One record per unique paid order / product pair; not quantity or refund money.
    stats=defaultdict(lambda:{"total":0,"cancel":0,"return":0,"both":0,"pending":0,"reasons":Counter(),"name":""})
    for o in orders:
        items=o.get("items")
        if not isinstance(items,list) or not items:
            raise ValueError("Embedded order items missing")
        paid=o.get("paid")
        if paid not in ("T","F","M"):
            raise ValueError("Unknown payment flag")
        if paid=="M" or (paid!="T" and not o.get("payment_date")):
            continue
        pairs={}
        codes=set()
        for i in items:
            code=i.get("order_item_code")
            if not code or code in codes:
                raise ValueError("Missing or duplicate order item")
            codes.add(code)
            status=i.get("order_status")
            if status in UNPAID or i.get("gift")=="T":
                continue
            if status not in C_DONE|R_DONE|C_PENDING|R_PENDING|KNOWN_OTHER:
                raise ValueError("Unmapped order item status")
            sku=str(i.get("product_no") or "")
            if not sku.isdigit() or int(sku)<=0:
                continue
            p=pairs.setdefault(sku,{"c":False,"r":False,"p":False,"reason":set(),"name":""})
            p["name"]=i.get("product_name") or p["name"]
            p["c"]|=status in C_DONE
            p["r"]|=status in R_DONE
            p["p"]|=status in C_PENDING|R_PENDING
            reason=i.get("claim_reason_type")
            if status in C_DONE|R_DONE and isinstance(reason,str) and re.fullmatch(r"[A-Z][0-9]?",reason):
                p["reason"].add(reason)
        for sku,p in pairs.items():
            s=stats[sku]
            s["total"]+=1
            s["cancel"]+=int(p["c"])
            s["return"]+=int(p["r"])
            s["both"]+=int(p["c"] and p["r"])
            s["pending"]+=int(p["p"])
            s["reasons"].update(p["reason"])
            s["name"]=p["name"] or s["name"]
    return stats

def claim_snapshot(stats,end):
    out=[]
    for sku,s in sorted(stats.items(),key=lambda kv:int(kv[0])):
        total=s["total"]
        union=s["cancel"]+s["return"]-s["both"]
        if not 0<=union<=total or total<=0:
            raise ValueError("Invalid claim denominator")
        reason=sorted(s["reasons"].items(),key=lambda kv:(-kv[1],kv[0]))
        out.append([serial(end),sku,s["name"],total,s["cancel"],s["return"],s["both"],union/total,s["pending"],reason[0][0] if reason else ""])
    return out

def refunds_for_day(client,shop,day):
    total=Decimal("0")
    seen=set()
    for offset in range(0,15001,100):
        raw=client.get("/refunds",{"shop_no":shop,"start_date":day.isoformat()+"T00:00:00+09:00","end_date":day.isoformat()+"T23:59:59+09:00","date_type":"refund_date","refund_status":"T","limit":100,"offset":offset})
        batch=raw if isinstance(raw,list) else raw.get("refunds") if isinstance(raw,dict) else None
        if not isinstance(batch,list):
            raise ValueError("Unexpected refunds response")
        for r in batch:
            key=r.get("refund_code")
            if not key or key in seen:
                raise ValueError("Missing or duplicate refund key")
            seen.add(key)
            if r.get("status")!="T" or r.get("currency")!="KRW" or local_day(r.get("refund_date"))!=day:
                raise ValueError("Refund date, currency or status mismatch")
            try:
                amount=Decimal(str(r.get("actual_refund_amount")))
            except InvalidOperation:
                raise ValueError("Missing actual refund amount") from None
            if not amount.is_finite() or amount<0:
                raise ValueError("Invalid actual refund amount")
            total+=amount
        if len(batch)<100:
            return [serial(day),float(total),len(seen),"KRW"]
    raise ValueError("Refund pagination cap exceeded")

def plan(tab,title,header,existing,new,capacity):
    width=len(header)
    if len(existing)<3 or not existing[0] or existing[0][0]!=title or existing[2]!=header:
        raise ValueError("Managed sheet layout mismatch")
    if len(new)+3>capacity:
        raise ValueError("Managed sheet capacity exceeded")
    old=[(r+[""]*width)[:width] for r in existing[3:]]
    if any(isinstance(v,str) and v.startswith("=") for r in old for v in r):
        raise ValueError("Unexpected formula in managed snapshot")
    if any(len(r)!=width for r in new):
        raise ValueError("Snapshot width mismatch")
    n=max(len(old),len(new))
    prev=old+[[""]*width for _ in range(n-len(old))]
    target=new+[[""]*width for _ in range(n-len(new))]
    if all(all(same(a,b) for a,b in zip(x,y)) for x,y in zip(prev,target)):
        return []
    return [{"range":f"{tab}!A{4+i}:{chr(64+width)}{3+i+len(target[i:i+300])}","values":target[i:i+300]}
            for i in range(0,n,300)]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--dry-run",action="store_true")
    args=parser.parse_args()
    sheet_id=os.getenv("MASTER_SHEET_ID","").strip()
    if not sheet_id:
        raise RuntimeError("MASTER_SHEET_ID missing")
    from misharp.config import get_settings
    from misharp.connectors.cafe24_admin import Cafe24AdminClient
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build
    cfg=get_settings()
    end=datetime.now(ZoneInfo("Asia/Seoul")).date()-timedelta(days=1)
    days=[end-timedelta(days=i) for i in reversed(range(30))]
    client=Cafe24AdminClient()
    claims=claim_snapshot(claims_for_orders(o for d in days for o in order_pages(client,cfg.cafe24_shop_no,d)),end)
    # Empty claims must be investigated, never replace a previous paid cohort.
    if not claims:
        raise RuntimeError("No verified paid product cohort")
    refund=[refunds_for_day(client,cfg.cafe24_shop_no,d) for d in days]
    creds=Credentials.from_service_account_info(cfg.google_service_account_info,scopes=["https://www.googleapis.com/auth/spreadsheets"])
    api=build("sheets","v4",credentials=creds,cache_discovery=False).spreadsheets()
    meta=api.get(spreadsheetId=sheet_id,fields="sheets(properties(title,gridProperties))").execute()
    caps={s["properties"]["title"]:s["properties"]["gridProperties"]["rowCount"] for s in meta["sheets"]}
    val=api.values()
    def read(tab,header):
        return val.get(spreadsheetId=sheet_id,range=f"{tab}!A1:{chr(64+len(header))}{caps[tab]}",valueRenderOption="FORMULA",dateTimeRenderOption="SERIAL_NUMBER").execute().get("values",[])
    targets=[(CLAIMS,CLAIM_TITLE,CLAIM_HEADER,claims),(REFUNDS,REFUND_TITLE,REFUND_HEADER,refund)]
    changes=[]
    for tab,title,header,rows in targets:
        changes+=plan(tab,title,header,read(tab,header),rows,caps[tab])
    print("CLAIMS_30D and REFUND_DAILY source validated; dry_run",args.dry_run,"requires_update",bool(changes))
    if args.dry_run or not changes:
        return
    val.batchUpdate(spreadsheetId=sheet_id,body={"valueInputOption":"RAW","data":changes}).execute()
    for tab,title,header,rows in targets:
        if plan(tab,title,header,read(tab,header),rows,caps[tab]):
            raise RuntimeError("Claims or refund readback mismatch")
    print("CLAIMS_30D and REFUND_DAILY readback verified")

if __name__=="__main__":
    main()
