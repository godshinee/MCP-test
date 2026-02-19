"""
Wave & Tide Prediction MCP Server
===================================
파도(유의파고) 및 조위 예측을 위한 MCP 서버.

제공 도구:
  [파고 예측]
  - list_stations: 파고 관측소 목록 조회
  - get_station_data: 파고 관측 데이터 조회
  - get_wave_statistics: 파고 통계 분석
  - predict_wave_height: EMD-TimesNet 모델로 6시간 후 파고 예측
  - get_realtime_data: 기상청 API 실시간 파고 데이터 조회
  - predict_wave_realtime: LSTM-Transformer 파고 예측 (6h/12h/24h)

  [조위 예측]
  - list_tide_stations: 조위 관측소 목록 조회 (5개 해역 그룹)
  - get_tide_data: KHOA API 실시간 조위 데이터 조회
  - predict_tide: ConvLSTM 모델로 24시간 조위 예측 (실측/KHOA 비교용)
  - predict_tide_from: 특정 시점 기준 미래 24시간 조위 순수 예측
  - compare_tide_predictions: 실측 vs KHOA예측 vs 모델예측 비교

실행:
  set KMA_API_KEY=your_api_key_here
  set KHOA_API_KEY=your_khoa_key_here
  python mcp_server.py
"""

import json
import logging
import os
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import requests
import joblib
from mcp.server.fastmcp import FastMCP

from db_manager import OceanDB

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 경로 설정
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data" / "single_station"
MODEL_DIR = BASE_DIR / "6h_singlestep" / "models"
CHECKPOINT_PATH = MODEL_DIR / "emd_timesnet_optimized_6h.pth"
LSTM_TRANSFORMER_CKPT = (
    BASE_DIR / "models" / "LSTM_Transformer" / "saved_models" / "lstm_transformer.pth"
)

# ---------------------------------------------------------------------------
# 기상청 API 설정 (파고)
# ---------------------------------------------------------------------------
KMA_API_KEY = os.environ.get("KMA_API_KEY", "")
KMA_BUOY_RANGE_URL = "https://apihub.kma.go.kr/api/typ01/url/kma_buoy2.php"
KMA_BUOY_SINGLE_URL = "https://apihub.kma.go.kr/api/typ01/url/kma_buoy.php"

# ---------------------------------------------------------------------------
# KHOA API 설정 (조위)
# ---------------------------------------------------------------------------
KHOA_API_KEY = os.environ.get("KHOA_API_KEY", "29ad27d2c5e298a71b0b9534a03490b478087dfbffe3fa97bb26b81010379307")
KHOA_TIDE_URL = "https://apis.data.go.kr/1192136/surveyTideLevel/GetSurveyTideLevelApiService"

# 조위 모델/스케일러 경로
TIDE_MODEL_DIR = Path(r"C:\Users\ketis\PycharmProjects\waterload\0325\pth_group_final")
TIDE_SCALER_DIR = Path(r"C:\Users\ketis\PycharmProjects\waterload\0325\scaler_group_final")

# 그룹별 모델 설정 (파일명, input_size)
TIDE_GROUP_MODEL_CONFIG = {
    1: {"model_file": "group1_no_period.pth", "scaler_file": "group1_no_period.save", "input_size": 1},
    2: {"model_file": "group2_with_period.pth", "scaler_file": "group2_with_period.save", "input_size": 3},
    3: {"model_file": "group3_with_period.pth", "scaler_file": "group3_with_period.save", "input_size": 3},
    4: {"model_file": "group4_with_period.pth", "scaler_file": "group4_with_period.save", "input_size": 3},
    5: {"model_file": "group5_with_period.pth", "scaler_file": "group5_with_period.save", "input_size": 3},
}

# ---------------------------------------------------------------------------
# MCP 서버 생성
# ---------------------------------------------------------------------------
mcp = FastMCP(
    "WaveTidePrediction",
    instructions=(
        "한국 해양 관측소의 유의파고 및 조위를 조회하고 예측하는 서버입니다.\n\n"
        "[파고 예측]\n"
        "- EMD-TimesNet: 6시간 후 파고 예측\n"
        "- LSTM-Transformer: 6h/12h/24h 시간별 파고 예측 (KMA_API_KEY 필요)\n\n"
        "[조위 예측]\n"
        "- ConvLSTM: 24시간 시간별 조위 예측\n"
        "- 5개 해역 그룹별 모델 (동해/남해동부/남해서부/서해중부/서해북부)\n"
        "- KHOA API로 실시간 데이터 조회 및 예측 비교"
    ),
)

# ---------------------------------------------------------------------------
# DB 싱글톤
# ---------------------------------------------------------------------------
_ocean_db: Optional[OceanDB] = None


def _get_db() -> OceanDB:
    """OceanDB 싱글톤 반환."""
    global _ocean_db
    if _ocean_db is None:
        _ocean_db = OceanDB()
    return _ocean_db


# ---------------------------------------------------------------------------
# 데이터 유틸리티 (파고)
# ---------------------------------------------------------------------------
STATION_INFO = {
    "22101": {"name": "Deokjeokdo", "name_kr": "덕적도", "lat": 37.236, "lon": 126.019, "depth": 30},
    "22108": {"name": "Oeyeondo", "name_kr": "외연도", "lat": 36.25, "lon": 125.75, "depth": 45},
    "22183": {"name": "Sinan", "name_kr": "신안", "lat": 34.767, "lon": 125.767, "depth": 30},
}

# ---------------------------------------------------------------------------
# 조위 관측소 정보 (5개 해역 그룹)
# ---------------------------------------------------------------------------
TIDE_STATION_INFO = {
    # Group 1: 동해 (저진폭)
    "DT_0012": {"name_kr": "속초", "lat": 38.207, "lon": 128.594, "group": 1, "region": "동해"},
    "DT_0006": {"name_kr": "묵호", "lat": 37.550, "lon": 129.117, "group": 1, "region": "동해"},
    "DT_0011": {"name_kr": "후포", "lat": 36.678, "lon": 129.453, "group": 1, "region": "동해"},
    "DT_0091": {"name_kr": "포항", "lat": 36.050, "lon": 129.378, "group": 1, "region": "동해"},
    "DT_0020": {"name_kr": "울산", "lat": 35.494, "lon": 129.387, "group": 1, "region": "동해"},
    "DT_0013": {"name_kr": "울릉도", "lat": 37.48, "lon": 130.9, "group": 1, "region": "동해"},
    "DT_0039": {"name_kr": "왕돌초", "lat": 36.6, "lon": 129.8, "group": 1, "region": "동해"},
    # Group 2: 남해동부 (중진폭)
    "DT_0005": {"name_kr": "부산", "lat": 35.096, "lon": 129.036, "group": 2, "region": "남해동부"},
    "DT_0063": {"name_kr": "가덕도", "lat": 35.022, "lon": 128.809, "group": 2, "region": "남해동부"},
    "DT_0014": {"name_kr": "통영", "lat": 34.828, "lon": 128.434, "group": 2, "region": "남해동부"},
    "DT_0029": {"name_kr": "거제도", "lat": 34.801, "lon": 128.604, "group": 2, "region": "남해동부"},
    "DT_0054": {"name_kr": "진해", "lat": 35.1, "lon": 128.7, "group": 2, "region": "남해동부"},
    "DT_0056": {"name_kr": "부산항신항", "lat": 35.07, "lon": 128.8, "group": 2, "region": "남해동부"},
    "DT_0061": {"name_kr": "삼천포", "lat": 34.9, "lon": 128.1, "group": 2, "region": "남해동부"},
    "DT_0062": {"name_kr": "마산", "lat": 35.2, "lon": 128.6, "group": 2, "region": "남해동부"},
    # Group 3: 남해서부 (중진폭)
    "DT_0004": {"name_kr": "제주", "lat": 33.527, "lon": 126.543, "group": 3, "region": "남해서부"},
    "DT_0010": {"name_kr": "서귀포", "lat": 33.240, "lon": 126.562, "group": 3, "region": "남해서부"},
    "DT_0023": {"name_kr": "모슬포", "lat": 33.214, "lon": 126.251, "group": 3, "region": "남해서부"},
    "DT_0021": {"name_kr": "추자도", "lat": 33.957, "lon": 126.301, "group": 3, "region": "남해서부"},
    "DT_0027": {"name_kr": "완도", "lat": 34.315, "lon": 126.755, "group": 3, "region": "남해서부"},
    "DT_0007": {"name_kr": "목포", "lat": 34.779, "lon": 126.376, "group": 3, "region": "남해서부"},
    "DT_0016": {"name_kr": "여수", "lat": 34.747, "lon": 127.766, "group": 3, "region": "남해서부"},
    "DT_0022": {"name_kr": "성산포", "lat": 33.46, "lon": 126.93, "group": 3, "region": "남해서부"},
    "DT_0026": {"name_kr": "고흥발포", "lat": 34.5, "lon": 127.3, "group": 3, "region": "남해서부"},
    "DT_0028": {"name_kr": "진도", "lat": 34.48, "lon": 126.32, "group": 3, "region": "남해서부"},
    "DT_0031": {"name_kr": "거문도", "lat": 34.03, "lon": 127.31, "group": 3, "region": "남해서부"},
    "DT_0035": {"name_kr": "흑산도", "lat": 34.68, "lon": 125.43, "group": 3, "region": "남해서부"},
    "DT_0049": {"name_kr": "광양", "lat": 34.9, "lon": 127.7, "group": 3, "region": "남해서부"},
    "DT_0092": {"name_kr": "여호항", "lat": 34.5, "lon": 127.5, "group": 3, "region": "남해서부"},
    "DT_0094": {"name_kr": "서거차도", "lat": 34.1, "lon": 126.0, "group": 3, "region": "남해서부"},
    # Group 4: 서해중부 (고진폭)
    "DT_0018": {"name_kr": "군산", "lat": 35.975, "lon": 126.562, "group": 4, "region": "서해중부"},
    "DT_0025": {"name_kr": "보령", "lat": 36.408, "lon": 126.487, "group": 4, "region": "서해중부"},
    "DT_0050": {"name_kr": "태안", "lat": 36.913, "lon": 126.142, "group": 4, "region": "서해중부"},
    "DT_0067": {"name_kr": "안흥", "lat": 36.674, "lon": 126.131, "group": 4, "region": "서해중부"},
    "DT_0003": {"name_kr": "영광", "lat": 35.27, "lon": 126.42, "group": 4, "region": "서해중부"},
    "DT_0017": {"name_kr": "대산", "lat": 36.98, "lon": 126.35, "group": 4, "region": "서해중부"},
    "DT_0024": {"name_kr": "장항", "lat": 36.0, "lon": 126.69, "group": 4, "region": "서해중부"},
    "DT_0037": {"name_kr": "어청도", "lat": 36.12, "lon": 125.58, "group": 4, "region": "서해중부"},
    "DT_0042": {"name_kr": "교본초", "lat": 36.5, "lon": 126.0, "group": 3, "region": "서해중부"},  # range~288, mean~141 → G3 스케일
    "DT_0051": {"name_kr": "서천마량", "lat": 36.1, "lon": 126.5, "group": 4, "region": "서해중부"},
    # Group 5: 서해북부 (초고진폭)
    "DT_0001": {"name_kr": "인천", "lat": 37.452, "lon": 126.592, "group": 5, "region": "서해북부"},
    "DT_0002": {"name_kr": "평택", "lat": 36.967, "lon": 126.823, "group": 5, "region": "서해북부"},
    "DT_0043": {"name_kr": "영흥도", "lat": 37.258, "lon": 126.428, "group": 5, "region": "서해북부"},
    "DT_0008": {"name_kr": "안산", "lat": 37.3, "lon": 126.7, "group": 5, "region": "서해북부"},
    "DT_0032": {"name_kr": "강화대교", "lat": 37.73, "lon": 126.53, "group": 4, "region": "서해북부"},  # range~535, mean~304 → G4 스케일
    "DT_0044": {"name_kr": "영종대교", "lat": 37.55, "lon": 126.6, "group": 5, "region": "서해북부"},
    "DT_0052": {"name_kr": "인천송도", "lat": 37.38, "lon": 126.65, "group": 5, "region": "서해북부"},
    "DT_0059": {"name_kr": "백령도", "lat": 37.97, "lon": 124.72, "group": 5, "region": "서해북부"},
    "DT_0060": {"name_kr": "연평도", "lat": 37.67, "lon": 125.7, "group": 5, "region": "서해북부"},
    "DT_0064": {"name_kr": "교동대교", "lat": 37.78, "lon": 126.3, "group": 5, "region": "서해북부"},
    "DT_0065": {"name_kr": "덕적도", "lat": 37.24, "lon": 126.02, "group": 5, "region": "서해북부"},
    "DT_0066": {"name_kr": "향화도", "lat": 37.1, "lon": 126.3, "group": 4, "region": "서해북부"},  # range~563, mean~316 → G4 스케일
    "DT_0093": {"name_kr": "소무의도", "lat": 37.4, "lon": 126.4, "group": 5, "region": "서해북부"},
}

