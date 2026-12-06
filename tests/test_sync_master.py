from datetime import date, timedelta
import pytest
from scripts.sync_master import HEADER, plan, serial

D = date(2026, 12, 5)
REC = {"date": D, "paid_amount": 1000.0, "purchase_count": 2, "visitors": 20, "view_to_cart_rate": 15.0}

def test_new_row_preserves_formula_columns():
    writes = plan([HEADER, ["", "", "", "=ARRAYFORMULA(...)"]], [REC], D, D, 400)
    result = {w["range"]: w["values"][0][0] for w in writes}
    assert result["DAILY_KPI!A2"] == serial(D)
    assert result["DAILY_KPI!P2"] == 0.15
    assert "DAILY_KPI!C2" not in result
    assert "DAILY_KPI!D2" not in result
    assert "DAILY_KPI!J2" not in result

def test_preserves_manual_values_and_is_idempotent():
    row = [serial(D), 1000, 100, "=ARRAYFORMULA(...)", 2, 20, "", "", "", 99, 300, "", "", "", "", 0.15, "manual note"]
    assert plan([HEADER, row], [REC], D, D, 400) == []

def test_missing_days_fail_closed():
    with pytest.raises(ValueError, match="coverage"):
        plan([HEADER], [REC], D-timedelta(days=1), D, 400)

def test_zero_is_valid_but_null_is_not():
    zero = dict(REC, paid_amount=0, purchase_count=0, visitors=0)
    assert plan([HEADER], [zero], D, D, 400)
    with pytest.raises(ValueError, match="Missing required"):
        plan([HEADER], [dict(REC, paid_amount=None)], D, D, 400)

def test_duplicate_date_and_unexpected_formula_fail_closed():
    with pytest.raises(ValueError, match="Duplicate"):
        plan([HEADER, [serial(D)], [serial(D)]], [REC], D, D, 400)
    with pytest.raises(ValueError, match="formula"):
        plan([HEADER, [serial(D), "=SUM(A1:A2)"]], [REC], D, D, 400)
