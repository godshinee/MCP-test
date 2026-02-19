"""나머지 KHOA 조위 관측소 수집 (이미 수집된 관측소는 건너뜀)."""
import sys
import time
import json
import requests
import sqlite3
import pandas as pd
from datetime import datetime, timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, str(Path(__file__).parent))
from db_manager import OceanDB

KHOA_URL = "https://www.khoa.go.kr/api/oceangrid/tideObs/search.do"
KHOA_KEY = "OZ3cPtCZSsm1lOx0XIdpEg=="

START = datetime(2025, 1, 1)
END = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

with open(Path(__file__).parent / "khoa_stations.json", "r", encoding="utf-8") as f:
    KHOA_ALL = json.load(f)

# 이미 충분히 수집된 관측소 확인
conn = sqlite3.connect(str(Path(__file__).parent / "ocean_data.db"))
cur = conn.cursor()
cur.execute("SELECT obs_code, COUNT(*) FROM tide_observations GROUP BY obs_code")
existing = {r[0]: r[1] for r in cur.fetchall()}
conn.close()

targets = [c for c in KHOA_ALL if c not in existing or existing[c] < 5000]
print(f"추가 수집 대상: {len(targets)}개 / 전체 {len(KHOA_ALL)}개", flush=True)
for c in sorted(targets):
    print(f"  {c}: {KHOA_ALL[c]} (현재 {existing.get(c, 0)}건)", flush=True)


def fetch_one_day(obs_code, date_str):
    params = {"ServiceKey": KHOA_KEY, "ObsCode": obs_code, "Date": date_str, "ResultType": "json"}
    try:
        r = requests.get(KHOA_URL, params=params, timeout=30)
        data = r.json()
        records = data.get("result", {}).get("data", [])
        if not records:
            return pd.DataFrame()
        df = pd.DataFrame(records)
        df["일시"] = pd.to_datetime(df["record_time"])
        df["실측조위"] = pd.to_numeric(df["tide_level"], errors="coerce")
        df = df[df["일시"].dt.minute == 0].copy()
        target_date = datetime.strptime(date_str, "%Y%m%d").date()
        df = df[df["일시"].dt.date == target_date]
        df["KHOA예측"] = None
        df["일시"] = df["일시"].dt.strftime("%Y-%m-%d %H:%M:%S")
        return df[["일시", "실측조위", "KHOA예측"]]
    except Exception:
        return pd.DataFrame()


def collect_station(obs_code):
    db = OceanDB()
    total = 0
    errors = 0
    t0 = time.time()
    current = START
    while current <= END:
        df = fetch_one_day(obs_code, current.strftime("%Y%m%d"))
        if not df.empty:
            total += db.insert_tide_observations(obs_code, df)
            errors = 0
        else:
            errors += 1
            if errors >= 5:
                print(f"    {KHOA_ALL[obs_code]}({obs_code}): 연속 5일 없음, 중단", flush=True)
                break
        current += timedelta(days=1)
        time.sleep(0.05)
    return obs_code, total, time.time() - t0


if not targets:
    print("모든 관측소 수집 완료!")
else:
    print(f"\n수집 시작 (4 workers)...", flush=True)
    completed = 0
    with ThreadPoolExecutor(max_workers=4) as ex:
        futures = {ex.submit(collect_station, c): c for c in targets}
        for f in as_completed(futures):
            code = futures[f]
            completed += 1
            try:
                c, cnt, elapsed = f.result()
                print(f"  [{completed:2d}/{len(targets)}] {KHOA_ALL[c]:6s} ({c}): {cnt:,}건 ({elapsed:.0f}s)", flush=True)
            except Exception as e:
                print(f"  [{completed:2d}/{len(targets)}] {KHOA_ALL.get(code, code)} ({code}): ERROR {e}", flush=True)
    print("완료!", flush=True)