# 그룹별 특성
TIDE_GROUP_INFO = {
    1: {"name": "동해", "characteristic": "저진폭", "tide_range": "~100cm"},
    2: {"name": "남해동부", "characteristic": "중진폭", "tide_range": "~300cm"},
    3: {"name": "남해서부", "characteristic": "중진폭", "tide_range": "~550cm"},
    4: {"name": "서해중부", "characteristic": "고진폭", "tide_range": "~860cm"},
    5: {"name": "서해북부", "characteristic": "초고진폭", "tide_range": "~1000cm"},
}


def _load_station_df(station_id: str) -> pd.DataFrame:
    """관측소 CSV 데이터를 로드하고 전처리한다."""
    csv_files = list(DATA_DIR.glob(f"{station_id}_*.csv"))
    if not csv_files:
        raise FileNotFoundError(f"관측소 {station_id}에 해당하는 CSV 파일이 없습니다.")

    df = pd.read_csv(csv_files[0], encoding="utf-8-sig")
    df["일시"] = pd.to_datetime(df["일시"])
    df = df.sort_values("일시").reset_index(drop=True)

    # 풍속 성분 분해
    wind_speed = df["풍속(m/s)"]
    wind_dir_rad = np.deg2rad(df["풍향(deg)"])
    df["wind_u"] = -wind_speed * np.sin(wind_dir_rad)
    df["wind_v"] = -wind_speed * np.cos(wind_dir_rad)
    df["significant_wave_height"] = df["유의파고(m)"]
    df["wave_period"] = df["파주기(sec)"]

    return df


# ---------------------------------------------------------------------------
# KMA 실시간 데이터 클라이언트
# ---------------------------------------------------------------------------

class KMAClient:
    """기상청 해양관측 API 클라이언트 (캐시 + 기간 조회)."""

    CACHE_TTL = 1800  # 30분
    MISSING_VALUES = {-99.0, -99, 9999.9, -999.0}

    # kma_buoy2 응답 컬럼 순서 (help=1 참조)
    RAW_COLUMNS = [
        "TM", "STN", "WD1", "WS1", "WS1_GST", "WD2", "WS2", "WS2_GST",
        "PA", "HM", "TA", "TW", "WH_MAX", "WH_SIG", "WH_AVE", "WP", "WO",
    ]

    def __init__(self, api_key: str):
        self.api_key = api_key
        self._cache: dict[str, tuple[float, pd.DataFrame]] = {}

    def _parse_response(self, text: str, station_id: str) -> pd.DataFrame:
        """기상청 텍스트 응답을 파싱하여 DataFrame으로 변환."""
        rows: list[list[str]] = []
        for line in text.strip().splitlines():
            line = line.strip()
            # 헤더/주석 라인 건너뛰기
            if not line or line.startswith("#") or line.startswith("="):
                continue
            parts = line.split(",")
            if len(parts) < len(self.RAW_COLUMNS):
                continue
            # 첫 필드가 숫자(타임스탬프)인지 확인
            try:
                int(parts[0].strip())
            except ValueError:
                continue
            rows.append([p.strip() for p in parts[: len(self.RAW_COLUMNS)]])

        if not rows:
            return pd.DataFrame()

        df = pd.DataFrame(rows, columns=self.RAW_COLUMNS)

        # 해당 관측소만 필터링
        df = df[df["STN"] == str(station_id)].copy()
        if df.empty:
            return pd.DataFrame()

        # 숫자형 변환
        num_cols = [c for c in self.RAW_COLUMNS if c not in ("TM", "STN")]
        for col in num_cols:
            df[col] = pd.to_numeric(df[col], errors="coerce")

        # 결측값(-99, 9999.9 등) NaN 처리
        for col in num_cols:
            df[col] = df[col].where(~df[col].isin(self.MISSING_VALUES))

        # 컬럼 매핑 → 표준 이름
        col_map = {
            "TM": "일시",
            "WH_SIG": "유의파고(m)",
            "WH_MAX": "최대파고(m)",
            "WP": "파주기(sec)",
            "WO": "파향(deg)",
            "WS1": "풍속(m/s)",
            "WD1": "풍향(deg)",
            "TW": "수온(°C)",
        }
        df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})

        # 일시 파싱
        if "일시" in df.columns:
            df["일시"] = pd.to_datetime(df["일시"], format="%Y%m%d%H%M", errors="coerce")
            df = df.dropna(subset=["일시"])
            df = df.sort_values("일시").reset_index(drop=True)

        return df

    def fetch_wave_data(self, station_id: str, hours: int = 48) -> pd.DataFrame:
        """station_id 관측소의 최근 hours시간 데이터를 DataFrame으로 반환.

        조회 순서: 메모리 캐시 → DB 캐시(커버리지 80%↑) → API 호출 → DB 저장.
        """
        cache_key = f"{station_id}_{hours}"
        if cache_key in self._cache:
            ts, cached_df = self._cache[cache_key]
            if time.time() - ts < self.CACHE_TTL:
                return cached_df

        now = datetime.utcnow() + timedelta(hours=9)  # KST
        start_dt = now - timedelta(hours=hours)
        start_iso = start_dt.strftime("%Y-%m-%d %H:%M:%S")
        end_iso = now.strftime("%Y-%m-%d %H:%M:%S")

        # --- DB 캐시 체크 ---
        try:
            db = _get_db()
            coverage = db.get_wave_obs_coverage(station_id, start_iso, end_iso)
            if coverage >= 0.8:
                db_df = db.get_wave_observations(station_id, start_iso, end_iso)
                if not db_df.empty:
                    df = self._postprocess(db_df)
                    self._cache[cache_key] = (time.time(), df)
                    logger.debug("DB 캐시 사용: %s (커버리지 %.0f%%)", station_id, coverage * 100)
                    return df
        except Exception as exc:
            logger.debug("DB 캐시 조회 실패 (폴백): %s", exc)

        # --- API 호출 ---
        tm2 = now.strftime("%Y%m%d%H%M")
        tm1 = start_dt.strftime("%Y%m%d%H%M")

        params = {
            "tm1": tm1,
            "tm2": tm2,
            "stn": station_id,
            "authKey": self.api_key,
        }

        try:
            resp = requests.get(KMA_BUOY_RANGE_URL, params=params, timeout=30)
            resp.raise_for_status()
            text = resp.text
        except Exception as exc:
            logger.warning("KMA API 호출 실패: %s", exc)
            return pd.DataFrame()

        df = self._parse_response(text, station_id)

        if df.empty:
            return df

        df = self._postprocess(df)

        # --- DB 저장 (비동기적으로 실패해도 무관) ---
        try:
            db = _get_db()
            db.insert_wave_observations(station_id, df)
        except Exception as exc:
            logger.debug("DB 저장 실패 (무시): %s", exc)

        self._cache[cache_key] = (time.time(), df)
        return df

    def _postprocess(self, df: pd.DataFrame) -> pd.DataFrame:
        """공통 후처리: 보간, 풍속 분해, significant_wave_height 컬럼 추가."""
        num_cols = ["유의파고(m)", "최대파고(m)", "파주기(sec)", "풍속(m/s)", "풍향(deg)", "수온(°C)"]
        for col in num_cols:
            if col in df.columns:
                df[col] = df[col].interpolate(method="linear", limit_direction="both")

        if "풍속(m/s)" in df.columns and "풍향(deg)" in df.columns:
            wind_speed = df["풍속(m/s)"]
            wind_dir_rad = np.deg2rad(df["풍향(deg)"])
            df["wind_u"] = -wind_speed * np.sin(wind_dir_rad)
            df["wind_v"] = -wind_speed * np.cos(wind_dir_rad)

        if "유의파고(m)" in df.columns:
            df["significant_wave_height"] = df["유의파고(m)"]

        return df


