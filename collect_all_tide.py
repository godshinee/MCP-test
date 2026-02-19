"""
KHOA Open API (khoa.go.kr)에서 조위 관측소 데이터를 수집하여 DB에 저장.

TIDE_STATION_INFO의 코드가 KHOA Open API 코드와 동일하므로 직접 사용.

사용법:
    python collect_all_tide.py          # 2025-01-01 ~ 오늘
    python collect_all_tide.py --clear  # 기존 데이터 삭제 후 수집
"""

import sys
import time
import requests
import pandas as pd
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import warnings
warnings.filterwarnings("ignore")

from db_manager import OceanDB
from mcp_server import TIDE_STATION_INFO

# KHOA Open API 설정
KHOA_OPEN_API_URL = "https://www.khoa.go.kr/api/oceangrid/tideObs/search.do"
KHOA_OPEN_API_KEY = "OZ3cPtCZSsm1lOx0XIdpEg=="

# 수집 대상 (TIDE_STATION_INFO의 코드 = KHOA Open API 코드)
STATIONS = list(TIDE_STATION_INFO.keys())

# 수집 기간 (기본: 2025-01-01 ~ 오늘)
START_DATE = datetime(2025, 1, 1)
END_DATE = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

for i, arg in enumerate(sys.argv):
    if arg == "--start" and i + 1 < len(sys.argv):
        START_DATE = datetime.strptime(sys.argv[i + 1], "%Y%m%d")
    if arg == "--end" and i + 1 < len(sys.argv):
        END_DATE = datetime.strptime(sys.argv[i + 1], "%Y%m%d")


def clear_tide_data(db: OceanDB):
    """기존 조위 관측 데이터 전부 삭제."""
    conn = db._get_conn()
    try:
        conn.execute("DELETE FROM tide_observations")
        conn.commit()
        print("기존 조위 데이터 전체 삭제 완료")
    finally:
        conn.close()


def fetch_one_day(khoa_code: str, date_str: str) -> pd.DataFrame:
    """KHOA Open API로 1일치 조위 관측 데이터를 가져온다."""
    params = {
        "ServiceKey": KHOA_OPEN_API_KEY,
        "ObsCode": khoa_code,
        "Date": date_str,
        "ResultType": "json",
    }
    try:
        resp = requests.get(KHOA_OPEN_API_URL, params=params, timeout=30)
        data = resp.json()
        records = data.get("result", {}).get("data", [])
        if not records:
            return pd.DataFrame()

        df = pd.DataFrame(records)
        df["일시"] = pd.to_datetime(df["record_time"])
        df["실측조위"] = pd.to_numeric(df["tide_level"], errors="coerce")

        # 정시 데이터만 추출
        df = df[df["일시"].dt.minute == 0].copy()
        # 해당 날짜만 (다음날 00:00 제외)
        target_date = datetime.strptime(date_str, "%Y%m%d").date()
        df = df[df["일시"].dt.date == target_date]

        df["KHOA예측"] = None
        df["일시"] = df["일시"].dt.strftime("%Y-%m-%d %H:%M:%S")
        return df[["일시", "실측조위", "KHOA예측"]]

    except Exception as e:
        return pd.DataFrame()


def collect_station(db: OceanDB, obs_code: str, name: str) -> int:
    """1개 관측소 전체 기간 수집."""
    total = 0
    current = START_DATE
    errors = 0

    while current <= END_DATE:
        date_str = current.strftime("%Y%m%d")
        df = fetch_one_day(obs_code, date_str)

        if not df.empty:
            inserted = db.insert_tide_observations(obs_code, df)
            total += inserted
            errors = 0
        else:
            errors += 1
            if errors >= 5:
                print(f"    {name}: {date_str}부터 연속 5일 데이터 없음, 중단")
                break

        current += timedelta(days=1)
        time.sleep(0.05)

    return total


def main():
    clear_flag = "--clear" in sys.argv

    db = OceanDB()

    if clear_flag:
        clear_tide_data(db)

    print(f"KHOA Open API 조위 수집 시작")
    print(f"관측소: {len(STATIONS)}개")
    print(f"기간: {START_DATE.date()} ~ {END_DATE.date()} ({(END_DATE - START_DATE).days + 1}일)")
    print(f"{'=' * 60}")

    start_time = time.time()
    grand_total = 0

    for i, obs_code in enumerate(STATIONS, 1):
        name = TIDE_STATION_INFO[obs_code]["name_kr"]

        t0 = time.time()
        count = collect_station(db, obs_code, name)
        elapsed = time.time() - t0
        grand_total += count
        print(f"  [{i:2d}/{len(STATIONS)}] {name:6s} ({obs_code}): {count:,}건 ({elapsed:.1f}s)")

    total_elapsed = time.time() - start_time
    print(f"{'=' * 60}")
    print(f"완료! 총 {grand_total:,}건 수집 ({total_elapsed:.0f}초)")

    status = db.get_db_status()
    print(f"DB 조위 관측: {status['tide_observations_count']:,}건 ({len(status['tide_latest'])}개 관측소)")


if __name__ == "__main__":
    main()
