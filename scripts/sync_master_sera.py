"""Publish the latest dated HERO ITEM OS SERA report into a separate MASTER tab.

Source: public.sera_metrics. Never merge with Cafe24 Analytics or infer a
missing metric. Report date is a filename-derived date, not the measurement
window. A blank source produces an explicit missing status, not zeros.
"""
from __future__ import annotations

import argparse
import os
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from scripts.sync_master import finite, serial

TAB = "SERA_SNAPSHOT"
LABELS = ["수집 상태", "보고서 날짜", "보고서 파일", "기준 / 주의"]
HEADER = ["Report Date", "SKU", "Product", "Views", "Orders", "Sold Qty",
          "Revenue", "OpV (source)", "ESpV (source)", "Click Value"]
METRICS = ("views", "orders", "qty", "revenue", "opv", "espv", "click_value")
NOTE = "HERO ITEM OS 보고서 원본 / 집계기간·OpV 단위는 보고서 확인 / Cafe24 공식 통계와 합산 금지"


def normalize_id(value):
    s = str(value or "").strip()
    if not re.fullmatch(r"[0-9]+(?:\.0+)?", s):
        return None
    n = int(s.split(".")[0])
    return str(n) if n > 0 else None


def report_rows(report_date, records):
    result = {}
    invalid = 0
    duplicate = 0
    # Database query is ordered newest id first. Re-imports must not be summed.
    for rec in records:
        sku = normalize_id(rec.get("product_no"))
        if not sku:
            invalid += 1
            continue
        if sku in result:
            duplicate += 1
            continue
        metrics = []
        for field in METRICS:
            value = rec.get(field)
            if value is None:
                metrics.append("")
            elif finite(value) and value >= 0:
                metrics.append(value)
            else:
                raise ValueError("Invalid SERA metric; no write")
        result[sku] = [serial(report_date), sku, rec.get("product_name") or "", *metrics]
    return [result[k] for k in sorted(result, key=int)], invalid, duplicate


def pad(row, width):
    return (row + [""] * width)[:width]


def plan(existing, report, records, today, capacity):
    if len(existing) < 5 or [pad(r, 2)[0] for r in existing[:4]] != LABELS or existing[4] != HEADER:
        raise ValueError("SERA_SNAPSHOT layout mismatch; no write")
    if any(isinstance(v, str) and v.startswith("=")
           for r in existing[:4] for v in r[1:2]) or any(
           isinstance(v, str) and v.startswith("=") for r in existing[5:] for v in r):
        raise ValueError("Unexpected manual formula in managed SERA cells; no write")
    old = [pad(r, len(HEADER)) for r in existing[5:]]
    if not report:
        if any(any(v not in ("", None) for v in r) for r in old):
            status = "원천 누락 / 이전 자료 보존"
            return [] if pad(existing[0], 2)[1] == status else [
                {"range": f"{TAB}!B1", "values": [[status]]}]
        status = "미수집"
        meta = [[status], [""], [""], [NOTE]]
        prev = [[pad(r, 2)[1]] for r in existing[:4]]
        return [] if meta == prev else [{"range": f"{TAB}!B1:B4", "values": meta}]
    report_date = date.fromisoformat(report["report_date"])
    if report_date > today:
        raise ValueError("Future SERA report date; no write")
    new, invalid, duplicate = report_rows(report_date, records)
    if not new:
        raise ValueError("No valid SERA product IDs; no write")
    if len(new) + 5 > capacity:
        raise ValueError("SERA grid capacity exceeded; no write")
    status = "오늘/전일 보고서" if report_date >= today - timedelta(days=1) else "과거 보고서"
    note = f"{NOTE} / 미매칭 {invalid}행 제외 / 중복 {duplicate}행 최신값 사용"
    meta = [[status], [serial(report_date)], [report["report_name"]], [note]]
    prev = [[pad(r, 2)[1]] for r in existing[:4]]
    updates = []
    if meta != prev:
        updates.append({"range": f"{TAB}!B1:B4", "values": meta})
    desired = new + [[""] * len(HEADER) for _ in range(max(0, len(old)-len(new)))]
    # Trim blank trailing old rows when comparing.
    compare = old + [[""] * len(HEADER) for _ in range(max(0, len(desired)-len(old)))]
    if desired != compare:
        updates.append({"range": f"{TAB}!A6:J{5+len(desired)}", "values": desired})
    return updates


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    sheet_id = os.getenv("MASTER_SHEET_ID", "").strip()
    if not sheet_id:
        raise RuntimeError("Set MASTER_SHEET_ID repository variable")
    from sqlalchemy import text
    from misharp.db import engine
    from misharp.config import get_settings
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build

    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    with engine.connect() as conn:
        report = conn.execute(text("""
            SELECT report_date, report_name, max(imported_at) AS last_import
            FROM public.sera_metrics
            WHERE report_date ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
              AND report_date <= :today AND report_name IS NOT NULL
            GROUP BY report_date, report_name
            ORDER BY report_date DESC, last_import DESC NULLS LAST, report_name DESC
            LIMIT 1
        """), {"today": today.isoformat()}).mappings().first()
        records = []
        if report:
            records = [dict(r) for r in conn.execute(text("""
                SELECT product_no,product_name,views,orders,qty,revenue,opv,espv,click_value
                FROM public.sera_metrics
                WHERE report_date=:report_date AND report_name=:report_name
                ORDER BY id DESC
            """), {"report_date": report["report_date"], "report_name": report["report_name"]}).mappings()]
    credentials = Credentials.from_service_account_info(
        get_settings().google_service_account_info,
        scopes=["https://www.googleapis.com/auth/spreadsheets"])
    api = build("sheets", "v4", credentials=credentials, cache_discovery=False).spreadsheets()
    meta = api.get(spreadsheetId=sheet_id, fields="sheets(properties(title,gridProperties))").execute()
    capacity = next(s["properties"]["gridProperties"]["rowCount"] for s in meta["sheets"] if s["properties"]["title"] == TAB)
    values = api.values()
    def read():
        return values.get(spreadsheetId=sheet_id, range=f"{TAB}!A1:J{capacity}",
                          valueRenderOption="FORMULA", dateTimeRenderOption="SERIAL_NUMBER").execute().get("values", [])
    changes = plan(read(), report, records, today, capacity)
    print(f"SERA_SNAPSHOT: dated_report={bool(report)}; source_rows={len(records)}; updates={len(changes)}; dry_run={args.dry_run}")
    if args.dry_run or not changes:
        return
    values.batchUpdate(spreadsheetId=sheet_id, body={"valueInputOption": "RAW", "data": changes}).execute()
    if plan(read(), report, records, today, capacity):
        raise RuntimeError("SERA snapshot readback mismatch")
    print("SERA_SNAPSHOT readback verified")


if __name__ == "__main__":
    main()
