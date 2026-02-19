"""
해양 파고/조위 예측 대시보드
==============================
mcp_server.py의 함수를 직접 import하여 Streamlit + Plotly 대시보드로 시각화.

실행:
    streamlit run streamlit_app.py
"""

import os

# API 키 설정 (import 전에 설정해야 mcp_server 모듈이 읽을 수 있음)
os.environ.setdefault("KMA_API_KEY", "o9_I2fLXS3SfyNny12t0bA")

import json
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import streamlit as st
import plotly.graph_objects as go

# mcp_server에서 함수 직접 import
from mcp_server import (
    STATION_INFO,
    TIDE_STATION_INFO,
    TIDE_GROUP_INFO,
    list_stations,
    get_station_data,
    get_wave_statistics,
    predict_wave_height,
    list_tide_stations,
    get_tide_data,
    predict_tide,
    predict_tide_from,
    compare_tide_predictions,
    _get_lstm_transformer,
    _get_kma_client,
    _get_tide_model,
    _get_khoa_client,
)
from db_manager import OceanDB


@st.cache_resource
def get_ocean_db():
    """OceanDB 싱글톤 (Streamlit 캐시)."""
    return OceanDB()

# ---------------------------------------------------------------------------
# DB 기반 관측소 이름 매핑 (CSV 파일명에서 추출)
# ---------------------------------------------------------------------------
WAVE_STATION_NAMES = {
    "21229": "울릉도", "22101": "덕적도", "22102": "칠발도", "22103": "거문도",
    "22104": "거제도", "22105": "동해", "22106": "포항", "22107": "마라도",
    "22108": "외연도", "22183": "신안", "22184": "추자도", "22185": "인천",
    "22186": "부안", "22187": "서귀포", "22188": "통영", "22189": "울산",
    "22190": "울진", "22191": "KOB170", "22192": "KOB206", "22193": "KOB143",
    "22297": "가거도", "22298": "홍도", "22299": "KOB190", "22300": "KOB239",
    "22301": "KOB465", "22302": "동해78", "22304": "KOB244", "22305": "동해57",
    "22309": "KOB111", "22310": "고성", "22311": "삼척",
}

TIDE_STATION_NAMES = {
    # KHOA Open API 전체 53개 관측소
    "DT_0001": "인천", "DT_0002": "평택", "DT_0003": "영광", "DT_0004": "제주",
    "DT_0005": "부산", "DT_0006": "묵호", "DT_0007": "목포", "DT_0008": "안산",
    "DT_0010": "서귀포", "DT_0011": "후포", "DT_0012": "속초", "DT_0013": "울릉도",
    "DT_0014": "통영", "DT_0016": "여수", "DT_0017": "대산", "DT_0018": "군산",
    "DT_0020": "울산", "DT_0021": "추자도", "DT_0022": "성산포", "DT_0023": "모슬포",
    "DT_0024": "장항", "DT_0025": "보령", "DT_0026": "고흥발포", "DT_0027": "완도",
    "DT_0028": "진도", "DT_0029": "거제도", "DT_0031": "거문도", "DT_0032": "강화대교",
    "DT_0035": "흑산도", "DT_0037": "어청도", "DT_0039": "왕돌초", "DT_0042": "교본초",
    "DT_0043": "영흥도", "DT_0044": "영종대교", "DT_0049": "광양", "DT_0050": "태안",
    "DT_0051": "서천마량", "DT_0052": "인천송도", "DT_0054": "진해", "DT_0056": "부산항신항",
    "DT_0059": "백령도", "DT_0060": "연평도", "DT_0061": "삼천포", "DT_0062": "마산",
    "DT_0063": "가덕도", "DT_0064": "교동대교", "DT_0065": "덕적도", "DT_0066": "향화도",
    "DT_0067": "안흥", "DT_0091": "포항", "DT_0092": "여호항", "DT_0093": "소무의도",
    "DT_0094": "서거차도", "DT_0095": "비금도",
}

# 모델 지원 관측소 (실시간 예측 가능)
WAVE_MODEL_STATIONS = set(STATION_INFO.keys())  # {"22101", "22108", "22183"}
TIDE_MODEL_STATIONS = set(TIDE_STATION_INFO.keys())  # DT_0001 등 23개

# ---------------------------------------------------------------------------
# 페이지 설정
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="해양 관측·예보 통합 시스템",
    page_icon="🌊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# 캐시 래퍼 (JSON 문자열 → dict/list)
# ---------------------------------------------------------------------------

@st.cache_data(ttl=1800, show_spinner=False)
def cached_predict_wave_height(station_id: str) -> dict:
    return json.loads(predict_wave_height(station_id))


@st.cache_data(ttl=1800, show_spinner=False)
def cached_predict_tide_from(obs_code: str, base_datetime=None) -> dict:
    return json.loads(predict_tide_from(obs_code, base_datetime))


@st.cache_data(ttl=1800, show_spinner=False)
def cached_predict_tide(obs_code: str, date: str) -> dict:
    return json.loads(predict_tide(obs_code, date))


@st.cache_data(ttl=1800, show_spinner=False)
def cached_compare_tide(obs_code: str, start_date: str, days: int) -> dict:
    return json.loads(compare_tide_predictions(obs_code, start_date, days))


@st.cache_data(ttl=1800, show_spinner=False)
def cached_get_tide_data(obs_code: str, date: str, days: int = 1) -> dict:
    return json.loads(get_tide_data(obs_code, date, days))


