from datetime import date
import pytest
from scripts.sync_master_90d import snapshot,plan,HEADER,TITLE,FIELDS
D=date(2026,12,5)
def data(cost=None):
    return dict(product_no=1,name="Test",price=100,cost=cost,**{
        f"{k}{n}": v for n in (7,30,90) for k,v in zip(FIELDS,(2,2,10,3,200))})
def test_snapshot_no_cost_is_not_zero_cost():
    r=snapshot([data(0)],D)[0]
    assert r[19]=="" and r[21]=="" and r[22]==.2 and r[23]==.3
def test_proxy_margin_and_idempotence():
    rows=snapshot([data(50)],D)
    assert rows[0][21]==100
    assert plan([[TITLE],["note"],HEADER]+rows,rows,5000)==[]
def test_duplicate_and_missing_fail():
    with pytest.raises(ValueError,match="duplicate"):
        snapshot([data(),data()],D)
    with pytest.raises(ValueError,match="Missing"):
        snapshot([dict(data(),views7=None)],D)
def test_capacity_and_layout_guard():
    with pytest.raises(ValueError,match="capacity"):
        plan([[TITLE],["note"],HEADER],snapshot([data()],D),3)
    with pytest.raises(ValueError,match="layout"):
        plan([["Wrong"],["note"],HEADER],snapshot([data()],D),5000)

def test_preserve_known_formula_on_refresh():
    old=snapshot([data(50)],D)
    old[0][21]='=IF(OR(T4="",N4="",R4=""),"",R4-N4*T4)'
    new=snapshot([data(60)],D)
    updates=plan([[TITLE],["note"],HEADER]+old,new,5000)
    assert updates
    assert all("!V" not in x["range"] and ":X" not in x["range"] or x["range"].startswith("PRODUCT_90D!W") for x in updates)
    assert plan([[TITLE],["note"],HEADER]+[new[0][:21]+[old[0][21]]+new[0][22:]],new,5000)==[]

def test_unknown_formula_still_blocks():
    rows=snapshot([data(50)],D)
    old=[list(rows[0])]
    old[0][21]="=1"
    with pytest.raises(ValueError,match="Unexpected formula"):
        plan([[TITLE],["note"],HEADER]+old,rows,5000)
