"""
TideBED API 원본 시계열 데이터 수집 + CSV 저장
================================================
v8 검증에서 사용한 20개 관측소 × 3일치 TideBED 분단위 데이터를
CSV로 보존하여 재실험 시 API 호출 없이 사용 가능하게 함.

출력:
  tidebed_raw_data/{obs_code}_{date}.csv
  각 CSV: obs_time, obs_level, tide_time, tide_level (1분 간격)
"""

import os, sys, io, time, json
from datetime import datetime, timedelta

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

import requests
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("KMA_API_KEY", "o9_I2fLXS3SfyNny12t0bA")
from mcp_server import TIDE_STATION_INFO

KHOA_KEY = os.environ.get("KHOA_API_KEY", "OZ3cPtCZSsm1lOx0XIdpEg==")
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "tidebed_raw_data")


def fetch_tidebed_raw(lat, lon, date_str):
    """TideBED API 호출 → 전체 분단위 데이터 반환"""
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideBedPre/search.do",
            params={
                "ServiceKey": KHOA_KEY,
                "Date": date_str,
                "ObsLon": str(lon),
                "ObsLat": str(lat),
                "ResultType": "json"
            },
            timeout=30
        )
        if not resp.ok:
            return None, None
        result = resp.json().get("result", {})
        if "error" in result:
            return None, None
        meta = result.get("meta", {})
        data = result.get("data", [])
        return meta, data
    except Exception as e:
        print(f"    API error: {e}")
        return None, None


def save_to_csv(obs_code, date_str, meta, data):
    """API 응답을 CSV로 저장"""
    if not data:
        return None

    rows = []
    for item in data:
        rows.append({
            "obs_time": item.get("obs_time", ""),
            "obs_level": item.get("obs_level", ""),
            "tide_time": item.get("tide_time", ""),
            "tide_level": item.get("tide_level", ""),
        })

    df = pd.DataFrame(rows)
    filename = f"{obs_code}_{date_str}.csv"
    filepath = os.path.join(OUTPUT_DIR, filename)
    df.to_csv(filepath, index=False, encoding="utf-8")
    return filepath


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # v8에서 테스트한 20개 관측소
    test_stations = [
        "DT_0001", "DT_0002", "DT_0017", "DT_0043", "DT_0044",
        "DT_0065", "DT_0050", "DT_0018", "DT_0024", "DT_0037",
        "DT_0007", "DT_0016", "DT_0049", "DT_0031", "DT_0021",
        "DT_0004", "DT_0005", "DT_0020", "DT_0012", "DT_0091",
    ]

    # 3일치 (어제 기준 -1, -2, -3일)
    today = datetime.now()
    dates = [(today - timedelta(days=i)).strftime("%Y%m%d") for i in range(1, 4)]

    print(f"TideBED 원본 데이터 수집")
    print(f"시각: {datetime.now()}")
    print(f"관측소: {len(test_stations)}개, 날짜: {dates}")
    print(f"출력: {OUTPUT_DIR}\n")

    summary = {"success": 0, "fail": 0, "skip": 0}
    meta_info = {}  # 메타 정보 (기준항 등) 별도 저장

    for code in test_stations:
        if code not in TIDE_STATION_INFO:
            print(f"[SKIP] {code} not in TIDE_STATION_INFO")
            summary["skip"] += 1
            continue

        info = TIDE_STATION_INFO[code]
        name = info["name_kr"]
        lat = info["lat"]
        lon = info["lon"]
        print(f"\n[{code}] {name} (lat={lat}, lon={lon})")

        for date_str in dates:
            # 이미 수집된 파일 있으면 스킵
            filepath = os.path.join(OUTPUT_DIR, f"{code}_{date_str}.csv")
            if os.path.exists(filepath):
                size = os.path.getsize(filepath)
                if size > 100:  # 최소 크기 확인
                    print(f"  {date_str}: already exists ({size:,} bytes), skip")
                    summary["success"] += 1
                    continue

            meta, data = fetch_tidebed_raw(lat, lon, date_str)

            if data and len(data) > 0:
                saved = save_to_csv(code, date_str, meta, data)
                print(f"  {date_str}: {len(data)} records saved")
                summary["success"] += 1

                # 메타 정보 저장
                if code not in meta_info and meta:
                    meta_info[code] = {
                        "name": name,
                        "lat": lat,
                        "lon": lon,
                        "reference_station": meta.get("reference_station", "?"),
                        "meta": meta,
                    }
            else:
                print(f"  {date_str}: FAILED (no data - quota?)")
                summary["fail"] += 1

            time.sleep(0.5)  # API 부하 방지

    # 메타 정보 저장
    meta_path = os.path.join(OUTPUT_DIR, "_meta.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta_info, f, ensure_ascii=False, indent=2, default=str)

    print(f"\n{'='*50}")
    print(f"수집 완료!")
    print(f"  성공: {summary['success']}")
    print(f"  실패: {summary['fail']}")
    print(f"  스킵: {summary['skip']}")
    print(f"  메타: {meta_path}")
    print(f"  데이터: {OUTPUT_DIR}/")


if __name__ == "__main__":
    main()
