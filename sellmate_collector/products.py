"""Normalize verified Sellmate product-list CSV; optionally join a Cafe24 catalog CSV."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path


FIELDS = {'상품일련번호':'sellmate_product_id', '상품코드':'sellmate_product_code',
          '판매처상품코드':'channel_product_code', '상품명':'product_name',
          '사입상품명':'purchase_name', '공급처':'supplier', '원가':'purchase_cost',
          '대표판매가':'sale_price', '등록일자':'registered_at', '품절여부':'sold_out_raw'}


def read_csv(path):
    for encoding in ('utf-8-sig', 'cp949'):
        try:
            with Path(path).open(encoding=encoding, newline='') as f:
                reader = csv.DictReader(f)
                return reader.fieldnames or [], list(reader)
        except UnicodeDecodeError:
            continue
    raise ValueError('Unsupported encoding')


def normalize(path, catalog=None):
    headers, records = read_csv(path)
    if not set(FIELDS).issubset(headers) or not records:
        raise ValueError('Unexpected export schema or empty file')
    ids = Counter(r['상품일련번호'].strip() for r in records)
    if '' in ids or any(n != 1 for n in ids.values()):
        raise ValueError('Missing or duplicate Sellmate product IDs')
    by_number, by_code = {}, {}
    if catalog:
        ch, rows = read_csv(catalog)
        if not {'product_no', 'product_code'}.issubset(ch):
            raise ValueError('Cafe24 catalog requires product_no and product_code')
        for r in rows:
            n,c = r['product_no'].strip(), r['product_code'].strip().upper()
            if not n or not c or n in by_number or c in by_code:
                raise ValueError('Invalid or duplicate Cafe24 catalog key')
            by_number[n] = n
            by_code[c] = n
    out = []
    for raw in records:
        r = {dst: raw[src].strip() for src,dst in FIELDS.items()}
        for k in ('purchase_cost', 'sale_price'):
            r[k] = int(r[k]) if r[k] else None
        r['product_no_candidate'] = r['sellmate_product_code'] if r['sellmate_product_code'].isascii() and r['sellmate_product_code'].isdigit() else ''
        n = by_number.get(r['product_no_candidate'])
        c = by_code.get(r['channel_product_code'].upper())
        if n and c and n != c:
            status, match = 'conflict', ''
        elif c:
            status, match = 'channel_code_match', c
        elif n:
            status, match = 'number_candidate_review', ''
        else:
            status, match = 'unmatched' if catalog else 'catalog_required', ''
        r.update(cafe24_product_no=match, match_status=status)
        out.append(r)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('source', type=Path)
    ap.add_argument('--catalog', type=Path)
    ap.add_argument('--output', type=Path, required=True)
    args = ap.parse_args()
    rows = normalize(args.source, args.catalog)
    # Exclusive creation prevents overwriting any existing file.
    with args.output.open('x', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({'rows':len(rows), 'match_status':Counter(r['match_status'] for r in rows)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