def _fetch_wave_data_fast(station_id: str, hours: int = 120) -> pd.DataFrame:
    """DB 우선 → API 폴백으로 파고 데이터를 가져온다."""
    db = get_ocean_db()
    end = datetime.now()
    start = end - timedelta(hours=hours)

    coverage = db.get_wave_obs_coverage(
        station_id,
        start.strftime("%Y-%m-%d %H:%M:%S"),
        end.strftime("%Y-%m-%d %H:%M:%S"),
    )

    if coverage >= 0.8:
        df = db.get_wave_observations(
            station_id,
            start.strftime("%Y-%m-%d %H:%M:%S"),
            end.strftime("%Y-%m-%d %H:%M:%S"),
        )
        if not df.empty:
            # DB 컬럼명 → 모델 기대 컬럼명으로 매핑
            df = df.rename(columns={"유의파고(m)": "significant_wave_height"})
            # wind_u, wind_v 가 null이면 풍속/풍향에서 계산
            if "wind_u" in df.columns and df["wind_u"].isna().all():
                ws = df["풍속(m/s)"].fillna(0)
                wd = df["풍향(deg)"].fillna(0)
                wd_rad = np.deg2rad(wd)
                df["wind_u"] = -ws * np.sin(wd_rad)
                df["wind_v"] = -ws * np.cos(wd_rad)
            return df

    # DB 데이터 부족 → API 폴백
    client = _get_kma_client()
    return client.fetch_wave_data(station_id, hours=hours)


def _fetch_tide_data_fast(obs_code: str, days: int = 7) -> pd.DataFrame:
    """DB 우선 → API 폴백으로 조위 데이터를 가져온다."""
    db = get_ocean_db()
    end = datetime.now()
    start = end - timedelta(days=days)

    coverage = db.get_tide_obs_coverage(
        obs_code,
        start.strftime("%Y-%m-%d %H:%M:%S"),
        end.strftime("%Y-%m-%d %H:%M:%S"),
    )

    if coverage >= 0.8:
        df = db.get_tide_observations(
            obs_code,
            start.strftime("%Y-%m-%d %H:%M:%S"),
            end.strftime("%Y-%m-%d %H:%M:%S"),
        )
        if not df.empty:
            return df

    # DB 데이터 부족 → API 폴백
    fetch_start = (datetime.now().date() - timedelta(days=days)).strftime("%Y%m%d")
    client = _get_khoa_client()
    return client.fetch_tide_data(obs_code, fetch_start, days=days)


@st.cache_data(ttl=1800, show_spinner=False)
def wave_unified_prediction(station_id: str) -> dict:
    """120h 데이터로 롤링 회고 검증 + 미래 예측을 수행.

    DB에 데이터가 있으면 DB에서 즉시 로드, 없으면 KMA API 폴백.

    Returns:
        dict with keys:
          obs_times       - 관측 시각 리스트
          obs_waves       - 관측 파고 리스트
          retro           - {6h, 12h, 24h: [{datetime, pred, actual}, ...]}
          future          - {6h, 12h, 24h: [{datetime, pred}, ...]}
          per_step_errors - {6h: [avg_err_step1..], 12h: [...], 24h: [...]}
          retro_mae       - {6h: float, 12h: float, 24h: float}
    """
    import torch

    # 모델/스케일러 로드
    cache = _get_lstm_transformer()
    model = cache["model"]
    scaler_X = cache["scaler_X"]
    scaler_y = cache["scaler_y"]
    device = cache["device"]

    INPUT_LEN = 48

    # DB 우선, API 폴백
    df = _fetch_wave_data_fast(station_id, hours=120)

    if df.empty or len(df) < INPUT_LEN:
        return {"error": f"데이터 부족 (수집: {len(df)}행, 최소 {INPUT_LEN}행 필요)"}

    feature_cols = ["significant_wave_height", "wind_u", "wind_v"]
    for col in feature_cols:
        if col not in df.columns:
            return {"error": f"필수 컬럼 '{col}' 없음"}
        df[col] = df[col].interpolate(method="linear", limit_direction="both")
    df = df.dropna(subset=feature_cols).reset_index(drop=True)

    n = len(df)
    if n < INPUT_LEN:
        return {"error": f"결측 제거 후 데이터 부족 ({n}행)"}

    data = df[feature_cols].values
    times_all = df["일시"].values
    wave_all = df["significant_wave_height"].values

    obs_times = [str(pd.Timestamp(t)) for t in times_all]
    obs_waves = [round(float(v), 3) for v in wave_all]

    obs_wind_speeds = df["풍속(m/s)"].tolist() if "풍속(m/s)" in df.columns else []
    obs_wind_dirs = df["풍향(deg)"].tolist() if "풍향(deg)" in df.columns else []

    # ---- 모델 추론 캐시 (동일 윈도우 중복 추론 방지) ----
    _output_cache = {}

    def _infer(start_idx):
        if start_idx not in _output_cache:
            window = data[start_idx : start_idx + INPUT_LEN]
            seq = scaler_X.transform(window.reshape(-1, 3)).reshape(1, INPUT_LEN, 3)
            with torch.no_grad():
                raw_out = model(torch.FloatTensor(seq).to(device))
            result = {}
            for hk, hl in [("6h", 6), ("12h", 12), ("24h", 24)]:
                raw = raw_out[hk].cpu().numpy().flatten()
                pred = scaler_y.inverse_transform(raw.reshape(-1, 1)).flatten()
                result[hk] = np.clip(pred, 0, None)
            _output_cache[start_idx] = result
        return _output_cache[start_idx]

    # ---- 롤링 회고 예측: stride = horizon_len ----
    retro = {}
    per_step_errors = {}
    retro_mae = {}

    for horizon_key, horizon_len in [("6h", 6), ("12h", 12), ("24h", 24)]:
        all_records = []
        step_errors_by_pos = [[] for _ in range(horizon_len)]

        start = 0
        while start + INPUT_LEN + horizon_len <= n:
            output = _infer(start)
            pred = output[horizon_key]
            pred_start = start + INPUT_LEN

            for j in range(horizon_len):
                idx = pred_start + j
                if idx < n:
                    p = round(float(pred[j]), 3)
                    a = round(float(wave_all[idx]), 3)
                    all_records.append({
                        "datetime": str(pd.Timestamp(times_all[idx])),
                        "pred": p,
                        "actual": a,
                    })
                    step_errors_by_pos[j].append(abs(p - a))

            start += horizon_len

        retro[horizon_key] = all_records
        per_step_errors[horizon_key] = [
            round(float(np.mean(errs)), 3) if errs else 0.0
            for errs in step_errors_by_pos
        ]
        retro_mae[horizon_key] = (
            round(float(np.mean([abs(r["pred"] - r["actual"]) for r in all_records])), 3)
            if all_records else 0.0
        )

    # ---- 미래 예측: 마지막 48h → 향후 6/12/24h ----
    future_output = _infer(n - INPUT_LEN)
    last_time = pd.Timestamp(times_all[-1])

    future = {}
    for horizon_key, horizon_len in [("6h", 6), ("12h", 12), ("24h", 24)]:
        pred = future_output[horizon_key]
        records = []
        for j in range(horizon_len):
            t = last_time + timedelta(hours=j + 1)
            records.append({"datetime": str(t), "pred": round(float(pred[j]), 3)})
        future[horizon_key] = records

    return {
        "obs_times": obs_times,
        "obs_waves": obs_waves,
        "obs_wind_speeds": obs_wind_speeds,
        "obs_wind_dirs": obs_wind_dirs,
        "retro": retro,
        "future": future,
        "per_step_errors": per_step_errors,
        "retro_mae": retro_mae,
    }


