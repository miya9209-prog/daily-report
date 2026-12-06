from datetime import date
import pytest
from scripts.sync_admin_catalog import normalize, collect_catalog, audit_orders

def item(n):
    return {"product_no":n,"product_name":"Test","price":"12000.00","supply_price":"0","display":"T","selling":"F"}
def test_normalize_preserves_zero_and_missing():
    r=normalize(item(1))
    assert r["selling_price"]==12000 and r["supply_price"]==0
    assert r["retail_price"] is None and "stock_qty" not in r and "category" not in r
def test_pagination_uses_cursor_only():
    class Client:
        def get(self,path,params):
            assert "offset" not in params
            n=params["since_product_no"]
            return {"products":[item(i) for i in range(1,101)] if n==0 else [item(101)]}
    assert len(collect_catalog(Client(),1))==101
def test_repeated_page_fails():
    class Client:
        def get(self,path,params):
            return {"products":[item(i) for i in range(1,101)]}
    with pytest.raises(ValueError,match="pagination"):
        collect_catalog(Client(),1)
def test_order_audit_no_personal_data():
    class Client:
        def get(self,path,params):
            assert params["embed"]=="items"
            return {"orders":[{"order_id":"test","paid":"T","member_id":"private","items":[{"order_status":"N40","quantity":2}]}]}
    r=audit_orders(Client(),1,date(2026,12,5))
    assert r["orders"]==1 and r["items"]==1 and r["quantity"]==2
    assert "private" not in str(r) and "test" not in str(r)
