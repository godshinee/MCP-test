"""
2024년 CSV 데이터를 DB에 적재하는 스크립트.

파고 소스: SWH_predict/data/raw/merged_by_store/ (31개 관측소, 2024~)
조위 소스: waterload/0325/pth_group_final/group{1-5}/ (48개 관측소, 2024 전체)
"""

import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from db_manager import OceanDB

# ── 파고 CSV ──
WAVE_CSV_DIR = Path(r"C:\Users\ketis\PycharmProjects\SWH_predict\data\raw\merged_by_store")

# ── 조위 CSV ──
TIDE_BASE_DIR = Path(r"C:\Users\ketis\PycharmProjects\waterload\0325\pth_group_final")

# 적재 기간
WAVE_DATE_START = "2024-01-01"
WAVE_DATE_END = "2024-12-31 23:59:59"

# 조위 CSV 파일명 → obs_code 매핑 (수정된 코드 반영)
TIDE_NAME_TO_CODE = {
    # Group 1: 동해 (저진폭)
    "sokcho": "DT_0012",
    "mukho": "DT_0006",
    "donghae": "DT_0065",
    "hoopo": "DT_0011",
    "pohang": "DT_0091",
    "ulleungdo": "DT_0013",
    "ulsan": "DT_0020",
    # Group 2: 남해동부
    "busan": "DT_0005",
    "busanhangsin": "DT_0042",
    "gadeokdo": "DT_0063",
    "geogedo": "DT_0029",
    "masan": "DT_0024",
    "sungsanpo": "DT_0032",
    # Group 3: 남해서부
    "chujado": "DT_0021",
    "goheungBeolpo": "DT_0051",
    "gumundo": "DT_0022",
    "gwangyang": "DT_0052",
    "heuksando": "DT_0008",
    "jeju": "DT_0004",
    "jindo": "DT_0031",
    "mokpo": "DT_0007",
    "moseulpo": "DT_0023",
    "samchunpo": "DT_0039",
    "seogeochado": "DT_0049",
    "seogwipo": "DT_0010",
    "tongyoung": "DT_0014",
    "wando": "DT_0027",
    "yeoho": "DT_0017",
    "yeosu": "DT_0016",
    # Group 4: 서해중부
    "anheung": "DT_0067",
    "boryung": "DT_0025",
    "deakjukdo": "DT_0064",
    "eocheongdo": "DT_0044",
    "ganghwadagyo": "DT_0056",
    "gunsan": "DT_0018",
    "hyanghwa": "DT_0060",
    "janghang": "DT_0026",
    "taean": "DT_0050",
    "wido": "DT_0028",
    "yeonggwang": "DT_0035",
    # Group 5: 서해북부 (초고진폭)
    "ansan": "DT_0061",
    "dasan": "DT_0003",
    "incheon": "DT_0001",
    "pyeongtaek": "DT_0002",
    "somu": "DT_0059",
    "songdo": "DT_0054",
    "yeongheungdo": "DT_0043",
    "yeongjong": "DT_0062",
}


def load_wave_csv(db: OceanDB):
    """파고 CSV 적재 (2024년~)."""
    csv_files = sorted(WAVE_CSV_DIR.glob("*.csv"))
    if not csv_files:
        print(f"파고 CSV 없음: {WAVE_CSV_DIR}")
        return 0

    print(f"\n{'='*70}")
    print(f"[파고] CSV {len(csv_files)}개 | 기간: {WAVE_DATE_START} ~ {WAVE_DATE_END}")
    print(f"{'='*70}")

    total_inserted = 0
    total_rows = 0

    for csv_path in csv_files:
        fname = csv_path.stem
        station_id = fname.split("_")[0]
        station_name = "_".join(fname.split("_")[1:])

        try:
            df = pd.read_csv(csv_path, encoding="utf-8-sig")
            df["일시"] = pd.to_datetime(df["일시"], errors="coerce")
            df = df.dropna(subset=["일시"])

            mask = (df["일시"] >= WAVE_DATE_START) & (df["일시"] <= WAVE_DATE_END)
            df_year = df[mask].copy()

            if df_year.empty:
                print(f"  [{station_id}] {station_name}: 기간 내 데이터 없음 (SKIP)")
                continue

            df_year["일시"] = df_year["일시"].dt.strftime("%Y-%m-%d %H:%M:%S")
            inserted = db.insert_wave_observations(station_id, df_year)
            total_inserted += inserted
            total_rows += len(df_year)
            print(f"  [{station_id}] {station_name}: {len(df_year)}행 → {inserted}행 삽입")

        except Exception as e:
            print(f"  [{station_id}] {station_name}: 오류 - {e}")

    print(f"\n파고 합계: {total_rows}행 처리, {total_inserted}행 신규 삽입")
    return total_inserted


