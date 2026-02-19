"""
KMA API에서 파고 관측 데이터를 병렬 수집하여 DB에 저장.

30개 관측소의 2025년 데이터를 수집.
KMA API는 tm1~tm2 기간 조회를 지원하므로 7일 단위로 요청.

사용법:
    python collect_wave_parallel.py                    # 미수집 관측소만 (2025~)
    python collect_wave_parallel.py --all              # 전체 재수집
    python collect_wave_parallel.py --start 20250601   # 시작일 지정
"""

import os
import sys
import time
import requests
import sqlite3
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, str(Path(__file__).parent))
os.environ.setdefault("KMA_API_KEY", "o9_I2fLXS3SfyNny12t0bA")

import warnings
warnings.filterwarnings("ignore")

from db_manager import OceanDB

# KMA API
KMA_BUOY_URL = "https://apihub.kma.go.kr/api/typ01/url/kma_buoy2.php"
KMA_API_KEY = os.environ["KMA_API_KEY"]

# 수집 대상 관측소 (DB에 있는 전체 30개)
WAVE_STATIONS = [
    "21229", "22101", "22102", "22103", "22104", "22105", "22106", "22107",
    "22108", "22183", "22184", "22185", "22186", "22187", "22188", "22189",
    "22190", "22191", "22192", "22193", "22297", "22298", "22299", "22300",
    "22301", "22302", "22304", "22305", "22309", "22310", "22311",
]

WAVE_NAMES = {
    "21229": "울릉도", "22101": "덕적도", "22102": "칠발도", "22103": "거문도",
    "22104": "거제도", "22105": "동해", "22106": "포항", "22107": "마라도",
    "22108": "외연도", "22183": "신안", "22184": "추자도", "22185": "인천",
    "22186": "부안", "22187": "서귀포", "22188": "통영", "22189": "울산",
    "22190": "울진", "22191": "KOB170", "22192": "KOB206", "22193": "KOB143",
    "22297": "가거도", "22298": "홍도", "22299": "KOB190", "22300": "KOB239",
    "22301": "KOB465", "22302": "동해78", "22304": "KOB244", "22305": "동해57",
    "22309": "KOB111", "22310": "고성", "22311": "삼척",
}

RAW_COLUMNS = [
    "TM", "STN", "WD1", "WS1", "WS1_GST", "WD2", "WS2", "WS2_GST",
    "PA", "HM", "TA", "TW", "WH_MAX", "WH_SIG", "WH_AVE", "WP", "WO",
]
MISSING_VALUES = {-99.0, -99, 9999.9, -999.0}

# 수집 기간 (기본: 2025-01-01 ~ 오늘)
START_DATE = datetime(2025, 1, 1)
END_DATE = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

for i, arg in enumerate(sys.argv):
    if arg == "--start" and i + 1 < len(sys.argv):
        START_DATE = datetime.strptime(sys.argv[i + 1], "%Y%m%d")
    if arg == "--end" and i + 1 < len(sys.argv):
        END_DATE = datetime.strptime(sys.argv[i + 1], "%Y%m%d")

NUM_WORKERS = 4
CHUNK_DAYS = 7  # 7일 단위로 API 호출


def parse_kma_response(text: str, station_id: str) -> pd.DataFrame:
    """KMA API 텍스트 응답을 DataFrame으로 변환."""
    rows = []
    for line in text.strip().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("="):
            continue
        parts = line.split(",")
        if len(parts) < len(RAW_COLUMNS):
            continue
        try:
            int(parts[0].strip())
        except ValueError:
            continue
        rows.append([p.strip() for p in parts[:len(RAW_COLUMNS)]])

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows, columns=RAW_COLUMNS)
    df = df[df["STN"] == str(station_id)].copy()
    if df.empty:
        return pd.DataFrame()

    # 숫자 변환
    num_cols = [c for c in RAW_COLUMNS if c not in ("TM", "STN")]
    for col in num_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    for col in num_cols:
        df[col] = df[col].where(~df[col].isin(MISSING_VALUES))

    # 컬럼 매핑
    col_map = {
        "TM": "일시", "WH_SIG": "유의파고(m)", "WH_MAX": "최대파고(m)",
        "WP": "파주기(sec)", "WO": "파향(deg)", "WS1": "풍속(m/s)",
        "WD1": "풍향(deg)", "TW": "수온(°C)",
    }
    df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})

    if "일시" in df.columns:
        df["일시"] = pd.to_datetime(df["일시"], format="%Y%m%d%H%M", errors="coerce")
        df = df.dropna(subset=["일시"])
        df = df.sort_values("일시").reset_index(drop=True)

    # 풍속 성분 분해
    if "풍속(m/s)" in df.columns and "풍향(deg)" in df.columns:
        ws = df["풍속(m/s)"]
        wd_rad = np.deg2rad(df["풍향(deg)"])
        df["wind_u"] = -ws * np.sin(wd_rad)
        df["wind_v"] = -ws * np.cos(wd_rad)

    return df