@st.cache_data(ttl=1800, show_spinner=False)
def tide_unified_prediction(obs_code: str) -> dict:
    """KHOA 7일 데이터로 조위 롤링 회고 검증 + 미래 예측을 수행.

    24h 입력 윈도우를 24h 단위로 슬라이딩하여 전 구간 예측 후,
    마지막 24h 입력으로 향후 24h를 예측한다.

    Returns:
        dict with keys:
          obs_times       - 관측 시각 리스트
          obs_tides       - 관측 조위 리스트
          retro           - [{datetime, pred, actual}, ...]
          future          - [{datetime, pred}, ...]
          per_step_errors - [avg_err_step0, ..., avg_err_step23]
          retro_mae       - float
    """
    import torch

    station_info = TIDE_STATION_INFO[obs_code]
    group = station_info["group"]

    cache = _get_tide_model(group)
    model = cache["model"]
    scaler = cache["scaler"]
    device = cache["device"]

    INPUT_LEN = 24
    M2_PERIOD = 12.42

    # DB 우선, API 폴백
    df = _fetch_tide_data_fast(obs_code, days=7)

    if df.empty or len(df) < INPUT_LEN:
        return {"error": f"데이터 부족 (수집: {len(df)}행, 최소 {INPUT_LEN}행 필요)"}

    df = df.sort_values("일시").reset_index(drop=True)
    df["hour"] = df["일시"].dt.hour
    df["sin_hour"] = np.sin(2 * np.pi * df["hour"] / M2_PERIOD)
    df["cos_hour"] = np.cos(2 * np.pi * df["hour"] / M2_PERIOD)

    df["실측조위"] = df["실측조위"].interpolate(method="linear", limit_direction="both")
    df = df.dropna(subset=["실측조위"]).reset_index(drop=True)

    n = len(df)
    if n < INPUT_LEN:
        return {"error": f"결측 제거 후 데이터 부족 ({n}행)"}

    feature_data = df[["실측조위", "sin_hour", "cos_hour"]].values
    feature_scaled = scaler.transform(feature_data)

    tide_all = df["실측조위"].values
    times_all = df["일시"].values

    obs_times = [str(pd.Timestamp(t)) for t in times_all]
    obs_tides = [round(float(v), 1) for v in tide_all]

    # 추론 함수
    def _infer(start_idx):
        seq = feature_scaled[start_idx : start_idx + INPUT_LEN]
        X = torch.tensor(seq, dtype=torch.float32).unsqueeze(0).to(device)
        with torch.no_grad():
            y_scaled = model(X).cpu().numpy().flatten()
        dummy = np.zeros(INPUT_LEN)
        pred_features = np.column_stack([y_scaled, dummy, dummy])
        return scaler.inverse_transform(pred_features)[:, 0]

    # ---- 롤링 회고: stride = 24 ----
    retro_records = []
    step_errors = [[] for _ in range(INPUT_LEN)]

    start = 0
    while start + INPUT_LEN + INPUT_LEN <= n:
        pred = _infer(start)
        pred_start = start + INPUT_LEN

        for j in range(INPUT_LEN):
            idx = pred_start + j
            if idx < n:
                p = round(float(pred[j]), 1)
                a = round(float(tide_all[idx]), 1)
                retro_records.append({
                    "datetime": str(pd.Timestamp(times_all[idx])),
                    "pred": p,
                    "actual": a,
                })
                step_errors[j].append(abs(p - a))

        start += INPUT_LEN

    per_step_errors = [
        round(float(np.mean(errs)), 1) if errs else 0.0
        for errs in step_errors
    ]
    retro_mae = (
        round(float(np.mean([abs(r["pred"] - r["actual"]) for r in retro_records])), 1)
        if retro_records else 0.0
    )

    # ---- 미래 예측: 마지막 24h → 향후 24h ----
    future_pred = _infer(n - INPUT_LEN)
    last_time = pd.Timestamp(times_all[-1])

    future_records = []
    for j in range(INPUT_LEN):
        t = last_time + timedelta(hours=j + 1)
        future_records.append({
            "datetime": str(t),
            "pred": round(float(future_pred[j]), 1),
        })

    return {
        "obs_times": obs_times,
        "obs_tides": obs_tides,
        "retro": retro_records,
        "future": future_records,
        "per_step_errors": per_step_errors,
        "retro_mae": retro_mae,
    }


# ---------------------------------------------------------------------------
# 유틸리티
# ---------------------------------------------------------------------------

def _wind_dir_label(deg: float) -> str:
    """풍향(도) → 16방위 한글 라벨."""
    dirs = [
        "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
        "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
    ]
    idx = int((deg + 11.25) / 22.5) % 16
    return dirs[idx]


