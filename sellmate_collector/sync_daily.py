"""Optional local import into the existing private daily_report schema. Dry run by default."""
import argparse
import os
from datetime import date
from pathlib import Path
from products import normalize
from activity import shipments


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--products',type=Path)
    p.add_argument('--shipments',type=Path)
    p.add_argument('--snapshot-date',type=date.fromisoformat,required=True)
    p.add_argument('--apply',action='store_true')
    a=p.parse_args()
    if not a.products and not a.shipments:
        p.error('Provide at least one export')
    costs=normalize(a.products) if a.products else []
    shipping=shipments(a.shipments) if a.shipments else []
    if any(date.fromisoformat(r['date'])>a.snapshot_date for r in shipping):
        raise ValueError('Shipment date exceeds export snapshot date')
    if any(r['purchase_cost'] is not None and r['purchase_cost']<0 for r in costs):
        raise ValueError('Negative product cost requires review')
    print(f'Validated costs={len(costs)}, shipping days={len(shipping)}; apply={a.apply}')
    if not a.apply:
        return
    import psycopg
    url=os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://',1)
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            if costs:
                cur.executemany('''INSERT INTO daily_report.sellmate_cost_snapshots
                  (snapshot_date,sellmate_product_id,sellmate_product_code,channel_product_code,product_name,purchase_cost)
                  VALUES (%s,%s,%s,%s,'',%s) ON CONFLICT (snapshot_date,sellmate_product_id) DO NOTHING''',
                  [(a.snapshot_date,r['sellmate_product_id'],r['sellmate_product_code'],r['channel_product_code'],r['purchase_cost']) for r in costs])
                print(f'Inserted new costs={cur.rowcount}')
            if shipping:
                cur.executemany('''UPDATE daily_report.daily_conditions SET shipping_count=%s,
                   sources=(coalesce(sources::jsonb,'{}'::jsonb)||jsonb_build_object('shipping_count',%s::text))::json
                   WHERE date=%s AND shipping_count IS NULL''',
                   [(r['parcels'],f'sellmate_csv_{a.snapshot_date:%Y%m%d}',r['date']) for r in shipping])
                print(f'Filled missing shipping days={cur.rowcount}')


if __name__=='__main__':
    main()
