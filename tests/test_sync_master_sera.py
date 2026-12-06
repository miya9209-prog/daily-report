from datetime import date, timedelta
import pytest
from scripts.sync_master import serial
from scripts.sync_master_sera import HEADER, LABELS, NOTE, plan
D = date(2026,12,6)
REPORT = {"report_date":"2026-12-06","report_name":"SERA_report_20261206.xlsx"}
REC = {"product_no":"123.0","product_name":"Example","views":100,"orders":5,"qty":6,"revenue":300000,"opv":5.0,"espv":None,"click_value":None}
EMPTY = [[LABELS[0],"미수집"],[LABELS[1]],[LABELS[2]],[LABELS[3],NOTE],HEADER]

def test_empty_source_not_zero():
    assert plan(EMPTY,None,[],D,5000)==[]

def test_import_keeps_source_metrics_and_missing_values():
    changes=plan(EMPTY,REPORT,[REC],D,5000)
    assert changes[0]["values"][0]==["오늘/전일 보고서"]
    assert changes[1]["values"]==[[serial(D),"123","Example",100,5,6,300000,5.0,"",""]]
    readback=[ [LABELS[i], changes[0]["values"][i][0]] for i in range(4) ]+[HEADER]+changes[1]["values"]
    assert plan(readback,REPORT,[REC],D,5000)==[]

def test_old_report_explicitly_stale():
    assert plan(EMPTY,REPORT,[REC],D+timedelta(days=2),5000)[0]["values"][0]==["과거 보고서"]

def test_duplicate_and_invalid_id_do_not_sum():
    changes=plan(EMPTY,REPORT,[REC,dict(REC,orders=99),dict(REC,product_no="0")],D,5000)
    assert len(changes[1]["values"])==1
    assert changes[1]["values"][0][4]==5
    assert "미매칭 1행 제외" in changes[0]["values"][3][0]
    assert "중복 1행" in changes[0]["values"][3][0]

def test_no_source_preserves_prior_report():
    data=EMPTY+[[serial(D),"123","Example",100]]
    assert plan(data,None,[],D,5000)==[{"range":"SERA_SNAPSHOT!B1","values":[["원천 누락 / 이전 자료 보존"]]}]

def test_guard_invalid_metric_or_future_date():
    with pytest.raises(ValueError,match="Invalid SERA metric"):
        plan(EMPTY,REPORT,[dict(REC,views=-1)],D,5000)
    with pytest.raises(ValueError,match="Future"):
        plan(EMPTY,REPORT,[REC],D-timedelta(days=1),5000)