def _add_error_band(
    fig: go.Figure,
    x: list,
    center: list,
    errors: list,
    color_rgba: str,
    name: str = "",
    show_legend: bool = False,
):
    """예측선 주위에 ±error 반투명 밴드를 추가한다.

    Args:
        fig: Plotly Figure
        x: x축 값 리스트
        center: 중심 예측값 리스트
        errors: 각 시점의 오차 (RMSE 등) 리스트
        color_rgba: 밴드 색상 (예: 'rgba(231,76,60,0.15)')
        name: 범례 이름
        show_legend: 범례 표시 여부
    """
    upper = [c + e for c, e in zip(center, errors)]
    lower = [c - e for c, e in zip(center, errors)]

    # 상한선 (투명)
    fig.add_trace(go.Scatter(
        x=x, y=upper,
        mode="lines",
        line=dict(width=0),
        showlegend=False,
        hoverinfo="skip",
    ))
    # 하한선 + fill
    fig.add_trace(go.Scatter(
        x=x, y=lower,
        mode="lines",
        line=dict(width=0),
        fill="tonexty",
        fillcolor=color_rgba,
        name=f"±RMSE {name}" if name else "±RMSE",
        showlegend=show_legend,
        hoverinfo="skip",
    ))


# ---------------------------------------------------------------------------
# 사이드바
# ---------------------------------------------------------------------------

st.sidebar.title("해양 관측·예보 통합 시스템")
st.sidebar.caption("파고·조위 실시간 관측 및 AI 예보 플랫폼")
st.sidebar.markdown("---")

# 파고 관측소 선택 (DB 기반 동적 목록)
st.sidebar.subheader("파고 관측망")
_db = get_ocean_db()
_db_wave_stations = _db.list_wave_stations()
_wave_ids = [s["station_id"] for s in _db_wave_stations]

# 모델 지원 관측소를 먼저 배치
_wave_model_ids = [sid for sid in _wave_ids if sid in WAVE_MODEL_STATIONS]
_wave_db_only_ids = [sid for sid in _wave_ids if sid not in WAVE_MODEL_STATIONS]
_wave_ordered = _wave_model_ids + _wave_db_only_ids

def _wave_label(sid):
    name = WAVE_STATION_NAMES.get(sid, sid)
    tag = " [AI예보]" if sid in WAVE_MODEL_STATIONS else ""
    return f"{name} ({sid}){tag}"

selected_wave_station = st.sidebar.selectbox(
    "관측소 선택",
    options=_wave_ordered,
    format_func=_wave_label,
    index=_wave_ordered.index("22108") if "22108" in _wave_ordered else 0,
    key="wave_station",
)
_wave_has_model = selected_wave_station in WAVE_MODEL_STATIONS

st.sidebar.markdown("---")

# 조위 관측소 선택 (DB 기반 동적 목록)
st.sidebar.subheader("조위 관측망")
_db_tide_stations = _db.list_tide_stations()
_tide_codes = [s["obs_code"] for s in _db_tide_stations]

# 모델 지원 관측소를 먼저 배치
_tide_model_codes = [c for c in _tide_codes if c in TIDE_MODEL_STATIONS]
_tide_db_only_codes = [c for c in _tide_codes if c not in TIDE_MODEL_STATIONS]
_tide_ordered = _tide_model_codes + _tide_db_only_codes

def _tide_label(code):
    name = TIDE_STATION_NAMES.get(code, code)
    tag = " [AI예보]" if code in TIDE_MODEL_STATIONS else ""
    return f"{name} ({code}){tag}"

selected_tide_station = st.sidebar.selectbox(
    "관측소 선택",
    options=_tide_ordered,
    format_func=_tide_label,
    index=_tide_ordered.index("DT_0001") if "DT_0001" in _tide_ordered else 0,
    key="tide_station",
)
_tide_has_model = selected_tide_station in TIDE_MODEL_STATIONS

st.sidebar.markdown("---")

# 조위 예보 모드 (모델 지원 관측소만 예보 모드 표시)
if _tide_has_model:
    st.sidebar.subheader("조위 예보 분석")
    tide_mode = st.sidebar.radio(
        "분석 모드",
        options=["미래 예측", "과거 비교", "다일 비교"],
        index=0,
        key="tide_mode",
    )
else:
    tide_mode = "이력 조회"

# DB 상태 표시
st.sidebar.markdown("---")
st.sidebar.subheader("시스템 현황")
try:
    _db = get_ocean_db()
    _db_status = _db.get_db_status()
    _wave_cnt = _db_status.get("wave_observations_count", 0)
    _tide_cnt = _db_status.get("tide_observations_count", 0)
    _wpred_cnt = _db_status.get("wave_predictions_count", 0)
    _tpred_cnt = _db_status.get("tide_predictions_count", 0)
    st.sidebar.caption(
        f"파고 관측: **{_wave_cnt:,}**건 | 조위 관측: **{_tide_cnt:,}**건\n\n"
        f"파고 예측: **{_wpred_cnt:,}**건 | 조위 예측: **{_tpred_cnt:,}**건\n\n"
        f"DB 크기: **{_db_status.get('file_size_mb', 0):.1f}** MB"
    )
    _last = _db_status.get("last_collection")
    if _last:
        st.sidebar.caption(
            f"마지막 수집: {_last.get('time', 'N/A')} "
            f"({_last.get('job_type', '')}, {_last.get('status', '')})"
        )
except Exception:
    st.sidebar.caption("DB 미연결")

st.sidebar.markdown("---")

# 모드별 추가 입력
if tide_mode == "과거 비교":
    compare_date = st.sidebar.date_input(
        "비교 날짜",
        value=datetime.now().date() - timedelta(days=1),
        key="compare_date",
    )
elif tide_mode == "다일 비교":
    multi_start_date = st.sidebar.date_input(
        "시작 날짜",
        value=datetime.now().date() - timedelta(days=5),
        key="multi_start_date",
    )
    multi_days = st.sidebar.slider("비교 일수", 2, 10, 5, key="multi_days")

# ---------------------------------------------------------------------------
# 메인 영역: 탭
# ---------------------------------------------------------------------------

