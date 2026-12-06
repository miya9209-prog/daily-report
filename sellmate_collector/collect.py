"""Read-only intake for user-exported Sellmate files. No Sellmate API calls."""
import argparse
import csv
import hashlib
import json
import shutil
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import uuid4

DATASETS = ('products', 'options', 'stock', 'movements', 'purchase_orders', 'pending_receipts')
KST = timezone(timedelta(hours=9))


def inspect_file(path):
    if path.suffix.lower() == '.csv':
        for encoding in ('utf-8-sig', 'cp949'):
            try:
                with path.open(encoding=encoding, newline='') as f:
                    rows = csv.reader(f)
                    columns = next(rows, [])
                    count = sum(any(str(x).strip() for x in row) for row in rows)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError('CSV encoding invalid')
    elif path.suffix.lower() == '.xlsx':
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            rows = wb.active.iter_rows(values_only=True)
            columns = [str(x or '').strip() for x in next(rows, [])]
            count = sum(any(x is not None for x in row) for row in rows)
        finally:
            wb.close()
    else:
        raise ValueError('Only CSV and XLSX accepted; convert legacy XLS manually')
    if not columns or not any(columns) or count == 0:
        raise ValueError('Empty or headerless export')
    return {'columns': columns, 'rows': count, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def intake(inbox, archive, now=None):
    now = now or datetime.now(KST)
    run = archive / now.strftime('%Y%m%d') / (now.strftime('%H%M%S') + '-' + uuid4().hex[:8])
    run.mkdir(parents=True)
    manifest = {'timestamp': now.isoformat(), 'datasets': {}, 'status': 'incomplete'}
    for dataset in DATASETS:
        matches = [p for p in inbox.glob(dataset + '.*') if p.is_file() and p.suffix.lower() in ('.csv', '.xlsx')]
        if len(matches) != 1:
            manifest['datasets'][dataset] = {'error': 'Expected one named CSV/XLSX export'}
            continue
        path = matches[0]
        if datetime.fromtimestamp(path.stat().st_mtime, KST).date() != now.date():
            manifest['datasets'][dataset] = {'error': 'Export is not from today'}
            continue
        try:
            target = run / path.name
            shutil.copy2(path, target)
            info = inspect_file(target)
            manifest['datasets'][dataset] = {'file': target.name, **info}
        except Exception as exc:
            manifest['datasets'][dataset] = {'error': type(exc).__name__}
    if all('error' not in x for x in manifest['datasets'].values()):
        manifest['status'] = 'received_unverified'
    (run / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return run, manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--inbox', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    args = parser.parse_args()
    run, result = intake(args.inbox, args.archive)
    print(f"{result['status']}: {run}")
    return 0 if result['status'] == 'received_unverified' else 2


if __name__ == '__main__':
    raise SystemExit(main())