def load_tide_csv(db: OceanDB):
    """조위 CSV 적재 (group1~5 전체)."""
    groups = [1, 2, 3, 4, 5]
    csv_files = []
    for g in groups:
        group_dir = TIDE_BASE_DIR / f"group{g}"
        if group_dir.exists():
            csv_files.extend(sorted(group_dir.glob("*.csv")))

    if not csv_files:
        print(f"조위 CSV 없음: {TIDE_BASE_DIR}")
        return 0

    print(f"\n{'='*70}")
    print(f"[조위] CSV {len(csv_files)}개 (group1~5)")
    print(f"{'='*70}")

    total_inserted = 0
    total_rows = 0
    unmapped = []

    for csv_path in csv_files:
        # 파일명에서 관측소명 추출: "sokcho_2024.csv" → "sokcho"
        fname = csv_path.stem
        name_part = fname.rsplit("_", 1)[0]  # remove _2024 suffix
        obs_code = TIDE_NAME_TO_CODE.get(name_part)

        if obs_code is None:
            unmapped.append(name_part)
            print(f"  [???] {name_part}: 매핑 없음 (SKIP)")
            continue

        try:
            df = pd.read_csv(csv_path, encoding="utf-8-sig")

            # 컬럼명 통일
            df = df.rename(columns={"Datetime": "일시", "Tide_Level": "실측조위"})
            df["일시"] = pd.to_datetime(df["일시"], errors="coerce")
            df = df.dropna(subset=["일시"])

            if df.empty:
                print(f"  [{obs_code}] {name_part}: 데이터 없음 (SKIP)")
                continue

            df["일시"] = df["일시"].dt.strftime("%Y-%m-%d %H:%M:%S")

            if "KHOA예측" not in df.columns:
                df["KHOA예측"] = None

            inserted = db.insert_tide_observations(obs_code, df)
            total_inserted += inserted
            total_rows += len(df)
            print(f"  [{obs_code}] {name_part}: {len(df)}행 → {inserted}행 삽입")

        except Exception as e:
            print(f"  [{obs_code}] {name_part}: 오류 - {e}")

    if unmapped:
        print(f"\n[경고] 매핑 안 된 관측소: {unmapped}")

    print(f"\n조위 합계: {total_rows}행 처리, {total_inserted}행 신규 삽입")
    return total_inserted


def main():
    db = OceanDB()
    start = time.time()

    print("DB 현재 상태:")
    status = db.get_db_status()
    print(f"  파고 관측: {status['wave_observations_count']:,}건")
    print(f"  조위 관측: {status['tide_observations_count']:,}건")

    wave_count = load_wave_csv(db)
    tide_count = load_tide_csv(db)

    elapsed = time.time() - start
    print(f"\n{'='*70}")
    print(f"전체 완료 ({elapsed:.1f}초)")

    status = db.get_db_status()
    print(f"DB 크기: {status['file_size_mb']} MB")
    print(f"파고 관측: {status['wave_observations_count']:,}건 ({len(status['wave_latest'])}개 관측소)")
    print(f"조위 관측: {status['tide_observations_count']:,}건 ({len(status['tide_latest'])}개 관측소)")


if __name__ == "__main__":
    main()