_wave_tab_label = "파고 관측·예보" if _wave_has_model else "파고 관측 이력"
_tide_tab_label = "조위 관측·예보" if _tide_has_model else "조위 관측 이력"
tab_wave, tab_tide = st.tabs([_wave_tab_label, _tide_tab_label])

# ===========================
# 탭 1: 파고 예측
# ===========================
with tab_wave:
    station_name = WAVE_STATION_NAMES.get(selected_wave_station, selected_wave_station)
    st.header(f"{'파고 관측·예보' if _wave_has_model else '파고 관측 이력'} — {station_name} ({selected_wave_station})")

    if not _wave_has_model:
        # ── DB 이력 조회 모드 (모델 미지원 관측소) ──
        st.info(f"{station_name} 관측소는 관측 이력 조회만 지원됩니다. (AI 예보 미지원)")

        _hist_days = st.slider("조회 기간 (일)", 1, 365, 30, key="wave_hist_days")
        _end = datetime.now()
        _start = _end - timedelta(days=_hist_days)

        df_hist = _db.get_wave_observations(
            selected_wave_station,
            _start.strftime("%Y-%m-%d %H:%M:%S"),
            _end.strftime("%Y-%m-%d %H:%M:%S"),
        )

        if df_hist.empty:
            st.warning("해당 기간에 데이터가 없습니다.")
        else:
            # 지표
            latest = df_hist.iloc[-1]
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("최신 유의파고", f"{latest['유의파고(m)']:.2f} m" if pd.notna(latest.get("유의파고(m)")) else "N/A")
            col2.metric("풍속", f"{latest['풍속(m/s)']:.1f} m/s" if pd.notna(latest.get("풍속(m/s)")) else "N/A")
            col3.metric("데이터 건수", f"{len(df_hist):,}건")
            col4.metric("기간", f"{df_hist['일시'].iloc[0].strftime('%m/%d')} ~ {df_hist['일시'].iloc[-1].strftime('%m/%d')}")

            # 차트
            fig_hist = go.Figure()
            fig_hist.add_trace(go.Scatter(
                x=df_hist["일시"], y=df_hist["유의파고(m)"],
                name="유의파고", mode="lines",
                line=dict(color="#1f77b4", width=1.5),
            ))
            if "풍속(m/s)" in df_hist.columns:
                fig_hist.add_trace(go.Scatter(
                    x=df_hist["일시"], y=df_hist["풍속(m/s)"],
                    name="풍속", mode="lines",
                    line=dict(color="#e67e22", width=1, dash="dot"),
                    yaxis="y2",
                ))
            fig_hist.update_layout(
                height=500,
                margin=dict(l=40, r=60, t=30, b=30),
                yaxis_title="유의파고 (m)",
                yaxis2=dict(title="풍속 (m/s)", overlaying="y", side="right"),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                hovermode="x unified",
            )
            st.plotly_chart(fig_hist, width="stretch")

            with st.expander("데이터 상세"):
                st.dataframe(df_hist, width="stretch", hide_index=True)

    else:
        # ── 기존 예측 모드 (모델 지원 관측소) ──
        with st.spinner("120시간 데이터 수집 및 예측 중..."):
            unified = wave_unified_prediction(selected_wave_station)
            emd_result = cached_predict_wave_height(selected_wave_station)

        if "error" in unified:
            st.error(f"데이터 오류: {unified['error']}")
        else:
            obs_times = unified["obs_times"]
            obs_waves = unified["obs_waves"]
            obs_wind_speeds = unified.get("obs_wind_speeds", [])
            obs_wind_dirs = unified.get("obs_wind_dirs", [])
            retro = unified.get("retro", {})
            future = unified.get("future", {})
            per_step_errors = unified.get("per_step_errors", {})
            retro_mae = unified.get("retro_mae", {})

            # ------ 1) 현재 상태 지표 ------
            cur_wave = obs_waves[-1] if obs_waves else None
            cur_wind = obs_wind_speeds[-1] if obs_wind_speeds else None
            cur_dir = obs_wind_dirs[-1] if obs_wind_dirs else None
            emd_pred = None
            if "error" not in emd_result:
                emd_pred = emd_result.get("prediction", {}).get("predicted_wave_height_m")

            col1, col2, col3, col4 = st.columns(4)
            col1.metric("현재 유의파고", f"{cur_wave:.2f} m" if cur_wave is not None else "N/A")
            col2.metric("현재 풍속", f"{cur_wind:.1f} m/s" if cur_wind is not None else "N/A")
            col3.metric("현재 풍향", f"{cur_dir:.0f}° ({_wind_dir_label(cur_dir)})" if cur_dir is not None else "N/A")
            col4.metric("6h 예보 (EMD)", f"{emd_pred:.3f} m" if emd_pred is not None else "N/A")

            # ------ 2) 모델 신뢰도 지표 ------
            if retro_mae:
                mc1, mc2, mc3 = st.columns(3)
                mc1.metric("검증 6h MAE", f"{retro_mae.get('6h', 'N/A')} m")
                mc2.metric("검증 12h MAE", f"{retro_mae.get('12h', 'N/A')} m")
                mc3.metric("검증 24h MAE", f"{retro_mae.get('24h', 'N/A')} m")

            # ------ 3) 예측 수평선 선택 ------
            selected_horizon = st.radio(
                "예보 기간", ["6h", "12h", "24h"],
                horizontal=True, index=0, key="wave_horizon",
            )

            # ------ 4) 통합 차트 ------
            st.subheader("LSTM-Transformer 통합 예보")

            colors = {"6h": "#e74c3c", "12h": "#2ecc71", "24h": "#9b59b6"}
            band_colors = {
                "6h": "rgba(231,76,60,0.15)",
                "12h": "rgba(46,204,113,0.15)",
                "24h": "rgba(155,89,182,0.15)",
            }

            fig_uni = go.Figure()

            # 과거/미래 배경 영역 구분
            now_time = obs_times[-1]
            first_time = obs_times[0]

            # 미래 끝 시간 결정 (선택된 horizon의 마지막 시점)
            future_end = now_time
            if selected_horizon in future and future[selected_horizon]:
                future_end = future[selected_horizon][-1]["datetime"]

            # 과거 영역 (회색)
            fig_uni.add_vrect(
                x0=first_time, x1=now_time,
                fillcolor="rgba(200,200,200,0.08)",
                layer="below", line_width=0,
            )
            # 미래 영역 (파란색)
            fig_uni.add_vrect(
                x0=now_time, x1=future_end,
                fillcolor="rgba(52,152,219,0.06)",
                layer="below", line_width=0,
            )

            # 72h 관측 (solid blue)
            fig_uni.add_trace(go.Scatter(
                x=obs_times, y=obs_waves,
                name="관측 실황",
                mode="lines",
                line=dict(color="#1f77b4", width=2),
            ))

            # 회고 예측 — 선택된 horizon만, 연결된 점선 + circle-open 마커
            if selected_horizon in retro:
                pts = retro[selected_horizon]
                r_times = [p["datetime"] for p in pts]
                r_preds = [p["pred"] for p in pts]
                fig_uni.add_trace(go.Scatter(
                    x=r_times, y=r_preds,
                    name=f"검증 예보 {selected_horizon}",
                    mode="lines+markers",
                    line=dict(color=colors[selected_horizon], width=1.5, dash="dot"),
                    marker=dict(
                        size=6, symbol="circle-open",
                        line=dict(width=2, color=colors[selected_horizon]),
                    ),
                ))

            # 미래 예측 — 선택된 horizon만
            if selected_horizon in future:
                pts = future[selected_horizon]
                f_times = [p["datetime"] for p in pts]
                f_preds = [p["pred"] for p in pts]
                fig_uni.add_trace(go.Scatter(
                    x=f_times, y=f_preds,
                    name=f"예보 {selected_horizon}",
                    mode="lines+markers",
                    line=dict(color=colors[selected_horizon], width=2, dash="dash"),
                    marker=dict(size=5),
                ))

                # 오차 밴드 (회고 per-step 절대오차 기반)
                if selected_horizon in per_step_errors:
                    errs = per_step_errors[selected_horizon]
                    n_pts = min(len(f_preds), len(errs))
                    if n_pts > 0:
                        _add_error_band(
                            fig_uni,
                            f_times[:n_pts],
                            f_preds[:n_pts],
                            errs[:n_pts],
                            band_colors[selected_horizon],
                            name=selected_horizon,
                            show_legend=True,
                        )

            # "현재" 구분선 (add_shape + add_annotation — 문자열 x축 호환)
            fig_uni.add_shape(
                type="line",
                x0=now_time, x1=now_time, y0=0, y1=1,
                xref="x", yref="paper",
                line=dict(color="#7f8c8d", width=2, dash="dash"),
            )
            fig_uni.add_annotation(
                x=now_time, y=1, yref="paper",
                text="현재", showarrow=False,
                font=dict(color="#7f8c8d", size=12),
                xanchor="right", yanchor="bottom",
            )

            fig_uni.update_layout(
                height=500,
                margin=dict(l=40, r=40, t=30, b=30),
                yaxis_title="유의파고 (m)",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                hovermode="x unified",
            )
            st.plotly_chart(fig_uni, width="stretch")

            # ------ 5) 예측 상세 expander ------
            with st.expander("예보 데이터 상세"):
                st.markdown(f"#### 예보 결과 ({selected_horizon})")
                if selected_horizon in future:
                    df_f = pd.DataFrame(future[selected_horizon])
                    df_f.columns = ["시간", "예보 파고 (m)"]
                    st.dataframe(df_f, width="stretch", hide_index=True)

                if retro and selected_horizon in retro:
                    st.markdown("---")
                    st.markdown(
                        f"#### 예보 검증 ({selected_horizon}) — "
                        f"MAE: {retro_mae.get(selected_horizon, 'N/A')} m"
                    )
                    df_r = pd.DataFrame(retro[selected_horizon])
                    df_r.columns = ["시간", "예측 (m)", "실측 (m)"]
                    df_r["오차 (m)"] = (df_r["예측 (m)"] - df_r["실측 (m)"]).round(3)
                    st.dataframe(df_r, width="stretch", hide_index=True)


