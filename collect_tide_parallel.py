"""
KHOA Open API 조위 데이터 병렬 수집.

관측소를 4개 그룹으로 나누어 concurrent.futures로 동시 수집.
TIDE_STATION_INFO의 코드 = KHOA Open API 코드이므로 직접 사용.

사용법:
    python collect_tide_parallel.py                    # 미수집 관측소만
    python collect_tide_parallel.py --all              # 전체 재수집
    python collect_tide_parallel.py --start 20250601   # 시작일 지정
"""

import sys
import time
import requests
import sqlite3
import pandas as pd
from datetime import datetime, timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, str(Path(__file__).parent))

import warnings
warnings.filterwarnings("ignore")

from db_manager import OceanDB
from mcp_server import TIDE_STATION_INFO

# KHOA Open API
KHOA_OPEN_API_URL = "https://www.khoa.go.kr/api/oceangrid/tideObs/search.do"
KHOA_OPEN_API_KEY = "OZ3cPtCZSsm1lOx0XIdpEg=="

# 수집 기간
START_DATE = datetime(2025, 1, 1)
END_DATE = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

for i, arg in enumerate(sys.argv):
    if arg == "--start" and i + 1 < len(sys.argv):
        START_DATE = datetime.strptime(sys.argv[i + 1], "%Y%m%d")
    if arg == "--end" and i + 1 < len(sys.argv):
        END_DATE = datetime.strptime(sys.argv[i + 1], "%Y%m%d")

# 병렬 워커 수 (KHOA API 부하 고려)
NUM_WORKERS = 4
# 최소 수집 건수 (이 이상이면 건너뜀)
MIN_RECORDS = 9000


def fetch_one_day(obs_code: str, date_str: str) -> pd.DataFrame:
    """KHOA Open API로 1일치 조위 관측 데이터를 가져온다."""
    params = {
        "ServiceKey": KHOA_OPEN_API_KEY,
        "ObsCode": obs_code,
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

        # 정시 데이터만
        df = df[df["일시"].dt.minute == 0].copy()
        target_date = datetime.strptime(date_str, "%Y%m%d").date()
        df = df[df["일시"].dt.date == target_date]

        df["KHOA예측"] = None
        df["일시"] = df["일시"].dt.strftime("%Y-%m-%d %H:%M:%S")
        return df[["일시", "실측조위", "KHOA예측"]]

    except Exception:
        return pd.DataFrame()


def collect_station(obs_code: str) -> tuple[str, int, float]:
    """1개 관측소 전체 기간 수집. 각 워커가 독립적인 DB 연결 사용."""
    name = TIDE_STATION_INFO[obs_code]["name_kr"]
    db = OceanDB()
    total = 0
    errors = 0
    t0 = time.time()

    current = START_DATE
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
                print(f"    {name}({obs_code}): {date_str}부터 연속 5일 없음, 중단", flush=True)
                break

        current += timedelta(days=1)
        time.sleep(0.05)

    elapsed = time.time() - t0
    return obs_code, total, elapsed


def main():
    collect_all = "--all" in sys.argv

    # 이미 수집된 관측소 확인
    conn = sqlite3.connect(str(Path(__file__).parent / "ocean_data.db"))
    cur = conn.cursor()
    cur.execute("SELECT obs_code, COUNT(*) FROM tide_observations GROUP BY obs_code")
    existing = {r[0]: r[1] for r in cur.fetchall()}
    conn.close()

    all_codes = list(TIDE_STATION_INFO.keys())

    if collect_all:
        targets = all_codes
    else:
        targets = [c for c in all_codes if c not in existing or existing[c] < MIN_RECORDS]

    days = (END_DATE - START_DATE).days + 1
    print(f"KHOA Open API 조위 병렬 수집 (워커 {NUM_WORKERS}개)")
    print(f"대상: {len(targets)}개 관측소 (전체 {len(all_codes)}개 중)")
    print(f"기간: {START_DATE.date()} ~ {END_DATE.date()} ({days}일)")
    print(f"이미 수집 완료: {len(all_codes) - len(targets)}개")
    print(f"{'=' * 60}", flush=True)

    if not targets:
        print("모든 관측소 수집 완료!")
        return

    start_time = time.time()
    grand_total = 0
    completed = 0

    with ThreadPoolExecutor(max_workers=NUM_WORKERS) as executor:
        futures = {executor.submit(collect_station, code): code for code in targets}

        for future in as_completed(futures):
            obs_code = futures[future]
            name = TIDE_STATION_INFO[obs_code]["name_kr"]
            completed += 1

            try:
                code, count, elapsed = future.result()
                grand_total += count
                print(f"  [{completed:2d}/{len(targets)}] {name:6s} ({code}): {count:,}건 ({elapsed:.0f}s)", flush=True)
            except Exception as e:
                print(f"  [{completed:2d}/{len(targets)}] {name:6s} ({obs_code}): 에러 - {e}", flush=True)

    total_elapsed = time.time() - start_time
    print(f"{'=' * 60}")
    print(f"완료! 총 {grand_total:,}건 수집 ({total_elapsed:.0f}초)", flush=True)


if __name__ == "__main__":
    main()
