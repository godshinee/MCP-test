"""
CSV 파일에서 1년치 파고/조위 관측 데이터를 DB에 적재하는 스크립트.

파고 소스: oeyeondo_multitask/data/merged_by_store/ (31개 관측소)
조위 소스: waterload/0325/tide_data/alldata_2024/ (41개 관측소)
"""

import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from db_manager import OceanDB

# ── 파고 CSV ──
WAVE_CSV_DIR = Path(__file__).parent.parent / "oeyeondo_multitask" / "data" / "merged_by_store"

# ── 조위 CSV ──
TIDE_CSV_DIR = Path(r"C:\Users\ketis\PycharmProjects\waterload\0325\tide_data\alldata_2024")

# 적재 기간
DATE_START = "2024-01-01"
DATE_END = "2024-12-31 23:59:59"

# 조위 CSV 파일명 → obs_code 매핑
TIDE_NAME_TO_CODE = {
    "incheon": "DT_0001",
    "pyeongtaek": "DT_0002",
    "jeju": "DT_0004",
    "mokpo": "DT_0007",
    "seogwipo": "DT_0010",
    "gunsan": "DT_0014",
    "anheung": "DT_0017",
    "sokcho": "DT_0019",
    "yeosu": "DT_0020",
    "wando": "DT_0021",
    "chujado": "DT_0022",
    "moseulpo": "DT_0023",
    "geogedo": "DT_0024",
    "tongyoung": "DT_0025",
    "busan": "DT_0027",
    "mukho": "DT_0029",
    "hoopo": "DT_0031",
    "ulsan": "DT_0033",
    "gadeokdo": "DT_0042",
    "taean": "DT_0047",
    # 등록 관측소 외 추가 (CSV에만 존재)
    "ansan": "DT_ansan",
    "busanhangsin": "DT_busanhangsin",
    "dasan": "DT_dasan",
    "deakjukdo": "DT_deakjukdo",
    "donghae": "DT_donghae",
    "eocheongdo": "DT_eocheongdo",
    "ganghwadagyo": "DT_ganghwadagyo",
    "goheungBeolpo": "DT_goheungBeolpo",
    "gumundo": "DT_gumundo",
    "gwangyang": "DT_gwangyang",
    "heuksando": "DT_heuksando",
    "jindo": "DT_jindo",
    "masan": "DT_masan",
    "samchunpo": "DT_samchunpo",
    "seogeochado": "DT_seogeochado",
    "songdo": "DT_songdo",
    "sungsanpo": "DT_sungsanpo",
    "ulleungdo": "DT_ulleungdo",
    "yeoho": "DT_yeoho",
    "yeonggwang": "DT_yeonggwang",
    "yeongjong": "DT_yeongjong",
}


def load_wave_csv(db: OceanDB):
    """파고 CSV 적재."""
    csv_files = sorted(WAVE_CSV_DIR.glob("*.csv"))
    if not csv_files:
        print(f"파고 CSV 없음: {WAVE_CSV_DIR}")
        return

    print(f"\n{'='*70}")
    print(f"[파고] CSV {len(csv_files)}개 | 기간: {DATE_START} ~ {DATE_END}")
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

            mask = (df["일시"] >= DATE_START) & (df["일시"] <= DATE_END)
            df_year = df[mask].copy()

            if df_year.empty:
                print(f"  [{station_id}] {station_name}: 데이터 없음 (SKIP)")
                continue

            df_year["일시"] = df_year["일시"].dt.strftime("%Y-%m-%d %H:%M:%S")
            inserted = db.insert_wave_observations(station_id, df_year)
            total_inserted += inserted
            total_rows += len(df_year)
            print(f"  [{station_id}] {station_name}: {len(df_year)}행 → {inserted}행 삽입")

        except Exception as e:
            print(f"  [{station_id}] {station_name}: 오류 - {e}")

    print(f"파고 합계: {total_rows}행 처리, {total_inserted}행 신규 삽입")
    return total_inserted


def load_tide_csv(db: OceanDB):
    """조위 CSV 적재."""
    csv_files = sorted(TIDE_CSV_DIR.glob("*.csv"))
    if not csv_files:
        print(f"조위 CSV 없음: {TIDE_CSV_DIR}")
        return

    print(f"\n{'='*70}")
    print(f"[조위] CSV {len(csv_files)}개 | 기간: {DATE_START} ~ {DATE_END}")
    print(f"{'='*70}")

    total_inserted = 0
    total_rows = 0

    for csv_path in csv_files:
        fname = csv_path.stem.replace("_2024", "")  # e.g., "incheon"
        obs_code = TIDE_NAME_TO_CODE.get(fname, f"DT_{fname}")

        try:
            df = pd.read_csv(csv_path, encoding="utf-8-sig")

            # 컬럼명 통일: Datetime → 일시, Tide_Level → 실측조위
            df = df.rename(columns={"Datetime": "일시", "Tide_Level": "실측조위"})
            df["일시"] = pd.to_datetime(df["일시"], errors="coerce")
            df = df.dropna(subset=["일시"])

            mask = (df["일시"] >= DATE_START) & (df["일시"] <= DATE_END)
            df_year = df[mask].copy()

            if df_year.empty:
                print(f"  [{obs_code}] {fname}: 데이터 없음 (SKIP)")
                continue

            df_year["일시"] = df_year["일시"].dt.strftime("%Y-%m-%d %H:%M:%S")

            # KHOA예측 컬럼이 없으면 None으로 추가
            if "KHOA예측" not in df_year.columns:
                df_year["KHOA예측"] = None

            inserted = db.insert_tide_observations(obs_code, df_year)
            total_inserted += inserted
            total_rows += len(df_year)
            print(f"  [{obs_code}] {fname}: {len(df_year)}행 → {inserted}행 삽입")

        except Exception as e:
            print(f"  [{obs_code}] {fname}: 오류 - {e}")

    print(f"조위 합계: {total_rows}행 처리, {total_inserted}행 신규 삽입")
    return total_inserted


def main():
    db = OceanDB()
    start = time.time()

    load_wave_csv(db)
    load_tide_csv(db)

    elapsed = time.time() - start
    print(f"\n{'='*70}")
    print(f"전체 완료 ({elapsed:.1f}초)")

    status = db.get_db_status()
    print(f"DB 크기: {status['file_size_mb']} MB")
    print(f"파고 관측: {status['wave_observations_count']}건 ({len(status['wave_latest'])}개 관측소)")
    print(f"조위 관측: {status['tide_observations_count']}건 ({len(status['tide_latest'])}개 관측소)")


if __name__ == "__main__":
    main()
