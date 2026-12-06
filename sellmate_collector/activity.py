"""Normalize movement reports and aggregate shipments without customer data."""
import argparse
import csv
import json
from collections import Counter
from datetime import date
from pathlib import Path
from products import read_csv


def integer(value):
    return int(value.strip().replace(',', '') or '0')


def movements(path, product_path):
    headers, rows = read_csv(path)
    required = {'일련번호','입출고일자','바코드번호','상품코드','옵션코드','옵션내용','입고수량','출고수량','재고작업구분','옵션등록상태','원가'}
    if not required.issubset(headers) or not rows:
        raise ValueError('Invalid movement export')
    _, products = read_csv(product_path)
    counts = Counter(p['상품코드'].strip() for p in products)
    mapping = {p['상품코드'].strip(): p['상품일련번호'].strip() for p in products if p['상품코드'].strip() and counts[p['상품코드'].strip()]==1}
    ids = Counter(r['일련번호'].strip() for r in rows)
    if '' in ids or any(n != 1 for n in ids.values()):
        raise ValueError('Missing/duplicate movement IDs')
    output=[]
    for r in rows:
        code=r['상품코드'].strip()
        output.append({'movement_id':r['일련번호'].strip(),'date':date.fromisoformat(r['입출고일자'].strip()).isoformat(),
                       'sellmate_product_id':mapping.get(code,''),'product_code':code,'barcode':r['바코드번호'].strip(),
                       'option_code':r['옵션코드'].strip(),'option_name':r['옵션내용'].strip(),
                       'qty_in':integer(r['입고수량']),'qty_out':integer(r['출고수량']),
                       'unit_cost':integer(r['원가']),'movement_type':r['재고작업구분'].strip(),
                       'option_status':r['옵션등록상태'].strip()})
    return output


def shipments(path):
    with Path(path).open(encoding='cp949',newline='') as f:
        title=next(csv.reader(f),[])
        if len(title)!=1 or not title[0].startswith('●일자별배송리스트'):
            raise ValueError('Unexpected shipment report title')
        reader=csv.DictReader(f)
        if not {'송장번호','발송일자','총 상품수량','구분'}.issubset(reader.fieldnames or []):
            raise ValueError('Unexpected shipment headers')
        seen=set(); totals={}
        for r in reader:
            day=date.fromisoformat(r['발송일자'].strip()[:10]).isoformat()
            invoice=r['송장번호'].strip()
            if not invoice or invoice in seen:
                raise ValueError('Missing/duplicate shipment invoice; review export')
            seen.add(invoice)
            t=totals.setdefault(day,{'date':day,'parcels':0,'items':0,'partial_parcels':0})
            t['parcels']+=1; t['items']+=integer(r['총 상품수량']); t['partial_parcels']+=int(r['구분'].strip()=='부분')
    return [totals[k] for k in sorted(totals)]


def write(path, rows):
    if not rows:
        raise ValueError('No output rows')
    with path.open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)


def main():
    p=argparse.ArgumentParser(); p.add_argument('--products',type=Path,required=True); p.add_argument('--movements',type=Path,required=True); p.add_argument('--shipments',type=Path,required=True); p.add_argument('--output',type=Path,required=True); a=p.parse_args()
    m=movements(a.movements,a.products); s=shipments(a.shipments)
    a.output.mkdir(parents=True,exist_ok=False)
    write(a.output/'movements.csv',m); write(a.output/'shipping_daily.csv',s)
    print(json.dumps({'movements':len(m),'matched_movements':sum(bool(r['sellmate_product_id']) for r in m),'barcodes':len({r['barcode'] for r in m}),'qty_in':sum(r['qty_in'] for r in m),'qty_out':sum(r['qty_out'] for r in m),'parcels':sum(r['parcels'] for r in s),'items':sum(r['items'] for r in s)}))


if __name__=='__main__':
    main()