def fetch_chunk(station_id: str, chunk_start: datetime, chunk_end: datetime) -> pd.DataFrame:
    """KMA API로 특정 기간의 파고 데이터를 가져온다."""
    params = {
        "tm1": chunk_start.strftime("%Y%m%d%H%M"),
        "tm2": chunk_end.strftime("%Y%m%d%H%M"),
        "stn": station_id,
        "authKey": KMA_API_KEY,
    }
    try:
        resp = requests.get(KMA_BUOY_URL, params=params, timeout=30)
        resp.raise_for_status()
        return parse_kma_response(resp.text, station_id)
    except Exception:
        return pd.DataFrame()


def collect_station(station_id: str) -> tuple[str, int, float]:
    """1개 관측소 전체 기간 수집."""
    db = OceanDB()
    total = 0
    t0 = time.time()

    current = START_DATE
    while current < END_DATE:
        chunk_end = min(current + timedelta(days=CHUNK_DAYS), END_DATE)
        df = fetch_chunk(station_id, current, chunk_end)

        if not df.empty:
            inserted = db.insert_wave_observations(station_id, df)
            total += inserted

        current = chunk_end
        time.sleep(0.1)

    elapsed = time.time() - t0
    return station_id, total, elapsed


def main():
    collect_all = "--all" in sys.argv

    # 이미 수집된 관측소 확인 (2025년 데이터)
    conn = sqlite3.connect(str(Path(__file__).parent / "ocean_data.db"))
    cur = conn.cursor()
    cur.execute("""
        SELECT station_id, COUNT(*)
        FROM wave_observations
        WHERE observed_at >= '2025-01-01'
        GROUP BY station_id
    """)
    existing_2025 = {r[0]: r[1] for r in cur.fetchall()}
    conn.close()

    if collect_all:
        targets = WAVE_STATIONS
    else:
        # 2025년 데이터가 1000건 미만인 관측소만
        targets = [s for s in WAVE_STATIONS if existing_2025.get(s, 0) < 1000]

    days = (END_DATE - START_DATE).days + 1
    print(f"KMA API 파고 병렬 수집 (워커 {NUM_WORKERS}개)")
    print(f"대상: {len(targets)}개 관측소 (전체 {len(WAVE_STATIONS)}개 중)")
    print(f"기간: {START_DATE.date()} ~ {END_DATE.date()} ({days}일)")
    print(f"이미 2025년 수집 완료: {len(WAVE_STATIONS) - len(targets)}개")
    print(f"{'=' * 60}", flush=True)

    if not targets:
        print("모든 관측소 수집 완료!")
        return

    start_time = time.time()
    grand_total = 0
    completed = 0

    with ThreadPoolExecutor(max_workers=NUM_WORKERS) as executor:
        futures = {executor.submit(collect_station, sid): sid for sid in targets}

        for future in as_completed(futures):
            sid = futures[future]
            name = WAVE_NAMES.get(sid, sid)
            completed += 1

            try:
                station_id, count, elapsed = future.result()
                grand_total += count
                print(f"  [{completed:2d}/{len(targets)}] {name:6s} ({station_id}): {count:,}건 ({elapsed:.0f}s)", flush=True)
            except Exception as e:
                print(f"  [{completed:2d}/{len(targets)}] {name:6s} ({sid}): 에러 - {e}", flush=True)

    total_elapsed = time.time() - start_time
    print(f"{'=' * 60}")
    print(f"완료! 총 {grand_total:,}건 수집 ({total_elapsed:.0f}초)", flush=True)


if __name__ == "__main__":
    main()