# ===========================
# 탭 2: 조위 예측
# ===========================
with tab_tide:
    tide_name = TIDE_STATION_NAMES.get(selected_tide_station, selected_tide_station)
    if _tide_has_model:
        tide_info = TIDE_STATION_INFO[selected_tide_station]
        tide_region = tide_info["region"]
    else:
        tide_region = ""
    _region_suffix = f" | {tide_region}" if tide_region else ""
    st.header(f"{'조위 관측·예보' if _tide_has_model else '조위 관측 이력'} — {tide_name} ({selected_tide_station}){_region_suffix}")

    if not _tide_has_model:
        # ── DB 이력 조회 모드 (모델 미지원 관측소) ──
        st.info(f"{tide_name} 관측소는 관측 이력 조회만 지원됩니다. (AI 예보 미지원)")

        _tide_hist_days = st.slider("조회 기간 (일)", 1, 365, 30, key="tide_hist_days")
        _t_end = datetime.now()
        _t_start = _t_end - timedelta(days=_tide_hist_days)

        df_tide_hist = _db.get_tide_observations(
            selected_tide_station,
            _t_start.strftime("%Y-%m-%d %H:%M:%S"),
            _t_end.strftime("%Y-%m-%d %H:%M:%S"),
        )

        if df_tide_hist.empty:
            st.warning("해당 기간에 데이터가 없습니다.")
        else:
            latest_t = df_tide_hist.iloc[-1]
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("최신 조위", f"{latest_t['실측조위']:.1f} cm" if pd.notna(latest_t.get("실측조위")) else "N/A")
            _tmax = df_tide_hist["실측조위"].max()
            _tmin = df_tide_hist["실측조위"].min()
            col2.metric("최고 조위", f"{_tmax:.1f} cm" if pd.notna(_tmax) else "N/A")
            col3.metric("최저 조위", f"{_tmin:.1f} cm" if pd.notna(_tmin) else "N/A")
            col4.metric("데이터 건수", f"{len(df_tide_hist):,}건")

            fig_tide_hist = go.Figure()
            fig_tide_hist.add_trace(go.Scatter(
                x=df_tide_hist["일시"], y=df_tide_hist["실측조위"],
                name="실측 조위", mode="lines",
                line=dict(color="#2c3e50", width=1.5),
            ))
            fig_tide_hist.update_layout(
                height=500,
                margin=dict(l=40, r=40, t=30, b=30),
                yaxis_title="조위 (cm)",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                hovermode="x unified",
            )
            st.plotly_chart(fig_tide_hist, width="stretch")

            with st.expander("데이터 상세"):
                st.dataframe(df_tide_hist, width="stretch", hide_index=True)

    elif tide_mode == "미래 예측":
        # ── 기존 예측 모드 ──
        st.subheader("ConvLSTM 조위 예보")

        with st.spinner("7일 데이터 수집 및 롤링 예측 중..."):
            tide_uni = tide_unified_prediction(selected_tide_station)

        if "error" in tide_uni:
            st.error(f"조위 예측 오류: {tide_uni['error']}")
        else:
            t_obs_times = tide_uni["obs_times"]
            t_obs_tides = tide_uni["obs_tides"]
            t_retro = tide_uni["retro"]
            t_future = tide_uni["future"]
            t_step_errors = tide_uni["per_step_errors"]
            t_retro_mae = tide_uni["retro_mae"]

            t_future_vals = [p["pred"] for p in t_future]

            # ------ 지표 ------
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("예보 최고 조위", f"{max(t_future_vals):.1f} cm")
            col2.metric("예보 최저 조위", f"{min(t_future_vals):.1f} cm")
            col3.metric("예보 조차", f"{max(t_future_vals) - min(t_future_vals):.1f} cm")
            col4.metric("검증 MAE", f"{t_retro_mae} cm")

            # ------ 통합 차트 ------
            fig_tide = go.Figure()

            now_time_tide = t_obs_times[-1]
            first_time_tide = t_obs_times[0]
            future_end_tide = t_future[-1]["datetime"]

            # 배경 영역
            fig_tide.add_vrect(
                x0=first_time_tide, x1=now_time_tide,
                fillcolor="rgba(200,200,200,0.08)",
                layer="below", line_width=0,
            )
            fig_tide.add_vrect(
                x0=now_time_tide, x1=future_end_tide,
                fillcolor="rgba(52,152,219,0.06)",
                layer="below", line_width=0,
            )

            # 실측 조위 (7일 연속 실선)
            fig_tide.add_trace(go.Scatter(
                x=t_obs_times, y=t_obs_tides,
                name="실측 조위",
                mode="lines", line=dict(color="#2c3e50", width=2),
            ))

            # 회고 예측 (전 구간, 점선 + circle-open)
            if t_retro:
                r_times = [p["datetime"] for p in t_retro]
                r_preds = [p["pred"] for p in t_retro]
                fig_tide.add_trace(go.Scatter(
                    x=r_times, y=r_preds,
                    name="검증 예보",
                    mode="lines+markers",
                    line=dict(color="#e67e22", width=1.5, dash="dot"),
                    marker=dict(size=4, symbol="circle-open",
                                line=dict(width=1.5, color="#e67e22")),
                ))

            # 미래 예측 (dash + markers)
            f_times = [p["datetime"] for p in t_future]
            fig_tide.add_trace(go.Scatter(
                x=f_times, y=t_future_vals,
                name="예보 (ConvLSTM)",
                mode="lines+markers",
                line=dict(color="#3498db", width=2, dash="dash"),
                marker=dict(size=5),
            ))

            # 오차 밴드 (롤링 회고 per-step 오차 기반)
            if t_step_errors:
                n_band = min(len(t_future_vals), len(t_step_errors))
                _add_error_band(
                    fig_tide,
                    f_times[:n_band],
                    t_future_vals[:n_band],
                    t_step_errors[:n_band],
                    "rgba(52,152,219,0.15)",
                    name="조위",
                    show_legend=True,
                )

            # "현재" 구분선
            fig_tide.add_shape(
                type="line",
                x0=now_time_tide, x1=now_time_tide, y0=0, y1=1,
                xref="x", yref="paper",
                line=dict(color="#7f8c8d", width=2, dash="dash"),
            )
            fig_tide.add_annotation(
                x=now_time_tide, y=1, yref="paper",
                text="현재", showarrow=False,
                font=dict(color="#7f8c8d", size=12),
                xanchor="right", yanchor="bottom",
            )

            fig_tide.update_layout(
                height=500,
                yaxis_title="조위 (cm)",
                margin=dict(l=40, r=40, t=30, b=30),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                hovermode="x unified",
            )
            st.plotly_chart(fig_tide, width="stretch")

            # 테이블 접기
            with st.expander("예보 데이터 상세"):
                st.markdown("#### 예보 결과 (24h)")
                df_t = pd.DataFrame(t_future)
                df_t.columns = ["시간", "예보 조위 (cm)"]
                st.dataframe(df_t, width="stretch", hide_index=True)

                if t_retro:
                    st.markdown("---")
                    st.markdown(f"#### 롤링 예보 검증 — MAE: {t_retro_mae} cm")
                    df_retro = pd.DataFrame(t_retro)
                    df_retro.columns = ["시간", "예측 (cm)", "실측 (cm)"]
                    df_retro["오차 (cm)"] = (df_retro["예측 (cm)"] - df_retro["실측 (cm)"]).round(1)
                    st.dataframe(df_retro, width="stretch", hide_index=True)

    # ---- 과거 비교 모드 ----
    elif tide_mode == "과거 비교":
        date_str = compare_date.strftime("%Y%m%d")
        st.subheader(f"예보 정확도 비교 — {compare_date.strftime('%Y-%m-%d')}")

        with st.spinner("과거 비교 데이터 로딩 중..."):
            cmp_result = cached_predict_tide(selected_tide_station, date_str)

        if "error" in cmp_result:
            st.error(f"비교 오류: {cmp_result['error']}")
        else:
            stats = cmp_result.get("statistics", {})
            predictions = cmp_result.get("predictions", [])

            # 지표
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("KHOA MAE", f"{stats.get('khoa_mae_cm', 'N/A')} cm")
            col2.metric("ConvLSTM MAE", f"{stats.get('model_mae_cm', 'N/A')} cm")
            col3.metric("조차", f"{stats.get('tide_range_cm', 'N/A')} cm")
            winner = stats.get("winner", "N/A")
            col4.metric("승자", winner)

            if predictions:
                times = [p["datetime"] for p in predictions]
                actuals = [p["actual_cm"] for p in predictions]
                khoa = [p["khoa_pred_cm"] for p in predictions]
                model_vals = [p["model_pred_cm"] for p in predictions]

                # 시간대별 절대오차 계산 (오차 밴드용)
                khoa_abs_errors = [abs(p["khoa_error"]) for p in predictions]
                model_abs_errors = [abs(p["model_error"]) for p in predictions]

                fig_cmp = go.Figure()
                fig_cmp.add_trace(go.Scatter(
                    x=times, y=actuals, name="실측",
                    mode="lines", line=dict(color="#2c3e50", width=2.5)))
                fig_cmp.add_trace(go.Scatter(
                    x=times, y=khoa, name="KHOA 예측",
                    mode="lines", line=dict(color="#e67e22", width=2, dash="dash")))
                fig_cmp.add_trace(go.Scatter(
                    x=times, y=model_vals, name="ConvLSTM 예측",
                    mode="lines", line=dict(color="#3498db", width=2, dash="dot")))

                # KHOA ±MAE 오차 밴드
                khoa_mae_val = stats.get("khoa_mae_cm", 0)
                _add_error_band(
                    fig_cmp, times, khoa,
                    [khoa_mae_val] * len(khoa),
                    "rgba(230,126,34,0.12)",
                    name="KHOA",
                    show_legend=True,
                )

                # ConvLSTM ±MAE 오차 밴드
                model_mae_val = stats.get("model_mae_cm", 0)
                _add_error_band(
                    fig_cmp, times, model_vals,
                    [model_mae_val] * len(model_vals),
                    "rgba(52,152,219,0.12)",
                    name="ConvLSTM",
                    show_legend=True,
                )

                fig_cmp.update_layout(
                    height=450,
                    yaxis_title="조위 (cm)",
                    margin=dict(l=40, r=40, t=30, b=30),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                    hovermode="x unified",
                )
                st.plotly_chart(fig_cmp, width="stretch")

                with st.expander("상세 데이터"):
                    df_cmp = pd.DataFrame(predictions)
                    df_cmp = df_cmp.rename(columns={
                        "datetime": "시간", "actual_cm": "실측 (cm)",
                        "khoa_pred_cm": "KHOA (cm)", "model_pred_cm": "ConvLSTM (cm)",
                        "khoa_error": "KHOA 오차", "model_error": "모델 오차",
                    })
                    df_cmp = df_cmp.drop(columns=["hour"], errors="ignore")
                    st.dataframe(df_cmp, width="stretch", hide_index=True)

    # ---- 다일 비교 모드 ----
    elif tide_mode == "다일 비교":
        start_str = multi_start_date.strftime("%Y%m%d")
        st.subheader(f"기간별 예보 성능 분석 — {multi_start_date} ~ {multi_days}일")

        with st.spinner("다일 비교 분석 중 (시간이 소요될 수 있습니다)..."):
            multi_result = cached_compare_tide(selected_tide_station, start_str, multi_days)

        if "error" in multi_result:
            st.error(f"다일 비교 오류: {multi_result['error']}")
        else:
            summary = multi_result.get("summary", {})
            daily = multi_result.get("daily_results", [])

            # 요약 지표
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("평균 KHOA MAE", f"{summary.get('avg_khoa_mae_cm', 'N/A')} cm")
            col2.metric("평균 ConvLSTM MAE", f"{summary.get('avg_model_mae_cm', 'N/A')} cm")
            col3.metric(
                "승패",
                f"ConvLSTM {summary.get('model_wins', 0)} : {summary.get('khoa_wins', 0)} KHOA",
            )
            col4.metric("종합 승자", summary.get("overall_winner", "N/A"))

            if daily:
                dates = [d["date"] for d in daily]
                khoa_maes = [d["khoa_mae_cm"] for d in daily]
                model_maes = [d["model_mae_cm"] for d in daily]

                fig_multi = go.Figure()
                fig_multi.add_trace(go.Bar(
                    x=dates, y=khoa_maes, name="KHOA MAE",
                    marker_color="#e67e22", opacity=0.8))
                fig_multi.add_trace(go.Bar(
                    x=dates, y=model_maes, name="ConvLSTM MAE",
                    marker_color="#3498db", opacity=0.8))
                fig_multi.update_layout(
                    barmode="group",
                    height=400,
                    yaxis_title="MAE (cm)",
                    margin=dict(l=40, r=40, t=30, b=30),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                )
                st.plotly_chart(fig_multi, width="stretch")

                # 승자 요약 테이블
                with st.expander("일별 상세"):
                    df_daily = pd.DataFrame(daily)
                    df_daily = df_daily.rename(columns={
                        "date": "날짜", "tide_range_cm": "조차 (cm)",
                        "khoa_mae_cm": "KHOA MAE", "model_mae_cm": "ConvLSTM MAE",
                        "khoa_rmse_cm": "KHOA RMSE", "model_rmse_cm": "ConvLSTM RMSE",
                        "winner": "승자",
                    })
                    st.dataframe(df_daily, width="stretch", hide_index=True)
