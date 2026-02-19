"""
KMA API를 사용하여 2025년 파고 관측 데이터를 DB에 적재하는 스크립트.

기간: 2025-01-01 ~ 2026-02-09 (스케줄러 시작 전까지)
대상: 31개 파고 관측소
방법: 월별 청크로 API 호출 → DB INSERT OR IGNORE
"""

import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).parent))
from db_manager import OceanDB

# KMA API 설정
KMA_API_KEY = "o9_I2fLXS3SfyNny12t0bA"
KMA_BUOY_URL = "https://apihub.kma.go.kr/api/typ01/url/kma_buoy2.php"

# 31개 파고 관측소
WAVE_STATIONS = [
    "21229", "22101", "22102", "22103", "22104", "22105", "22106", "22107",
    "22108", "22183", "22184", "22185", "22186", "22187", "22188", "22189",
    "22190", "22191", "22192", "22193", "22297", "22298", "22299", "22300",
    "22301", "22302", "22304", "22305", "22309", "22310", "22311",
]

# 백필 기간
START_DATE = datetime(2025, 1, 1)
END_DATE = datetime(2026, 2, 9)  # 스케줄러 시작일

# KMA API 응답 파싱
RAW_COLUMNS = [
    "TM", "STN", "WD1", "WS1", "WS1_GST", "WD2", "WS2", "WS2_GST",
    "PA", "HM", "TA", "TW", "WH_MAX", "WH_SIG", "WH_AVE", "WP", "WO",
]
MISSING_VALUES = {-99.0, -99, 9999.9, -999.0}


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

    # 결측치 처리
    for col in num_cols:
        df.loc[df[col].isin(MISSING_VALUES), col] = np.nan

    # 시간 변환
    df["일시"] = pd.to_datetime(df["TM"], format="%Y%m%d%H%M", errors="coerce")
    df = df.dropna(subset=["일시"])

    # 컬럼 매핑
    df = df.rename(columns={
        "WS1": "풍속(m/s)",
        "WD1": "풍향(deg)",
        "TW": "수온(°C)",
        "WH_MAX": "최대파고(m)",
        "WH_SIG": "유의파고(m)",
        "WH_AVE": "평균파고(m)",
        "WP": "파주기(sec)",
    })

    df["일시"] = df["일시"].dt.strftime("%Y-%m-%d %H:%M:%S")
    return df


def generate_monthly_ranges(start: datetime, end: datetime):
    """월별 (시작, 종료) 튜플 생성."""
    current = start
    while current < end:
        month_end = (current.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(seconds=1)
        if month_end > end:
            month_end = end
        yield current, month_end
        current = (current.replace(day=1) + timedelta(days=32)).replace(day=1)


def backfill_station(db: OceanDB, station_id: str) -> int:
    """단일 관측소의 2025년 데이터를 월별로 수집."""
    total_inserted = 0
    total_rows = 0

    for month_start, month_end in generate_monthly_ranges(START_DATE, END_DATE):
        tm1 = month_start.strftime("%Y%m%d0000")
        tm2 = month_end.strftime("%Y%m%d2359")
        month_label = month_start.strftime("%Y-%m")

        params = {
            "tm1": tm1,
            "tm2": tm2,
            "stn": station_id,
            "authKey": KMA_API_KEY,
        }

        try:
            resp = requests.get(KMA_BUOY_URL, params=params, timeout=60)
            resp.raise_for_status()
            text = resp.text
        except Exception as e:
            print(f"    {month_label}: API 오류 - {e}")
            time.sleep(2)
            continue

        df = parse_kma_response(text, station_id)

        if df.empty:
            print(f"    {month_label}: 데이터 없음")
            time.sleep(0.5)
            continue

        inserted = db.insert_wave_observations(station_id, df)
        total_inserted += inserted
        total_rows += len(df)
        print(f"    {month_label}: {len(df)}행 → {inserted}행 삽입")

        time.sleep(0.5)  # API 부담 완화

    return total_inserted


def main():
    db = OceanDB()

    print("DB 현재 상태:")
    status = db.get_db_status()
    print(f"  파고 관측: {status['wave_observations_count']:,}건")
    print(f"\n기간: {START_DATE.strftime('%Y-%m-%d')} ~ {END_DATE.strftime('%Y-%m-%d')}")
    print(f"관측소: {len(WAVE_STATIONS)}개")
    print(f"월 수: {len(list(generate_monthly_ranges(START_DATE, END_DATE)))}개월")

    grand_total = 0
    start_time = time.time()

    for i, station_id in enumerate(WAVE_STATIONS, 1):
        print(f"\n[{i}/{len(WAVE_STATIONS)}] 관측소 {station_id}")
        inserted = backfill_station(db, station_id)
        grand_total += inserted
        elapsed = time.time() - start_time
        print(f"  → {inserted}행 삽입 (누적: {grand_total:,}행, 경과: {elapsed:.0f}초)")

    elapsed = time.time() - start_time
    print(f"\n{'='*70}")
    print(f"전체 완료: {grand_total:,}행 삽입 ({elapsed:.0f}초)")

    status = db.get_db_status()
    print(f"DB 크기: {status['file_size_mb']} MB")
    print(f"파고 관측: {status['wave_observations_count']:,}건 ({len(status['wave_latest'])}개 관측소)")


if __name__ == "__main__":
    main()
