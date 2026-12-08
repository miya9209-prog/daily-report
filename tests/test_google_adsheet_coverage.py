from datetime import date
from misharp.connectors.google_adsheet import channel_daily_costs, assess_channel_coverage

D = date(2026, 12, 7)

def test_blank_channel_not_zero():
    rows = [["일자", "광고비"], ["2026-12-06", 46464], ["2026-12-07", " "]]
    assert D not in channel_daily_costs(rows)

def test_partial_positive_total_not_confirmed():
    r = assess_channel_coverage(D, 341333, {"메타": {D: 341333}, "N파워링크": {}, "N쇼핑검색_자사몰": {}})
    assert r["status"] == "partial_unverified"
    assert r["confirmed_total"] == 341333
    assert r["missing"] == ["N쇼핑검색_자사몰", "N파워링크"]

def test_complete_channels_reconcile():
    r = assess_channel_coverage(D, 380000, {"메타": {D: 340000}, "N파워링크": {D: 40000}})
    assert r["status"] == "complete"

def test_mismatched_total_or_unverified_zero():
    assert assess_channel_coverage(D, 340000, {"메타": {D: 340000}, "N파워링크": {D: 0}})["status"] == "partial_unverified"
    assert assess_channel_coverage(D, 1, {"메타": {D: 2}, "N파워링크": {D: 3}})["status"] == "partial_unverified"