# ---------------------------------------------------------------------------
# KHOA 조위 API 클라이언트
# ---------------------------------------------------------------------------

class KHOATideClient:
    """KHOA 조위관측 API 클라이언트."""

    CACHE_TTL = 1800  # 30분

    def __init__(self, api_key: str):
        self.api_key = api_key
        self._cache: dict[str, tuple[float, pd.DataFrame]] = {}

    def _parse_xml_response(self, xml_text: str) -> list[dict]:
        """XML 응답을 파싱하여 레코드 리스트로 변환."""
        records = []
        try:
            root = ET.fromstring(xml_text)
            items = root.findall(".//item")
            for item in items:
                record = {child.tag: child.text for child in item}
                records.append(record)
        except ET.ParseError:
            pass
        return records

    def fetch_tide_data(self, obs_code: str, start_date: str, days: int = 4) -> pd.DataFrame:
        """
        조위 관측소의 데이터를 조회.

        조회 순서: 메모리 캐시 → DB 캐시(커버리지 80%↑) → API 호출 → DB 저장.

        Args:
            obs_code: 관측소 코드 (예: "DT_0001")
            start_date: 시작 날짜 (YYYYMMDD)
            days: 조회 일수

        Returns:
            DataFrame with columns: [일시, 실측조위, KHOA예측]
        """
        cache_key = f"{obs_code}_{start_date}_{days}"
        if cache_key in self._cache:
            ts, cached_df = self._cache[cache_key]
            if time.time() - ts < self.CACHE_TTL:
                return cached_df

        base_date = datetime.strptime(start_date, "%Y%m%d")
        end_date = base_date + timedelta(days=days)
        start_iso = base_date.strftime("%Y-%m-%d 00:00:00")
        end_iso = end_date.strftime("%Y-%m-%d 00:00:00")

        # --- DB 캐시 체크 ---
        try:
            db = _get_db()
            coverage = db.get_tide_obs_coverage(obs_code, start_iso, end_iso)
            if coverage >= 0.8:
                db_df = db.get_tide_observations(obs_code, start_iso, end_iso)
                if not db_df.empty:
                    self._cache[cache_key] = (time.time(), db_df)
                    logger.debug("DB 캐시 사용 (조위): %s (커버리지 %.0f%%)", obs_code, coverage * 100)
                    return db_df
        except Exception as exc:
            logger.debug("DB 캐시 조회 실패 (폴백): %s", exc)

        # --- API 호출 ---
        all_records = []

        for day_offset in range(days):
            req_date = (base_date + timedelta(days=day_offset)).strftime("%Y%m%d")
            for page_no in range(1, 20):
                params = {
                    "serviceKey": self.api_key,
                    "obsCode": obs_code,
                    "reqDate": req_date,
                    "resultType": "xml",
                    "pageNo": str(page_no),
                    "numOfRows": "100",
                }
                try:
                    resp = requests.get(KHOA_TIDE_URL, params=params, timeout=30)
                    records = self._parse_xml_response(resp.text)
                    if not records:
                        break
                    all_records.extend(records)
                except Exception as exc:
                    logger.warning("KHOA API 호출 실패: %s", exc)
                    break
                time.sleep(0.03)

        if not all_records:
            return pd.DataFrame()

        df = pd.DataFrame(all_records)
        df["일시"] = pd.to_datetime(df["obsrvnDt"])
        df["실측조위"] = pd.to_numeric(df["bscTdlvHgt"], errors="coerce")
        df["KHOA예측"] = pd.to_numeric(df["tdlvHgt"], errors="coerce")

        df = df.sort_values("일시").drop_duplicates(subset=["일시"]).reset_index(drop=True)
        df = df.dropna(subset=["실측조위"])

        # 정시 데이터 추출 (결측 시 ±30분 내 가장 가까운 관측값으로 대체)
        df_exact = df[df["일시"].dt.minute == 0].copy()
        exact_hours = set(df_exact["일시"].dt.floor("h"))

        # 전체 시간 범위에서 정시 목록 생성
        if not df.empty:
            min_hour = df["일시"].min().floor("h")
            max_hour = df["일시"].max().floor("h")
            all_hours = pd.date_range(min_hour, max_hour, freq="h")

            # 결측 정시를 가장 가까운 분 단위 관측값으로 채움
            missing_hours = [h for h in all_hours if h not in exact_hours]
            if missing_hours and len(df) > 0:
                fill_rows = []
                for target_hour in missing_hours:
                    window = df[
                        (df["일시"] >= target_hour - timedelta(minutes=30)) &
                        (df["일시"] < target_hour + timedelta(minutes=30))
                    ]
                    if not window.empty:
                        # 정시에 가장 가까운 관측값 선택
                        idx = (window["일시"] - target_hour).abs().idxmin()
                        row = window.loc[idx].copy()
                        row["일시"] = target_hour
                        fill_rows.append(row)
                if fill_rows:
                    df_fill = pd.DataFrame(fill_rows)
                    df_exact = pd.concat([df_exact, df_fill], ignore_index=True)

        df_exact = df_exact.sort_values("일시").drop_duplicates(subset=["일시"]).reset_index(drop=True)

        result = df_exact[["일시", "실측조위", "KHOA예측"]]

        # --- DB 저장 ---
        try:
            db = _get_db()
            db.insert_tide_observations(obs_code, result)
        except Exception as exc:
            logger.debug("DB 저장 실패 (무시): %s", exc)

        self._cache[cache_key] = (time.time(), result)
        return result


# ---------------------------------------------------------------------------
# ConvLSTM 조위 예측 모델 정의
# ---------------------------------------------------------------------------

def _define_convlstm():
    """ConvLSTM 모델 정의 (지연 import)."""
    import torch
    import torch.nn as nn

    class ConvLSTM_PatternOnly(nn.Module):
        def __init__(self, input_size=3, hidden_size=128, num_layers=2, dropout=0.3, future_steps=24):
            super(ConvLSTM_PatternOnly, self).__init__()
            self.future_steps = future_steps
            self.conv1 = nn.Conv1d(in_channels=input_size, out_channels=32, kernel_size=3, stride=1, padding=1)
            self.conv2 = nn.Conv1d(in_channels=32, out_channels=64, kernel_size=3, stride=1, padding=1)
            self.encoder_lstm = nn.LSTM(
                input_size=64, hidden_size=hidden_size, num_layers=num_layers,
                batch_first=True, dropout=dropout
            )
            self.decoder_lstm = nn.LSTM(
                input_size=1, hidden_size=hidden_size, num_layers=num_layers,
                batch_first=True, dropout=dropout
            )
            self.fc = nn.Linear(hidden_size, 1)

        def forward(self, x):
            batch_size = x.size(0)
            x = x.permute(0, 2, 1)
            x = torch.relu(self.conv1(x))
            x = torch.relu(self.conv2(x))
            x = x.permute(0, 2, 1)
            _, (h_n, c_n) = self.encoder_lstm(x)
            decoder_input = torch.zeros(batch_size, 1, 1).to(x.device)
            outputs = []
            for _ in range(self.future_steps):
                output, (h_n, c_n) = self.decoder_lstm(decoder_input, (h_n, c_n))
                pred = self.fc(output[:, -1, :]).unsqueeze(1)
                outputs.append(pred)
                decoder_input = pred
            outputs = torch.cat(outputs, dim=1)
            return outputs.squeeze(-1)

    return ConvLSTM_PatternOnly


# ---------------------------------------------------------------------------
# LSTM-Transformer 모델 정의
# ---------------------------------------------------------------------------

