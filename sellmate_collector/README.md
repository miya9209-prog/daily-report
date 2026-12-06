# Sellmate 수집기 — 데일리 리포트 데이터 연동

2026-12-06 기준 운영 범위를 상품 원가, 배송 및 현재고로 축소했습니다. 아래 6종 수신 검증은 초기 프로토타입으로 남겨두며, 실제 데일리 리포트에는 `sync_daily.py`를 사용합니다.

```powershell
python sync_daily.py --products products.csv --shipments shipments.csv --snapshot-date 2026-12-06
```

위 명령은 검증만 합니다. 실제 저장은 기존 업무용 `DATABASE_URL`을 안전하게 설정하고 `--apply`를 붙일 때만 수행합니다. 상품 CSV의 CP949 인코딩과 배송 CSV의 제목 행을 지원합니다. 배송은 날짜별 송장 수로만 집계하고 개인정보를 저장하지 않습니다.

- 상품 원가: `daily_report.sellmate_cost_snapshots` (별도 테이블, RLS 활성화, 공개 접근 금지)
- 검증된 원가: `daily_report.sellmate_verified_product_costs` (정확한 판매처 상품코드 일치 및 상품번호 충돌 제외)
- 배송: `daily_report.daily_conditions.shipping_count`의 NULL만 보완, 기존 기록 유지
- 현재고: 실제 스냅샷 확보 전 미연동. 입출고 합계를 현재고로 사용하지 않음.
- MASTER `PRODUCT_90D`의 원가·추정 마진은 검증된 데이터만 사용. 현재 사입원가를 이용한 추정치이며 과거 실제 비용이 아님.

`activity.py`는 배송 집계 및 입출고 파일 분석을 지원하지만 입출고 수집은 일일 필수 작업에서 제외합니다. Windows 예약 작업 및 관리자 자동 다운로드는 별도 검증이 필요합니다.

## 초기 파일 수신 검증 프로토타입

셀메이트 관리자에서 정상적으로 내보낸 파일만 수신합니다. 상품/재고 수정, 유료 API, 인증정보 수집, 기존 DB 쓰기는 하지 않습니다. 관리자 다운로드 자동화 자체는 아직 구현·검증되지 않았습니다.

업무용 Windows PC에 Python 3.11 이상 설치 후 `python -m pip install openpyxl`을 실행하고, 사용자 전용 폴더의 `inbox`에 당일 내보낸 파일을 넣습니다. CSV 또는 XLSX 형식만 지원합니다.

| 파일명 (확장자 csv 또는 xlsx) | 자료 |
|---|---|
| products | 전체 상품 및 사입원가·공급처 |
| options | 옵션 정보 |
| stock | 현재고·가용재고 |
| movements | 입출고 |
| purchase_orders | 발주 |
| pending_receipts | 미입고 |

실행: `python collect.py --inbox inbox --archive archive`

매 실행 결과는 날짜 및 실행번호별 원본 복사본과 manifest.json에 기록합니다. 누락, 중복, 오래된 파일, 빈 파일은 종료코드 2입니다. received_unverified는 파일 수신 성공으로만 표시하며 전체 상품 수집 완료나 필드 정확도 검증을 의미하지 않습니다.

실제 엑셀 열 이름, 옵션코드, 기간 필터를 확인한 다음 정규화 및 Cafe24 번호 매칭을 구현하고 `daily_report.inventory_snapshots`에 직접 덮어쓰기 전에 별도 스테이징 영역에서 대조합니다. 기존 HERO/CRM/DAILY REPORT 및 MASTER는 수정하지 않습니다. 실데이터, 인증정보, 원가 등은 공개 GitHub에 올리지 않습니다.
