from datetime import date,timedelta
import pytest
from scripts.sync_master import serial
from scripts.sync_master_products import HEADER,plan
D=date(2026,12,5)
R={"product_no":123,"product_name":"Test","views":100,"carts":10,"orders":2,"revenue":80000,"sold_qty":3}
def test_first_snapshot():
    writes=plan([HEADER], [R], D, 2000)
    assert {w["range"]:w["values"][0][0] for w in writes}=={
        "PRODUCT_7D!A2":serial(D),"PRODUCT_7D!B2":"123","PRODUCT_7D!C2":"Test",
        "PRODUCT_7D!E2":100,"PRODUCT_7D!F2":10,"PRODUCT_7D!G2":2,"PRODUCT_7D!H2":80000,"PRODUCT_7D!T2":3}
def test_idempotence_and_preserve_category():
    row=[serial(D),"123","Test","category",100,10,2,80000]+[""]*11+[3]
    assert plan([HEADER,row],[R],D,2000)==[]
def test_stable_rows_and_inactive_product():
    row=[serial(D),"123","Test","category",100,10,2,80000]+[""]*11+[3]
    writes=plan([HEADER,row],[dict(R,product_no=124)],D+timedelta(days=1),2000)
    updates={w["range"]:w["values"][0][0] for w in writes}
    assert updates["PRODUCT_7D!A2"]==""
    assert updates["PRODUCT_7D!B3"]=="124"
    assert "PRODUCT_7D!B2" not in updates
    assert "PRODUCT_7D!D2" not in updates
def test_stale_manual_input_blocks():
    row=[serial(D),"123","Test","category",100,10,2,80000,"","","",5]
    with pytest.raises(ValueError,match="Date-sensitive"):
        plan([HEADER,row],[R],D+timedelta(days=1),2000)
def test_capacity_and_empty_guard():
    with pytest.raises(ValueError,match="capacity"):
        plan([HEADER],[R],D,1)
    with pytest.raises(ValueError,match="No source"):
        plan([HEADER],[],D,2000)

def test_archived_stale_input_cleared_without_losing_other_manual_fields():
    from scripts.sync_master_products import stale_inputs
    row=[serial(D),"123","Test","category",100,10,2,80000,"","","",5]
    end=D+timedelta(days=1)
    assert stale_inputs([HEADER,row],end)==[(2,11,serial(D),"123",5)]
    writes=plan([HEADER,row],[R],end,2000,archived=True)
    updates={w["range"]:w["values"][0][0] for w in writes}
    assert updates["PRODUCT_7D!L2"]==""
    assert updates["PRODUCT_7D!A2"]==serial(end)
    assert "PRODUCT_7D!D2" not in updates

def test_stale_formula_still_blocks():
    row=[serial(D),"123","Test","category",100,10,2,80000,"","","","=1"]
    with pytest.raises(ValueError,match="formula"):
        plan([HEADER,row],[R],D+timedelta(days=1),2000,archived=True)