def _define_lstm_transformer():
    """모듈 레벨에서 torch를 import하지 않도록 지연 정의."""
    import torch
    import torch.nn as nn

    class LSTMTransformer_MultiTask(nn.Module):
        def __init__(self, seq_len=48, enc_in=3, d_model=128, nhead=4,
                     num_layers=1, dim_ffn=256, dropout=0.4,
                     lstm_hidden=32, lstm_layers=1):
            super().__init__()
            self.seq_len = seq_len
            self.d_model = d_model

            self.lstm = nn.LSTM(
                input_size=enc_in,
                hidden_size=lstm_hidden,
                num_layers=lstm_layers,
                batch_first=True,
                dropout=dropout if lstm_layers > 1 else 0,
                bidirectional=True,
            )
            self.lstm_proj = nn.Linear(lstm_hidden * 2, d_model)
            self.pos_encoding = nn.Parameter(
                torch.randn(1, seq_len, d_model) * 0.1
            )

            encoder_layer = nn.TransformerEncoderLayer(
                d_model=d_model,
                nhead=nhead,
                dim_feedforward=dim_ffn,
                dropout=dropout,
                batch_first=True,
            )
            self.transformer = nn.TransformerEncoder(encoder_layer, num_layers=num_layers)
            self.norm = nn.LayerNorm(d_model)

            self.fc_shared = nn.Linear(d_model, d_model // 2)
            self.relu = nn.ReLU()
            self.dropout = nn.Dropout(dropout)

            self.fc_6h = nn.Linear(d_model // 2, 6)
            self.fc_12h = nn.Linear(d_model // 2, 12)
            self.fc_24h = nn.Linear(d_model // 2, 24)

        def forward(self, x):
            lstm_out, _ = self.lstm(x)
            x = self.lstm_proj(lstm_out)
            x = x + self.pos_encoding

            x = self.transformer(x)
            x = self.norm(x)
            x = x[:, -1, :]

            shared = self.fc_shared(x)
            shared = self.relu(shared)
            shared = self.dropout(shared)

            return {
                "6h": self.fc_6h(shared),
                "12h": self.fc_12h(shared),
                "24h": self.fc_24h(shared),
            }

    return LSTMTransformer_MultiTask


# ---------------------------------------------------------------------------
# Lazy 로딩 싱글톤
# ---------------------------------------------------------------------------

_lstm_transformer_cache: dict = {}
_kma_client_instance: Optional[KMAClient] = None
_khoa_client_instance: Optional[KHOATideClient] = None
_tide_model_cache: dict[int, dict] = {}  # group -> {model, scaler}


def _get_khoa_client() -> KHOATideClient:
    """KHOATideClient 싱글톤 반환."""
    global _khoa_client_instance
    if _khoa_client_instance is None:
        _khoa_client_instance = KHOATideClient(KHOA_API_KEY)
    return _khoa_client_instance


def _get_tide_model(group: int) -> dict:
    """그룹별 조위 예측 모델과 스케일러를 lazy-load하여 캐시."""
    if group in _tide_model_cache:
        return _tide_model_cache[group]

    import torch
    import warnings
    warnings.filterwarnings("ignore")

    config = TIDE_GROUP_MODEL_CONFIG.get(group)
    if config is None:
        raise FileNotFoundError(f"그룹 {group}에 대한 모델 설정이 없습니다.")

    model_path = TIDE_MODEL_DIR / config["model_file"]
    scaler_path = TIDE_SCALER_DIR / config["scaler_file"]
    input_size = config["input_size"]

    if not model_path.exists():
        raise FileNotFoundError(f"모델 파일을 찾을 수 없습니다: {model_path}")
    if not scaler_path.exists():
        raise FileNotFoundError(f"스케일러 파일을 찾을 수 없습니다: {scaler_path}")

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    ConvLSTM_PatternOnly = _define_convlstm()
    model = ConvLSTM_PatternOnly(input_size=input_size, future_steps=24).to(device)
    ckpt = torch.load(model_path, map_location=device, weights_only=False)
    model.load_state_dict(ckpt["model_state_dict"])
    model.eval()

    scaler = joblib.load(scaler_path)

    _tide_model_cache[group] = {
        "model": model,
        "scaler": scaler,
        "device": device,
        "input_size": input_size,
    }
    return _tide_model_cache[group]


def _get_kma_client() -> KMAClient:
    """KMAClient 싱글톤 반환."""
    global _kma_client_instance
    if _kma_client_instance is None:
        _kma_client_instance = KMAClient(KMA_API_KEY)
    return _kma_client_instance


def _get_lstm_transformer():
    """LSTM-Transformer 모델, scaler_X, scaler_y를 lazy-load하여 캐시."""
    if _lstm_transformer_cache:
        return _lstm_transformer_cache

    import torch

    if not LSTM_TRANSFORMER_CKPT.exists():
        raise FileNotFoundError(
            f"LSTM-Transformer 체크포인트를 찾을 수 없습니다: {LSTM_TRANSFORMER_CKPT}"
        )

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ckpt = torch.load(LSTM_TRANSFORMER_CKPT, map_location=device, weights_only=False)

    LSTMTransformer_MultiTask = _define_lstm_transformer()
    model = LSTMTransformer_MultiTask(
        seq_len=48,
        enc_in=3,
        d_model=128,
        nhead=4,
        num_layers=1,
        dim_ffn=256,
        dropout=0.4,
        lstm_hidden=32,
        lstm_layers=1,
    ).to(device)
    model.load_state_dict(ckpt["model_state"])
    model.eval()

    _lstm_transformer_cache["model"] = model
    _lstm_transformer_cache["scaler_X"] = ckpt["scaler_X"]
    _lstm_transformer_cache["scaler_y"] = ckpt["scaler_y"]
    _lstm_transformer_cache["device"] = device
    return _lstm_transformer_cache


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@mcp.tool()
def list_stations() -> str:
    """사용 가능한 해양 관측소 목록을 반환합니다."""
    results = []
    for sid, info in STATION_INFO.items():
        csv_files = list(DATA_DIR.glob(f"{sid}_*.csv"))
        has_data = len(csv_files) > 0
        results.append({
            "station_id": sid,
            "name": info["name"],
            "name_kr": info["name_kr"],
            "latitude": info["lat"],
            "longitude": info["lon"],
            "depth_m": info["depth"],
            "data_available": has_data,
        })
    return json.dumps(results, ensure_ascii=False, indent=2)


@mcp.tool()
def get_station_data(
    station_id: str,
    last_hours: int = 24,
    columns: Optional[str] = None,
) -> str:
    """관측소의 최근 관측 데이터를 조회합니다.

    Args:
        station_id: 관측소 ID (예: "22108")
        last_hours: 최근 몇 시간의 데이터를 조회할지 (기본 24)
        columns: 조회할 컬럼 (쉼표 구분). 미지정 시 주요 컬럼만 반환.
    """
    df = _load_station_df(station_id)
    df = df.tail(last_hours)

    if columns:
        cols = [c.strip() for c in columns.split(",")]
    else:
        cols = ["일시", "유의파고(m)", "최대파고(m)", "풍속(m/s)", "풍향(deg)", "파주기(sec)", "수온(°C)"]

    available_cols = [c for c in cols if c in df.columns]
    result = df[available_cols].copy()
    result["일시"] = result["일시"].astype(str)

    return result.to_json(orient="records", force_ascii=False, indent=2)


@mcp.tool()
def get_wave_statistics(station_id: str) -> str:
    """관측소의 유의파고 통계 요약을 반환합니다.

    Args:
        station_id: 관측소 ID (예: "22108")
    """
    df = _load_station_df(station_id)
    wave = df["유의파고(m)"].dropna()

    stats = {
        "station_id": station_id,
        "station_name": STATION_INFO.get(station_id, {}).get("name_kr", "Unknown"),
        "total_records": int(len(df)),
        "date_range": {
            "start": str(df["일시"].min()),
            "end": str(df["일시"].max()),
        },
        "wave_height_m": {
            "mean": round(float(wave.mean()), 3),
            "std": round(float(wave.std()), 3),
            "min": round(float(wave.min()), 3),
            "max": round(float(wave.max()), 3),
            "median": round(float(wave.median()), 3),
            "percentile_90": round(float(wave.quantile(0.90)), 3),
            "percentile_95": round(float(wave.quantile(0.95)), 3),
            "percentile_99": round(float(wave.quantile(0.99)), 3),
        },
        "missing_ratio": round(float(df["유의파고(m)"].isna().mean()), 4),
    }
    return json.dumps(stats, ensure_ascii=False, indent=2)


@mcp.tool()
def predict_wave_height(station_id: str = "22108") -> str:
    """EMD-TimesNet 모델을 사용하여 6시간 후 유의파고를 예측합니다.

    데이터의 마지막 24시간을 입력으로 사용하여 6시간 후의 유의파고(m)를 예측합니다.
    모델: EMD-TimesNet Optimized (R²=0.9339)

    Args:
        station_id: 관측소 ID (기본값 "22108" 외연도, 학습에 사용된 관측소)
    """
    import torch
    import torch.nn as nn
    from sklearn.preprocessing import StandardScaler

    # ------ 모델 아키텍처 (임베딩) ------

    class Inception_Block_V1(nn.Module):
        def __init__(self, in_channels, out_channels, num_kernels=3):
            super().__init__()
            self.kernels = nn.ModuleList([
                nn.Conv2d(in_channels, out_channels, kernel_size=2 * i + 1, padding=i)
                for i in range(num_kernels)
            ])

        def forward(self, x):
            return torch.stack([k(x) for k in self.kernels], dim=-1).mean(-1)

    class TimesBlock(nn.Module):
        def __init__(self, seq_len, pred_len, top_k=5, d_model=64, d_ff=64, num_kernels=3):
            super().__init__()
            self.seq_len = seq_len
            self.pred_len = pred_len
            self.top_k = top_k
            self.conv = nn.Sequential(
                Inception_Block_V1(d_model, d_ff, num_kernels),
                nn.GELU(),
                Inception_Block_V1(d_ff, d_model, num_kernels),
            )

        def forward(self, x):
            B, T, N = x.shape
            x_freq = torch.fft.rfft(x, dim=1)
            freq_mag = torch.abs(x_freq).mean(dim=-1)
            _, top_list = torch.topk(freq_mag, self.top_k, dim=1)
            top_list = top_list.detach().cpu().numpy()
            with np.errstate(divide="ignore", invalid="ignore"):
                period = x.shape[1] // top_list
            period = np.clip(period, 1, x.shape[1])
            res = []
            for i in range(self.top_k):
                p = int(period[0][i])
                if p <= 0 or (T + self.pred_len) % p != 0:
                    continue
                pad_len = p - (T % p)
                x_pad = torch.cat([x, x[:, -pad_len:, :]], dim=1) if pad_len > 0 else x
                x_2d = x_pad.reshape(B, p, -1, N).permute(0, 3, 1, 2)
                x_2d = self.conv(x_2d)
                x_out = x_2d.permute(0, 2, 3, 1).reshape(B, -1, N)
                res.append(x_out[:, :T, :])
            if not res:
                return x
            return torch.stack(res, dim=-1).mean(-1)

    class TimesNet(nn.Module):
        def __init__(self, seq_len, pred_len, enc_in=4, d_model=64, d_ff=64,
                     num_kernels=3, top_k=5, e_layers=1):
            super().__init__()
            self.enc_embedding = nn.Linear(enc_in, d_model)
            self.blocks = nn.ModuleList([
                TimesBlock(seq_len, pred_len, top_k, d_model, d_ff, num_kernels)
                for _ in range(e_layers)
            ])
            self.projection = nn.Linear(d_model, 1)
            self.layer_norm = nn.LayerNorm(d_model)

        def forward(self, x):
            x = self.enc_embedding(x)
            for block in self.blocks:
                x = block(x) + x
                x = self.layer_norm(x)
            return self.projection(x[:, -1, :])

    class EMDTimesNet(nn.Module):
        def __init__(self, seq_len, pred_len, num_imfs=6, enc_in=4,
                     d_model=64, d_ff=64, num_kernels=3, e_layers=1):
            super().__init__()
            self.num_imfs = num_imfs
            self.imf_models = nn.ModuleList([
                TimesNet(seq_len, pred_len, enc_in, d_model, d_ff, num_kernels, 5, e_layers)
                for _ in range(num_imfs)
            ])

        def forward(self, x_imfs):
            preds = [self.imf_models[i](x) for i, x in enumerate(x_imfs) if i < len(self.imf_models)]
            return torch.stack(preds, dim=0).sum(dim=0)

    class SimpleEMD:
        def __init__(self, max_imfs=5):
            self.max_imfs = max_imfs

        def find_extrema(self, signal):
            maxima, minima = [], []
            for i in range(1, len(signal) - 1):
                if signal[i] > signal[i - 1] and signal[i] > signal[i + 1]:
                    maxima.append(i)
                elif signal[i] < signal[i - 1] and signal[i] < signal[i + 1]:
                    minima.append(i)
            return np.array(maxima), np.array(minima)

        def envelope(self, signal):
            maxima_idx, minima_idx = self.find_extrema(signal)
            if len(maxima_idx) < 2 or len(minima_idx) < 2:
                return None, None
            x = np.arange(len(signal))
            return np.interp(x, maxima_idx, signal[maxima_idx]), np.interp(x, minima_idx, signal[minima_idx])

        def sift(self, signal, max_iter=10):
            h = signal.copy()
            for _ in range(max_iter):
                upper, lower = self.envelope(h)
                if upper is None:
                    break
                mean = (upper + lower) / 2
                h_new = h - mean
                if np.sum((h - h_new) ** 2) < 1e-6:
                    break
                h = h_new
            return h

        def decompose(self, signal):
            imfs = []
            residual = signal.copy()
            for _ in range(self.max_imfs):
                imf = self.sift(residual)
                if imf is None or np.std(imf) < 1e-6:
                    break
                imfs.append(imf)
                residual = residual - imf
                if len(self.find_extrema(residual)[0]) < 2:
                    break
            imfs.append(residual)
            return np.array(imfs)

    # ------ 체크포인트 확인 ------
    if not CHECKPOINT_PATH.exists():
        return json.dumps({
            "error": f"모델 체크포인트를 찾을 수 없습니다: {CHECKPOINT_PATH}"
        }, ensure_ascii=False)

    # ------ 데이터 로드 ------
    df = _load_station_df(station_id)
    feature_cols = ["significant_wave_height", "wind_u", "wind_v", "wave_period"]
    for col in feature_cols:
        df[col] = df[col].interpolate(method="linear", limit_direction="both")
    df = df.dropna(subset=feature_cols)

    # ------ 체크포인트 로드 ------
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ckpt = torch.load(CHECKPOINT_PATH, map_location=device, weights_only=False)

    seq_len = ckpt["seq_len"]       # 24
    horizon = ckpt["horizon"]       # 6
    num_imfs_model = ckpt["num_imfs"]  # 6

    # ------ EMD 분해 ------
    wave_height = df["significant_wave_height"].values
    emd = SimpleEMD(max_imfs=5)
    imfs = emd.decompose(wave_height)

    # IMF 수 맞추기
    while len(imfs) < num_imfs_model:
        imfs = np.vstack([imfs, np.zeros((1, len(wave_height)))])
    imfs = imfs[:num_imfs_model]

    # ------ 학습 데이터로 스케일러 피팅 (70% 분할) ------
    n_total = len(wave_height) - seq_len - horizon
    train_size = int(n_total * 0.7)

    # IMF 0 학습 시퀀스로 스케일러 피팅
    imf0_train_seqs = []
    for i in range(train_size):
        df_slice = df.iloc[i:i + seq_len].copy()
        df_slice["significant_wave_height"] = imfs[0][i:i + seq_len]
        imf0_train_seqs.append(df_slice[feature_cols].values)
    imf0_train = np.array(imf0_train_seqs).reshape(-1, 4)

    scaler_X = StandardScaler()
    scaler_X.fit(imf0_train)

    # 타겟 스케일러
    y_train = np.array([wave_height[i + seq_len + horizon - 1] for i in range(train_size)]).reshape(-1, 1)
    scaler_y = StandardScaler()
    scaler_y.fit(y_train)

    # ------ 마지막 24시간 입력 준비 ------
    last_idx = len(wave_height) - 1
    start_idx = last_idx - seq_len + 1

    input_imfs = []
    for imf in imfs:
        imf_seq = imf[start_idx:last_idx + 1]
        wind_u_seq = df["wind_u"].values[start_idx:last_idx + 1]
        wind_v_seq = df["wind_v"].values[start_idx:last_idx + 1]
        wp_seq = df["wave_period"].values[start_idx:last_idx + 1]
        features = np.stack([imf_seq, wind_u_seq, wind_v_seq, wp_seq], axis=1)
        features = scaler_X.transform(features)
        input_imfs.append(features)

    # ------ 모델 로드 & 예측 ------
    model = EMDTimesNet(
        seq_len=seq_len,
        pred_len=horizon,
        num_imfs=num_imfs_model,
        enc_in=4,
        d_model=ckpt["d_model"],
        d_ff=ckpt["d_ff"],
        num_kernels=ckpt["num_kernels"],
        e_layers=ckpt["e_layers"],
    ).to(device)
    model.load_state_dict(ckpt["model_state_dict"])
    model.eval()

    with torch.no_grad():
        tensors = [torch.FloatTensor(x).unsqueeze(0).to(device) for x in input_imfs]
        output = model(tensors)

    pred_scaled = output.cpu().numpy().reshape(-1, 1)
    pred_m = float(scaler_y.inverse_transform(pred_scaled)[0, 0])

    # ------ 최근 관측값과 함께 결과 반환 ------
    last_obs = df.iloc[-1]
    result = {
        "station_id": station_id,
        "station_name": STATION_INFO.get(station_id, {}).get("name_kr", "Unknown"),
        "model": "EMD-TimesNet Optimized (R²=0.9339)",
        "last_observation": {
            "datetime": str(last_obs["일시"]),
            "wave_height_m": round(float(last_obs["유의파고(m)"]), 3),
            "wind_speed_ms": round(float(last_obs["풍속(m/s)"]), 1),
            "wind_dir_deg": round(float(last_obs["풍향(deg)"]), 1),
        },
        "prediction": {
            "horizon": f"{horizon}h",
            "predicted_wave_height_m": round(pred_m, 3),
        },
    }
    return json.dumps(result, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# 실시간 도구
# ---------------------------------------------------------------------------

@mcp.tool()
def get_realtime_data(station_id: str = "22108", hours: int = 24) -> str:
    """기상청 API에서 실시간 해양 관측 데이터를 조회합니다.

    환경변수 KMA_API_KEY가 설정되어 있어야 합니다.

    Args:
        station_id: 관측소 ID (예: "22108" 외연도, "22101" 덕적도)
        hours: 최근 몇 시간의 데이터를 조회할지 (기본 24, 최대 48)
    """
    if not KMA_API_KEY:
        return json.dumps(
            {"error": "KMA_API_KEY 환경변수가 설정되지 않았습니다. "
                      "set KMA_API_KEY=your_key 로 설정해 주세요."},
            ensure_ascii=False,
        )

    hours = min(max(hours, 1), 48)
    client = _get_kma_client()

    try:
        df = client.fetch_wave_data(station_id, hours)
    except Exception as exc:
        return json.dumps({"error": f"데이터 조회 실패: {exc}"}, ensure_ascii=False)

    if df.empty:
        return json.dumps(
            {"error": f"관측소 {station_id}에서 최근 {hours}시간 데이터를 받아오지 못했습니다."},
            ensure_ascii=False,
        )

    display_cols = [
        "일시", "유의파고(m)", "최대파고(m)", "풍속(m/s)", "풍향(deg)",
        "파주기(sec)", "수온(°C)",
    ]
    available = [c for c in display_cols if c in df.columns]
    result_df = df[available].copy()
    if "일시" in result_df.columns:
        result_df["일시"] = result_df["일시"].astype(str)

    summary = {
        "station_id": station_id,
        "station_name": STATION_INFO.get(station_id, {}).get("name_kr", station_id),
        "requested_hours": hours,
        "records_received": len(df),
        "data": json.loads(result_df.to_json(orient="records", force_ascii=False)),
    }
    return json.dumps(summary, ensure_ascii=False, indent=2)


@mcp.tool()
def predict_wave_realtime(station_id: str = "22108") -> str:
    """실시간 데이터를 기반으로 LSTM-Transformer 모델로 6h/12h/24h 파고를 예측합니다.

    기상청 API에서 최근 48시간 데이터를 수집하고, LSTM-Transformer 모델로
    향후 6시간/12시간/24시간의 시간별 유의파고(m)를 예측합니다.
    환경변수 KMA_API_KEY가 설정되어 있어야 합니다.

    Args:
        station_id: 관측소 ID (기본값 "22108" 외연도)
    """
    import torch

    # API 키 확인
    if not KMA_API_KEY:
        return json.dumps(
            {"error": "KMA_API_KEY 환경변수가 설정되지 않았습니다."},
            ensure_ascii=False,
        )

    # 모델 로드
    try:
        cache = _get_lstm_transformer()
    except FileNotFoundError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)

    model = cache["model"]
    scaler_X = cache["scaler_X"]
    scaler_y = cache["scaler_y"]
    device = cache["device"]

    # 실시간 데이터 수집
    client = _get_kma_client()
    try:
        df = client.fetch_wave_data(station_id, hours=48)
    except Exception as exc:
        return json.dumps({"error": f"실시간 데이터 수집 실패: {exc}"}, ensure_ascii=False)

    if df.empty or len(df) < 48:
        return json.dumps(
            {"error": f"관측소 {station_id}에서 충분한 데이터를 수집하지 못했습니다. "
                      f"(수집: {len(df)}행, 필요: 48행)"},
            ensure_ascii=False,
        )

    # 피처 준비 (significant_wave_height, wind_u, wind_v)
    feature_cols = ["significant_wave_height", "wind_u", "wind_v"]
    for col in feature_cols:
        if col not in df.columns:
            return json.dumps(
                {"error": f"필수 컬럼 '{col}'이 데이터에 없습니다."},
                ensure_ascii=False,
            )

    df_feat = df[feature_cols].copy()
    df_feat = df_feat.interpolate(method="linear", limit_direction="both")
    df_feat = df_feat.dropna()

    if len(df_feat) < 48:
        return json.dumps(
            {"error": f"결측 제거 후 데이터가 부족합니다. ({len(df_feat)}행 / 48행 필요)"},
            ensure_ascii=False,
        )

    # 마지막 48시간 시퀀스
    seq = df_feat.tail(48).values  # (48, 3)
    seq_scaled = scaler_X.transform(seq.reshape(-1, 3)).reshape(1, 48, 3)

    # 예측
    with torch.no_grad():
        input_tensor = torch.FloatTensor(seq_scaled).to(device)
        outputs = model(input_tensor)

    # 역스케일링 + 음수 클리핑
    last_obs_time = df["일시"].iloc[-1]
    predictions = {}
    for horizon_key in ["6h", "12h", "24h"]:
        raw = outputs[horizon_key].cpu().numpy().flatten()
        pred = scaler_y.inverse_transform(raw.reshape(-1, 1)).flatten()
        pred = np.clip(pred, 0, None)  # 파고 >= 0

        hourly = []
        for i, val in enumerate(pred):
            t = last_obs_time + timedelta(hours=i + 1)
            hourly.append({
                "datetime": str(t),
                "predicted_wave_height_m": round(float(val), 3),
            })
        predictions[horizon_key] = hourly

    # 최근 관측값
    last_row = df.iloc[-1]
    last_obs_info = {"datetime": str(last_obs_time)}
    if "유의파고(m)" in last_row.index:
        last_obs_info["wave_height_m"] = round(float(last_row["유의파고(m)"]), 3)
    if "풍속(m/s)" in last_row.index:
        last_obs_info["wind_speed_ms"] = round(float(last_row["풍속(m/s)"]), 1)
    if "풍향(deg)" in last_row.index:
        last_obs_info["wind_dir_deg"] = round(float(last_row["풍향(deg)"]), 1)

    result = {
        "station_id": station_id,
        "station_name": STATION_INFO.get(station_id, {}).get("name_kr", station_id),
        "model": "LSTM-Transformer MultiTask (6h/12h/24h)",
        "input_sequence": "최근 48시간 실시간 관측 데이터",
        "last_observation": last_obs_info,
        "predictions": predictions,
    }
    return json.dumps(result, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# 조위 예측 도구
# ---------------------------------------------------------------------------

@mcp.tool()
def list_tide_stations(group: Optional[int] = None) -> str:
    """조위 관측소 목록을 반환합니다.

    Args:
        group: 해역 그룹 (1~5). 미지정시 전체 반환.
               1=동해(저진폭), 2=남해동부, 3=남해서부, 4=서해중부, 5=서해북부(초고진폭)
    """
    results = []
    for obs_code, info in TIDE_STATION_INFO.items():
        if group is not None and info["group"] != group:
            continue
        group_info = TIDE_GROUP_INFO.get(info["group"], {})
        results.append({
            "obs_code": obs_code,
            "name_kr": info["name_kr"],
            "latitude": info["lat"],
            "longitude": info["lon"],
            "group": info["group"],
            "region": info["region"],
            "characteristic": group_info.get("characteristic", ""),
            "tide_range": group_info.get("tide_range", ""),
        })
    return json.dumps(results, ensure_ascii=False, indent=2)


@mcp.tool()
def get_tide_data(obs_code: str, date: str, days: int = 1) -> str:
    """KHOA API에서 조위 관측 데이터를 조회합니다.

    Args:
        obs_code: 관측소 코드 (예: "DT_0001" 인천, "DT_0004" 제주)
        date: 조회 시작 날짜 (YYYYMMDD 형식)
        days: 조회 일수 (기본 1일, 최대 7일)
    """
    if obs_code not in TIDE_STATION_INFO:
        return json.dumps({"error": f"알 수 없는 관측소 코드: {obs_code}"}, ensure_ascii=False)

    days = min(max(days, 1), 7)
    client = _get_khoa_client()

    try:
        df = client.fetch_tide_data(obs_code, date, days)
    except Exception as exc:
        return json.dumps({"error": f"데이터 조회 실패: {exc}"}, ensure_ascii=False)

    if df.empty:
        return json.dumps({"error": f"데이터가 없습니다. 날짜를 확인하세요."}, ensure_ascii=False)

    station_info = TIDE_STATION_INFO[obs_code]
    result_df = df.copy()
    result_df["일시"] = result_df["일시"].astype(str)

    summary = {
        "obs_code": obs_code,
        "station_name": station_info["name_kr"],
        "group": station_info["group"],
        "region": station_info["region"],
        "date_range": f"{date} ~ +{days}일",
        "records": len(df),
        "tide_range_cm": {
            "min": round(float(df["실측조위"].min()), 1),
            "max": round(float(df["실측조위"].max()), 1),
        },
        "data": json.loads(result_df.to_json(orient="records", force_ascii=False)),
    }
    return json.dumps(summary, ensure_ascii=False, indent=2)


@mcp.tool()
def predict_tide(obs_code: str, date: str) -> str:
    """ConvLSTM 모델로 24시간 조위를 예측합니다.

    전날 24시간 데이터를 입력으로 사용하여 지정 날짜의 24시간 조위를 예측합니다.

    Args:
        obs_code: 관측소 코드 (예: "DT_0001" 인천, "DT_0004" 제주)
        date: 예측할 날짜 (YYYYMMDD 형식)
    """
    import torch

    if obs_code not in TIDE_STATION_INFO:
        return json.dumps({"error": f"알 수 없는 관측소 코드: {obs_code}"}, ensure_ascii=False)

    station_info = TIDE_STATION_INFO[obs_code]
    group = station_info["group"]

    # 모델 로드
    try:
        cache = _get_tide_model(group)
    except FileNotFoundError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)

    model = cache["model"]
    scaler = cache["scaler"]
    device = cache["device"]

    # 데이터 수집 (예측 날짜 전 2일 + 예측 날짜)
    pred_date = datetime.strptime(date, "%Y%m%d")
    start_date = (pred_date - timedelta(days=2)).strftime("%Y%m%d")

    client = _get_khoa_client()
    df = client.fetch_tide_data(obs_code, start_date, days=4)

    if df.empty or len(df) < 24:
        return json.dumps(
            {"error": f"데이터가 부족합니다. (수집: {len(df)}시간, 필요: 24시간 이상)"},
            ensure_ascii=False,
        )

    input_size = cache.get("input_size", 3)

    # 연속 정시 reindex → 결측 시간대를 보간으로 채움
    df = df.sort_values("일시").reset_index(drop=True)
    full_range = pd.date_range(df["일시"].min(), df["일시"].max(), freq="h")
    df = df.set_index("일시").reindex(full_range).rename_axis("일시").reset_index()
    df["실측조위"] = df["실측조위"].interpolate(method="linear", limit_direction="both")
    if "KHOA예측" in df.columns:
        df["KHOA예측"] = df["KHOA예측"].interpolate(method="linear", limit_direction="both")
    df = df.dropna(subset=["실측조위"]).reset_index(drop=True)

    # 피처 준비
    df["hour"] = df["일시"].dt.hour
    M2_PERIOD = 12.42
    df["sin_hour"] = np.sin(2 * np.pi * df["hour"] / M2_PERIOD)
    df["cos_hour"] = np.cos(2 * np.pi * df["hour"] / M2_PERIOD)

    if input_size == 1:
        feature_data = df[["실측조위"]].values
        feature_data_scaled = scaler.transform(feature_data)
        scaled_cols = ["조위_scaled"]
    else:
        feature_data = df[["실측조위", "sin_hour", "cos_hour"]].values
        feature_data_scaled = scaler.transform(feature_data)
        scaled_cols = ["조위_scaled", "sin_scaled", "cos_scaled"]

    for i, col in enumerate(scaled_cols):
        df[col] = feature_data_scaled[:, i]

    # 예측 날짜 인덱스 찾기
    pred_date_str = pred_date.strftime("%Y-%m-%d")
    pred_indices = df[df["일시"].dt.strftime("%Y-%m-%d") == pred_date_str].index

    if len(pred_indices) == 0:
        return json.dumps({"error": f"{pred_date_str} 데이터가 없습니다."}, ensure_ascii=False)

    pred_start = pred_indices[0]
    if pred_start < 24:
        return json.dumps({"error": "입력 데이터가 부족합니다. (24시간 필요)"}, ensure_ascii=False)

    input_df = df.iloc[pred_start - 24:pred_start].copy()
    output_df = df.iloc[pred_start:pred_start + 24].copy()

    if len(output_df) < 24:
        return json.dumps(
            {"error": f"예측 기간 데이터 부족 ({len(output_df)}시간 / 24시간 필요)"},
            ensure_ascii=False,
        )

    # ConvLSTM 예측
    seq_data = input_df[scaled_cols].values
    X_tensor = torch.tensor(seq_data, dtype=torch.float32).unsqueeze(0).to(device)

    with torch.no_grad():
        y_pred_scaled = model(X_tensor).cpu().numpy().flatten()

    # 역변환
    if input_size == 1:
        model_pred = scaler.inverse_transform(y_pred_scaled.reshape(-1, 1)).flatten()
    else:
        dummy = np.zeros(24)
        pred_features = np.column_stack([y_pred_scaled, dummy, dummy])
        model_pred = scaler.inverse_transform(pred_features)[:, 0]

    # 결과 생성
    actual = output_df["실측조위"].values[:24]
    khoa_pred = output_df["KHOA예측"].values[:24]
    times = output_df["일시"].values[:24]

    predictions = []
    for i in range(24):
        predictions.append({
            "hour": i,
            "datetime": str(pd.Timestamp(times[i])),
            "actual_cm": round(float(actual[i]), 1),
            "khoa_pred_cm": round(float(khoa_pred[i]), 1),
            "model_pred_cm": round(float(model_pred[i]), 1),
            "khoa_error": round(float(khoa_pred[i] - actual[i]), 1),
            "model_error": round(float(model_pred[i] - actual[i]), 1),
        })

    # 통계 계산
    khoa_mae = float(np.mean(np.abs(khoa_pred - actual)))
    model_mae = float(np.mean(np.abs(model_pred - actual)))
    khoa_rmse = float(np.sqrt(np.mean((khoa_pred - actual) ** 2)))
    model_rmse = float(np.sqrt(np.mean((model_pred - actual) ** 2)))
    tide_range = float(actual.max() - actual.min())

    winner = "ConvLSTM" if model_mae < khoa_mae else "KHOA"

    result = {
        "obs_code": obs_code,
        "station_name": station_info["name_kr"],
        "group": group,
        "region": station_info["region"],
        "prediction_date": pred_date_str,
        "model": f"ConvLSTM (Group {group})",
        "statistics": {
            "tide_range_cm": round(tide_range, 1),
            "khoa_mae_cm": round(khoa_mae, 1),
            "model_mae_cm": round(model_mae, 1),
            "khoa_rmse_cm": round(khoa_rmse, 1),
            "model_rmse_cm": round(model_rmse, 1),
            "winner": winner,
        },
        "predictions": predictions,
    }
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
def predict_tide_from(
    obs_code: str = "DT_0001",
    base_datetime: Optional[str] = None,
) -> str:
    """특정 시점 기준으로 과거 24시간 데이터를 사용하여 미래 24시간 조위를 예측합니다.

    기준 시점으로부터 과거 24시간의 실측 데이터를 자동으로 수집하고,
    ConvLSTM 모델로 향후 24시간의 시간별 조위(cm)를 예측합니다.

    Args:
        obs_code: 관측소 코드 (기본값 "DT_0001" 인천)
        base_datetime: 예측 기준 시점 (YYYYMMDD_HH 형식, 예: "20260206_14"). 미지정 시 현재 시각 기준.
    """
    import torch

    if obs_code not in TIDE_STATION_INFO:
        return json.dumps({"error": f"알 수 없는 관측소 코드: {obs_code}"}, ensure_ascii=False)

    station_info = TIDE_STATION_INFO[obs_code]
    group = station_info["group"]

    # 기준 시점 파싱
    if base_datetime is None:
        base_dt = datetime.now().replace(minute=0, second=0, microsecond=0)
    else:
        try:
            base_dt = datetime.strptime(base_datetime, "%Y%m%d_%H")
        except ValueError:
            return json.dumps(
                {"error": f"잘못된 형식: '{base_datetime}'. YYYYMMDD_HH 형식을 사용하세요. (예: 20260206_14)"},
                ensure_ascii=False,
            )

    # 모델 로드
    try:
        cache = _get_tide_model(group)
    except FileNotFoundError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)

    model = cache["model"]
    scaler = cache["scaler"]
    device = cache["device"]

    # 데이터 수집: 기준 시점 포함 날짜 + 전날 (2일분)
    fetch_start = (base_dt - timedelta(days=2)).strftime("%Y%m%d")
    client = _get_khoa_client()
    df = client.fetch_tide_data(obs_code, fetch_start, days=3)

    if df.empty:
        return json.dumps({"error": "KHOA API에서 데이터를 가져올 수 없습니다."}, ensure_ascii=False)

    # 기준 시점 이전 24시간 슬라이싱 (정시 데이터)
    mask = df["일시"] <= base_dt
    df_before = df[mask].copy()

    if len(df_before) < 2:
        return json.dumps(
            {"error": f"입력 데이터가 부족합니다. (수집: {len(df_before)}시간, 필요: 24시간)"},
            ensure_ascii=False,
        )

    # 결측 시간 보간: 완전한 정시 인덱스 생성 후 linear interpolation
    hour_min = df_before["일시"].min().floor("h")
    hour_max = df_before["일시"].max().floor("h")
    full_range = pd.date_range(hour_min, hour_max, freq="h")
    df_before = df_before.set_index("일시").reindex(full_range).rename_axis("일시").reset_index()
    df_before["실측조위"] = df_before["실측조위"].interpolate(method="linear", limit_direction="both")
    if "KHOA예측" in df_before.columns:
        df_before["KHOA예측"] = df_before["KHOA예측"].interpolate(method="linear", limit_direction="both")
    df_before = df_before.dropna(subset=["실측조위"]).reset_index(drop=True)

    if len(df_before) < 24:
        return json.dumps(
            {"error": f"보간 후에도 데이터가 부족합니다. (수집: {len(df_before)}시간, 필요: 24시간)"},
            ensure_ascii=False,
        )

    input_df = df_before.tail(24).copy()

    input_size = cache.get("input_size", 3)

    # 피처 엔지니어링
    input_df["hour"] = input_df["일시"].dt.hour
    M2_PERIOD = 12.42
    input_df["sin_hour"] = np.sin(2 * np.pi * input_df["hour"] / M2_PERIOD)
    input_df["cos_hour"] = np.cos(2 * np.pi * input_df["hour"] / M2_PERIOD)

    if input_size == 1:
        feature_data = input_df[["실측조위"]].values
    else:
        feature_data = input_df[["실측조위", "sin_hour", "cos_hour"]].values
    feature_data_scaled = scaler.transform(feature_data)

    # ConvLSTM 예측
    seq_data = feature_data_scaled
    X_tensor = torch.tensor(seq_data, dtype=torch.float32).unsqueeze(0).to(device)

    with torch.no_grad():
        y_pred_scaled = model(X_tensor).cpu().numpy().flatten()

    # 역변환
    if input_size == 1:
        model_pred = scaler.inverse_transform(y_pred_scaled.reshape(-1, 1)).flatten()
    else:
        dummy = np.zeros(24)
        pred_features = np.column_stack([y_pred_scaled, dummy, dummy])
        model_pred = scaler.inverse_transform(pred_features)[:, 0]

    # 예측 결과 생성 (base_dt + 1h ~ +24h)
    input_start = input_df["일시"].iloc[0]
    input_end = input_df["일시"].iloc[-1]
    predictions = []
    for i in range(24):
        pred_dt = base_dt + timedelta(hours=i + 1)
        predictions.append({
            "datetime": pred_dt.strftime("%Y-%m-%d %H:%M"),
            "predicted_cm": round(float(model_pred[i]), 1),
        })

    result = {
        "obs_code": obs_code,
        "station_name": station_info["name_kr"],
        "model": f"ConvLSTM (Group {group})",
        "base_datetime": base_dt.strftime("%Y-%m-%d %H:%M"),
        "input_range": f"{input_start.strftime('%Y-%m-%d %H:%M')} ~ {input_end.strftime('%Y-%m-%d %H:%M')}",
        "predictions": predictions,
    }
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
def compare_tide_predictions(
    obs_code: str,
    start_date: str,
    days: int = 5,
) -> str:
    """여러 날짜에 대해 실측 vs KHOA예측 vs 모델예측을 비교합니다.

    Args:
        obs_code: 관측소 코드 (예: "DT_0001" 인천, "DT_0002" 평택)
        start_date: 시작 날짜 (YYYYMMDD)
        days: 비교 일수 (기본 5일, 최대 10일)
    """
    import torch

    if obs_code not in TIDE_STATION_INFO:
        return json.dumps({"error": f"알 수 없는 관측소 코드: {obs_code}"}, ensure_ascii=False)

    station_info = TIDE_STATION_INFO[obs_code]
    group = station_info["group"]
    days = min(max(days, 1), 10)

    # 모델 로드
    try:
        cache = _get_tide_model(group)
    except FileNotFoundError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)

    model = cache["model"]
    scaler = cache["scaler"]
    device = cache["device"]

    # 데이터 수집 (시작일 2일 전부터)
    base_date = datetime.strptime(start_date, "%Y%m%d")
    fetch_start = (base_date - timedelta(days=2)).strftime("%Y%m%d")

    client = _get_khoa_client()
    df = client.fetch_tide_data(obs_code, fetch_start, days=days + 4)

    if df.empty:
        return json.dumps({"error": "데이터를 가져올 수 없습니다."}, ensure_ascii=False)

    input_size = cache.get("input_size", 3)

    # 피처 준비
    df["hour"] = df["일시"].dt.hour
    M2_PERIOD = 12.42
    df["sin_hour"] = np.sin(2 * np.pi * df["hour"] / M2_PERIOD)
    df["cos_hour"] = np.cos(2 * np.pi * df["hour"] / M2_PERIOD)

    if input_size == 1:
        feature_data = df[["실측조위"]].values
        scaled_cols = ["조위_scaled"]
    else:
        feature_data = df[["실측조위", "sin_hour", "cos_hour"]].values
        scaled_cols = ["조위_scaled", "sin_scaled", "cos_scaled"]

    feature_data_scaled = scaler.transform(feature_data)
    for i, col in enumerate(scaled_cols):
        df[col] = feature_data_scaled[:, i]

    # 일별 예측
    results = []
    for day_offset in range(days):
        pred_date = base_date + timedelta(days=day_offset)
        pred_date_str = pred_date.strftime("%Y-%m-%d")

        try:
            pred_indices = df[df["일시"].dt.strftime("%Y-%m-%d") == pred_date_str].index
            if len(pred_indices) == 0:
                continue

            pred_start = pred_indices[0]
            if pred_start < 24:
                continue

            input_df = df.iloc[pred_start - 24:pred_start]
            output_df = df.iloc[pred_start:pred_start + 24]

            if len(output_df) < 24:
                continue

            seq_data = input_df[scaled_cols].values
            X_tensor = torch.tensor(seq_data, dtype=torch.float32).unsqueeze(0).to(device)

            with torch.no_grad():
                y_pred_scaled = model(X_tensor).cpu().numpy().flatten()

            if input_size == 1:
                model_pred = scaler.inverse_transform(y_pred_scaled.reshape(-1, 1)).flatten()
            else:
                dummy = np.zeros(24)
                pred_features = np.column_stack([y_pred_scaled, dummy, dummy])
                model_pred = scaler.inverse_transform(pred_features)[:, 0]

            actual = output_df["실측조위"].values[:24]
            khoa_pred = output_df["KHOA예측"].values[:24]

            khoa_mae = float(np.mean(np.abs(khoa_pred - actual)))
            model_mae = float(np.mean(np.abs(model_pred - actual)))
            khoa_rmse = float(np.sqrt(np.mean((khoa_pred - actual) ** 2)))
            model_rmse = float(np.sqrt(np.mean((model_pred - actual) ** 2)))
            tide_range = float(actual.max() - actual.min())

            results.append({
                "date": pred_date_str,
                "tide_range_cm": round(tide_range, 0),
                "khoa_mae_cm": round(khoa_mae, 1),
                "model_mae_cm": round(model_mae, 1),
                "khoa_rmse_cm": round(khoa_rmse, 1),
                "model_rmse_cm": round(model_rmse, 1),
                "winner": "ConvLSTM" if model_mae < khoa_mae else "KHOA",
            })
        except Exception as exc:
            logger.warning("예측 실패 (%s): %s", pred_date_str, exc)
            continue

    if not results:
        return json.dumps({"error": "비교 결과를 생성할 수 없습니다."}, ensure_ascii=False)

    # 통계 요약
    avg_khoa_mae = np.mean([r["khoa_mae_cm"] for r in results])
    avg_model_mae = np.mean([r["model_mae_cm"] for r in results])
    avg_tide_range = np.mean([r["tide_range_cm"] for r in results])
    khoa_wins = sum(1 for r in results if r["winner"] == "KHOA")
    model_wins = sum(1 for r in results if r["winner"] == "ConvLSTM")

    summary = {
        "obs_code": obs_code,
        "station_name": station_info["name_kr"],
        "group": group,
        "region": station_info["region"],
        "model": f"ConvLSTM (Group {group})",
        "comparison_period": f"{start_date} ~ {days}일",
        "summary": {
            "total_days": len(results),
            "avg_tide_range_cm": round(avg_tide_range, 0),
            "avg_khoa_mae_cm": round(avg_khoa_mae, 1),
            "avg_model_mae_cm": round(avg_model_mae, 1),
            "khoa_wins": khoa_wins,
            "model_wins": model_wins,
            "overall_winner": "ConvLSTM" if avg_model_mae < avg_khoa_mae else "KHOA",
        },
        "daily_results": results,
    }
    return json.dumps(summary, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# DB/스케줄러 MCP 도구 (5개)
# ---------------------------------------------------------------------------

@mcp.tool()
def get_db_status() -> str:
    """DB 상태를 조회합니다 (데이터량, 최근 수집 시각, 스케줄러 상태, 파일 크기).

    Returns:
        DB 상태 정보 JSON
    """
    from scheduler import get_scheduler_status

    db = _get_db()
    status = db.get_db_status()
    status["scheduler"] = get_scheduler_status()
    return json.dumps(status, ensure_ascii=False, indent=2, default=str)


@mcp.tool()
def query_historical_wave(
    station_id: str,
    start_date: str,
    end_date: str,
) -> str:
    """DB에 저장된 파고 관측 이력을 조회합니다.

    Args:
        station_id: 관측소 ID (예: "22108")
        start_date: 시작 날짜 (YYYY-MM-DD 형식)
        end_date: 종료 날짜 (YYYY-MM-DD 형식)
    """
    db = _get_db()
    start_iso = f"{start_date} 00:00:00"
    end_iso = f"{end_date} 23:59:59"

    df = db.get_wave_observations(station_id, start_iso, end_iso)

    if df.empty:
        return json.dumps(
            {"error": f"DB에 {station_id} 관측소의 {start_date}~{end_date} 데이터가 없습니다."},
            ensure_ascii=False,
        )

    # 일시를 문자열로 변환
    result_df = df.copy()
    result_df["일시"] = result_df["일시"].astype(str)

    summary = {
        "station_id": station_id,
        "station_name": STATION_INFO.get(station_id, {}).get("name_kr", station_id),
        "period": f"{start_date} ~ {end_date}",
        "records": len(df),
        "wave_height_stats": {
            "mean": round(float(df["유의파고(m)"].mean()), 3) if "유의파고(m)" in df.columns else None,
            "max": round(float(df["유의파고(m)"].max()), 3) if "유의파고(m)" in df.columns else None,
            "min": round(float(df["유의파고(m)"].min()), 3) if "유의파고(m)" in df.columns else None,
        },
        "data": json.loads(result_df.to_json(orient="records", force_ascii=False)),
    }
    return json.dumps(summary, ensure_ascii=False, indent=2)


@mcp.tool()
def query_historical_tide(
    obs_code: str,
    start_date: str,
    end_date: str,
) -> str:
    """DB에 저장된 조위 관측 이력을 조회합니다.

    Args:
        obs_code: 관측소 코드 (예: "DT_0001")
        start_date: 시작 날짜 (YYYY-MM-DD 형식)
        end_date: 종료 날짜 (YYYY-MM-DD 형식)
    """
    db = _get_db()
    start_iso = f"{start_date} 00:00:00"
    end_iso = f"{end_date} 23:59:59"

    df = db.get_tide_observations(obs_code, start_iso, end_iso)

    if df.empty:
        return json.dumps(
            {"error": f"DB에 {obs_code} 관측소의 {start_date}~{end_date} 데이터가 없습니다."},
            ensure_ascii=False,
        )

    result_df = df.copy()
    result_df["일시"] = result_df["일시"].astype(str)

    station_name = TIDE_STATION_INFO.get(obs_code, {}).get("name_kr", obs_code)

    summary = {
        "obs_code": obs_code,
        "station_name": station_name,
        "period": f"{start_date} ~ {end_date}",
        "records": len(df),
        "tide_stats": {
            "mean": round(float(df["실측조위"].mean()), 1),
            "max": round(float(df["실측조위"].max()), 1),
            "min": round(float(df["실측조위"].min()), 1),
        },
        "data": json.loads(result_df.to_json(orient="records", force_ascii=False)),
    }
    return json.dumps(summary, ensure_ascii=False, indent=2)


@mcp.tool()
def query_prediction_history(
    station_id: str,
    data_type: str = "wave",
    last_days: int = 7,
) -> str:
    """DB에 저장된 예측 vs 실측 비교 이력을 조회합니다.

    Args:
        station_id: 관측소 ID 또는 obs_code (예: "22108" 또는 "DT_0001")
        data_type: 데이터 유형 ("wave" 또는 "tide")
        last_days: 최근 N일 (기본 7일)
    """
    db = _get_db()
    records = db.get_prediction_history(station_id, data_type, last_days)

    if not records:
        return json.dumps(
            {"error": f"DB에 {station_id}의 최근 {last_days}일 예측 이력이 없습니다."},
            ensure_ascii=False,
        )

    # 실측값이 있는 건만 별도 통계
    with_actual = [r for r in records if r.get("actual_value") is not None]
    mae = None
    if with_actual:
        errors = [abs(r["predicted_value"] - r["actual_value"]) for r in with_actual]
        mae = round(float(np.mean(errors)), 3)

    summary = {
        "station_id": station_id,
        "data_type": data_type,
        "last_days": last_days,
        "total_predictions": len(records),
        "with_actual": len(with_actual),
        "mae": mae,
        "records": records[:100],  # 최대 100건만 반환
    }
    return json.dumps(summary, ensure_ascii=False, indent=2, default=str)


@mcp.tool()
def manage_scheduler(action: str = "status") -> str:
    """스케줄러를 관리합니다 (상태 조회, 일시정지, 재개, 즉시 실행).

    Args:
        action: 수행할 작업
            - "status": 스케줄러 상태 조회
            - "pause": 스케줄러 일시정지
            - "resume": 스케줄러 재개
            - "trigger": 모든 수집 Job 즉시 실행
    """
    from scheduler import get_scheduler, get_scheduler_status

    scheduler = get_scheduler()

    if action == "status":
        return json.dumps(get_scheduler_status(), ensure_ascii=False, indent=2, default=str)

    if scheduler is None:
        return json.dumps(
            {"error": "스케줄러가 초기화되지 않았습니다. MCP 서버를 직접 실행해야 합니다."},
            ensure_ascii=False,
        )

    if action == "pause":
        scheduler.pause()
        return json.dumps({"result": "스케줄러 일시정지됨"}, ensure_ascii=False)

    elif action == "resume":
        scheduler.resume()
        return json.dumps({"result": "스케줄러 재개됨"}, ensure_ascii=False)

    elif action == "trigger":
        triggered = []
        for job_id in ["wave_obs_collection", "tide_obs_collection"]:
            job = scheduler.get_job(job_id)
            if job:
                job.modify(next_run_time=datetime.now())
                triggered.append(job_id)
        return json.dumps(
            {"result": f"트리거됨: {triggered}"}, ensure_ascii=False
        )

    else:
        return json.dumps(
            {"error": f"알 수 없는 액션: {action}. status/pause/resume/trigger 중 선택하세요."},
            ensure_ascii=False,
        )


# ---------------------------------------------------------------------------
# 엔트리포인트
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    # DB 초기화
    _get_db()
    logger.info("OceanDB 초기화 완료")

    # 스케줄러 시작
    from scheduler import start_scheduler
    start_scheduler()
    logger.info("APScheduler 시작됨")

    mcp.run()
