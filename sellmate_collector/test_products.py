import csv
import tempfile
import unittest
from pathlib import Path
from products import FIELDS, normalize


class ProductTest(unittest.TestCase):
    def test_matching_and_conflict(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'p.csv'; c=Path(d)/'c.csv'
            with p.open('w',encoding='cp949',newline='') as f:
                w=csv.DictWriter(f,fieldnames=list(FIELDS)); w.writeheader()
                w.writerow({'상품일련번호':'1','상품코드':'10','판매처상품코드':'P000AAAA','상품명':'테스트','원가':'1000','대표판매가':'2000'})
                w.writerow({'상품일련번호':'2','상품코드':'20','판매처상품코드':'P000AAAA','원가':'1000','대표판매가':'2000'})
                w.writerow({'상품일련번호':'3','상품코드':'20','원가':'1000','대표판매가':'2000'})
            c.write_text('product_no,product_code\n10,P000AAAA\n20,P000BBBB\n',encoding='utf-8')
            rows=normalize(p,c)
            self.assertEqual([r['match_status'] for r in rows],['channel_code_match','conflict','number_candidate_review'])
            self.assertEqual([r['cafe24_product_no'] for r in rows],['10','',''])
            self.assertEqual(rows[0]['purchase_cost'],1000)
