from datetime import date
import pytest
from scripts.sync_master_claims import claims_for_orders, claim_snapshot, refunds_for_day, order_pages, plan, CLAIMS, CLAIM_TITLE, CLAIM_HEADER
D=date(2026,12,5)
def item(code,status,sku=123,reason="A"):
    return {"order_item_code":code,"order_status":status,"product_no":sku,"product_name":"Test","claim_reason_type":reason}
def order(paid,items,**kw):
    return {"paid":paid,"items":items,**kw}
def test_overlap_is_counted_once_and_unpaid_excluded():
    rows=claim_snapshot(claims_for_orders([
        order("T",[item("x","C40"),item("y","R40"),item("z","N40")]),
        order("F",[item("a","C47")]),
        order("T",[item("b","N40")]),
        order("T",[item("c","R00")])
    ]),D)
    assert rows[0][3:9]==[3,1,1,1,1/3,1]
    assert rows[0][9]=="A"
def test_completed_cancellation_and_prior_payment():
    rows=claim_snapshot(claims_for_orders([order("F",[item("x","C41")],payment_date="2026-12-04T12:00:00+09:00")]),D)
    assert rows[0][3:9]==[1,1,0,0,1,0]
def test_partial_payment_and_unpaid_exclusion():
    assert not claims_for_orders([order("M",[item("x","C40")]),order("F",[item("y","N00")])])
def test_unknown_status_and_duplicate_item_fail():
    with pytest.raises(ValueError,match="Unmapped"):
        claims_for_orders([order("T",[item("x","C99")])])
    with pytest.raises(ValueError,match="duplicate"):
        claims_for_orders([order("T",[item("x","C40"),item("x","R40")])])
def test_refund_sum_and_duplicate_guard():
    class Client:
        def get(self,path,params):
            assert params["date_type"]=="refund_date" and params["refund_status"]=="T"
            return {"refunds":[{"refund_code":"test","status":"T","currency":"KRW","refund_date":"2026-12-05T13:00:00+09:00","actual_refund_amount":"1234.00","buyer_email":"private"}]}
    assert refunds_for_day(Client(),1,D)[1:]==[1234,1,"KRW"]
    class Bad(Client):
        def get(self,path,params):
            r=super().get(path,params)["refunds"][0]
            return [r,r]
    with pytest.raises(ValueError,match="duplicate"):
        refunds_for_day(Bad(),1,D)
def test_empty_refund_day_zero():
    class Client:
        def get(self,*args): return {"refunds":[]}
    assert refunds_for_day(Client(),1,D)[1:]==[0,0,"KRW"]
def test_order_date_check():
    class Client:
        def get(self,*args):
            return {"orders":[{"order_id":"test","order_date":"2026-12-04T15:30:00Z"}]}
    assert len(list(order_pages(Client(),1,D)))==1
def test_snapshot_idempotent():
    r=claim_snapshot(claims_for_orders([order("T",[item("x","C40")])]),D)
    assert plan(CLAIMS,CLAIM_TITLE,CLAIM_HEADER,[[CLAIM_TITLE],["note"],CLAIM_HEADER]+r,r,5000)==[]
