"""
FastAPI 예측 서버
=================
mcp_server.py의 모델/데이터 함수를 재사용하여 REST API로 서빙.

실행:
    cd MCP_test && python prediction_server.py
    또는: uvicorn prediction_server:app --host 0.0.0.0 --port 8000
"""

import os
import time
import logging

logger = logging.getLogger(__name__)

# API 키 설정 (import 전에 설정해야 mcp_server 모듈이 읽을 수 있음)
os.environ.setdefault("KMA_API_KEY", "o9_I2fLXS3SfyNny12t0bA")

import json
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional

from mcp_server import (
    STATION_INFO,
    TIDE_STATION_INFO,
    _get_lstm_transformer,
    _get_kma_client,
    _get_tide_model,
    _get_khoa_client,
)
from db_manager import OceanDB

app = FastAPI(title="Ocean Prediction API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# 데이터 fetching (DB 없이 API 직접 호출)
# ---------------------------------------------------------------------------

def _fetch_wave_data(station_id: str, hours: int = 120) -> pd.DataFrame:
    """KMA API에서 파고 데이터를 가져온다."""
    try:
        from db_manager import OceanDB
        db = OceanDB()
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
                df = df.rename(columns={"유의파고(m)": "significant_wave_height"})
                if "wind_u" in df.columns and df["wind_u"].isna().all():
                    ws = df["풍속(m/s)"].fillna(0)
                    wd = df["풍향(deg)"].fillna(0)
                    wd_rad = np.deg2rad(wd)
                    df["wind_u"] = -ws * np.sin(wd_rad)
                    df["wind_v"] = -ws * np.cos(wd_rad)
                return df
    except Exception:
        pass

    client = _get_kma_client()
    return client.fetch_wave_data(station_id, hours=hours)


def _fetch_tide_1min_to_hourly(obs_code: str, date_strings: list[str]) -> pd.DataFrame:
    """KHOA Open API에서 1분 단위 데이터를 가져와 정시 ±2분 평균으로 변환."""
    import requests as req

    KHOA_KEY = os.environ.get("KHOA_API_KEY", "OZ3cPtCZSsm1lOx0XIdpEg==")
    base_url = "https://www.khoa.go.kr/api/oceangrid"

    all_obs: list[dict] = []
    all_pred: list[dict] = []

    for date_str in date_strings:
        # 실측 (1분 단위)
        try:
            resp = req.get(
                f"{base_url}/tideObs/search.do",
                params={"ServiceKey": KHOA_KEY, "ObsCode": obs_code, "Date": date_str, "ResultType": "json"},
                timeout=15,
            )
            if resp.ok:
                items = resp.json().get("result", {}).get("data", [])
                for item in items:
                    rt, tl = item.get("record_time", ""), item.get("tide_level", "")
                    if rt and tl:
                        try:
                            all_obs.append({"일시": pd.Timestamp(rt), "조위": float(tl)})
                        except (ValueError, TypeError):
                            pass
        except Exception:
            pass

        # KHOA 천문조 예측 (정시 단위)
        try:
            resp = req.get(
                f"{base_url}/tideObsPre/search.do",
                params={"ServiceKey": KHOA_KEY, "ObsCode": obs_code, "Date": date_str, "ResultType": "json"},
                timeout=15,
            )
            if resp.ok:
                items = resp.json().get("result", {}).get("data", [])
                for item in items:
                    rt, tl = item.get("record_time", ""), item.get("tide_level", "")
                    if rt and tl:
                        try:
                            ts = pd.Timestamp(rt)
                            if ts.minute == 0:
                                all_pred.append({"일시": ts, "KHOA예측": float(tl)})
                        except (ValueError, TypeError):
                            pass
        except Exception:
            pass

        time.sleep(0.05)

    if not all_obs:
        return pd.DataFrame()

    df_min = pd.DataFrame(all_obs).sort_values("일시").drop_duplicates(subset=["일시"]).reset_index(drop=True)

    # 정시 값: 전후 ±2분 (최대 5포인트) 평균
    min_hour = df_min["일시"].min().floor("h")
    max_hour = df_min["일시"].max().floor("h")
    hourly_index = pd.date_range(min_hour, max_hour, freq="h")

    hourly_rows = []
    for h in hourly_index:
        window = df_min[
            (df_min["일시"] >= h - timedelta(minutes=2)) &
            (df_min["일시"] <= h + timedelta(minutes=2))
        ]
        if not window.empty:
            hourly_rows.append({"일시": h, "실측조위": round(float(window["조위"].mean()), 1)})

    if not hourly_rows:
        return pd.DataFrame()

    df_hourly = pd.DataFrame(hourly_rows)

    if all_pred:
        df_pred = pd.DataFrame(all_pred).sort_values("일시").drop_duplicates(subset=["일시"])
        df_hourly = df_hourly.merge(df_pred, on="일시", how="left")
    else:
        df_hourly["KHOA예측"] = np.nan

    return df_hourly.sort_values("일시").reset_index(drop=True)


def _fetch_tide_data(obs_code: str, days: int = 7) -> pd.DataFrame:
    """DB 우선 조회 → 부족한 날짜만 KHOA Open API 1분 단위로 보충 (하이브리드).

    1. DB에서 기존 데이터 조회
    2. 커버리지 부족한 날짜 파악
    3. 부족한 날짜만 KHOA API 1분 단위 수집 → 정시 ±2분 평균
    4. DB + API 데이터 병합, 새 데이터 DB 저장
    """
    end = datetime.now()
    start = end - timedelta(days=days)
    start_iso = start.strftime("%Y-%m-%d %H:%M:%S")
    end_iso = end.strftime("%Y-%m-%d %H:%M:%S")

    # Phase 1: DB 조회
    db_df = pd.DataFrame()
    try:
        from db_manager import OceanDB
        db = OceanDB()
        db_df = db.get_tide_observations(obs_code, start_iso, end_iso)
    except Exception:
        pass

    # Phase 2: DB에 있는 날짜 파악
    db_dates: set[str] = set()
    if not db_df.empty:
        for t in db_df["일시"]:
            db_dates.add(pd.Timestamp(t).strftime("%Y%m%d"))

    # 전체 날짜 목록
    base_date = (datetime.now().date() - timedelta(days=days))
    all_dates = [(base_date + timedelta(days=d)).strftime("%Y%m%d") for d in range(days + 1)]

    # 부족한 날짜 (DB에 해당 날짜 데이터가 없는 것)
    missing_dates = [d for d in all_dates if d not in db_dates]

    # Phase 3: 부족한 날짜만 API 1분 단위 보충
    api_df = pd.DataFrame()
    if missing_dates:
        api_df = _fetch_tide_1min_to_hourly(obs_code, missing_dates)
        # 새 데이터 DB 저장
        if not api_df.empty:
            try:
                from db_manager import OceanDB
                db = OceanDB()
                saved = db.save_tide_observations(obs_code, api_df)
                logger.info(f"[tide_obs] {obs_code}: API 보충 {saved}건 저장 ({len(missing_dates)}일)")
            except Exception as e:
                logger.warning(f"[tide_obs] {obs_code}: DB 저장 실패 - {e}")

    # Phase 4: 병합
    if not db_df.empty and not api_df.empty:
        merged = pd.concat([db_df, api_df], ignore_index=True)
        merged = merged.sort_values("일시").drop_duplicates(subset=["일시"]).reset_index(drop=True)
        return merged
    elif not db_df.empty:
        return db_df
    elif not api_df.empty:
        return api_df
    else:
        # 최종 fallback
        fetch_start = base_date.strftime("%Y%m%d")
        client = _get_khoa_client()
        return client.fetch_tide_data(obs_code, fetch_start, days=days)


# ---------------------------------------------------------------------------
# 예측 로직 (streamlit_app.py에서 추출, Streamlit 의존성 제거)
# ---------------------------------------------------------------------------

def wave_unified_prediction(station_id: str) -> dict:
    """120h 데이터로 롤링 회고 검증 + 미래 예측 수행."""
    import torch

    cache = _get_lstm_transformer()
    model = cache["model"]
    scaler_X = cache["scaler_X"]
    scaler_y = cache["scaler_y"]
    device = cache["device"]

    INPUT_LEN = 48

    df = _fetch_wave_data(station_id, hours=120)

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

    _output_cache: dict = {}

    def _infer(start_idx: int):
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

    retro: dict = {}
    per_step_errors: dict = {}
    retro_mae: dict = {}

    for horizon_key, horizon_len in [("6h", 6), ("12h", 12), ("24h", 24)]:
        all_records = []
        retro_seen = set()
        step_errors_by_pos = [[] for _ in range(horizon_len)]

        start = 0
        while start + INPUT_LEN < n:
            output = _infer(start)
            pred = output[horizon_key]
            pred_start = start + INPUT_LEN

            for j in range(horizon_len):
                idx = pred_start + j
                if idx < n:
                    t_str = str(pd.Timestamp(times_all[idx]))
                    if t_str not in retro_seen:
                        retro_seen.add(t_str)
                        p = round(float(pred[j]), 3)
                        a = round(float(wave_all[idx]), 3)
                        all_records.append({
                            "datetime": t_str,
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

    future_output = _infer(n - INPUT_LEN)
    last_time = pd.Timestamp(times_all[-1])

    future: dict = {}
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
        "obs_wind_speeds": [float(v) if pd.notna(v) else None for v in obs_wind_speeds],
        "obs_wind_dirs": [float(v) if pd.notna(v) else None for v in obs_wind_dirs],
        "retro": retro,
        "future": future,
        "per_step_errors": per_step_errors,
        "retro_mae": retro_mae,
    }


def tide_unified_prediction(obs_code: str) -> dict:
    """KHOA 7일 데이터로 조위 롤링 회고 검증 + 미래 예측 수행."""
    import torch

    station_info = TIDE_STATION_INFO[obs_code]
    group = station_info["group"]

    cache = _get_tide_model(group)
    model = cache["model"]
    scaler = cache["scaler"]
    device = cache["device"]
    input_size = cache.get("input_size", 3)

    INPUT_LEN = 24
    M2_PERIOD = 12.42

    df = _fetch_tide_data(obs_code, days=7)

    if df.empty or len(df) < INPUT_LEN:
        return {"error": f"데이터 부족 (수집: {len(df)}행, 최소 {INPUT_LEN}행 필요)"}

    df = df.sort_values("일시").reset_index(drop=True)

    # 연속 정시 reindex → 결측 시간대를 보간으로 채움
    full_range = pd.date_range(df["일시"].min(), df["일시"].max(), freq="h")
    df = df.set_index("일시").reindex(full_range).rename_axis("일시").reset_index()
    df["실측조위"] = df["실측조위"].interpolate(method="linear", limit_direction="both")
    if "KHOA예측" in df.columns:
        df["KHOA예측"] = df["KHOA예측"].interpolate(method="linear", limit_direction="both")
    df = df.dropna(subset=["실측조위"]).reset_index(drop=True)

    df["hour"] = df["일시"].dt.hour
    df["sin_hour"] = np.sin(2 * np.pi * df["hour"] / M2_PERIOD)
    df["cos_hour"] = np.cos(2 * np.pi * df["hour"] / M2_PERIOD)

    n = len(df)
    if n < INPUT_LEN:
        return {"error": f"결측 제거 후 데이터 부족 ({n}행)"}

    if input_size == 1:
        feature_data = df[["실측조위"]].values
    else:
        feature_data = df[["실측조위", "sin_hour", "cos_hour"]].values
    feature_scaled = scaler.transform(feature_data)

    tide_all = df["실측조위"].values
    times_all = df["일시"].values

    obs_times = [str(pd.Timestamp(t)) for t in times_all]
    obs_tides = [round(float(v), 1) for v in tide_all]

    def _infer(start_idx: int):
        seq = feature_scaled[start_idx : start_idx + INPUT_LEN]
        X = torch.tensor(seq, dtype=torch.float32).unsqueeze(0).to(device)
        with torch.no_grad():
            y_scaled = model(X).cpu().numpy().flatten()
        if input_size == 1:
            return scaler.inverse_transform(y_scaled.reshape(-1, 1)).flatten()
        else:
            dummy = np.zeros(INPUT_LEN)
            pred_features = np.column_stack([y_scaled, dummy, dummy])
            return scaler.inverse_transform(pred_features)[:, 0]

    retro_records = []
    retro_seen = set()
    step_errors = [[] for _ in range(INPUT_LEN)]

    start = 0
    while start + INPUT_LEN < n:
        pred = _infer(start)
        pred_start = start + INPUT_LEN

        for j in range(INPUT_LEN):
            idx = pred_start + j
            if idx < n:
                t_str = str(pd.Timestamp(times_all[idx]))
                if t_str not in retro_seen:
                    retro_seen.add(t_str)
                    p = round(float(pred[j]), 1)
                    a = round(float(tide_all[idx]), 1)
                    retro_records.append({
                        "datetime": t_str,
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


def _fetch_tide_data_range(obs_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    """KHOA Open API 1분 단위 데이터로 특정 기간 조위 조회 (정시 ±2분 평균).

    DB 우선 조회 후, 데이터 부족 시 KHOA Open API fallback.
    """
    dt_start = start_date + " 00:00:00"
    dt_end = end_date + " 23:59:59"
    try:
        df = _db.get_tide_observations(obs_code, dt_start, dt_end)
        if not df.empty and len(df) >= 24:
            return df
    except Exception:
        pass

    # KHOA Open API 1분 단위 데이터 수집
    import requests as req

    KHOA_KEY = os.environ.get("KHOA_API_KEY", "OZ3cPtCZSsm1lOx0XIdpEg==")
    base_url = "https://www.khoa.go.kr/api/oceangrid"

    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
    end_dt = datetime.strptime(end_date, "%Y-%m-%d")
    total_days = (end_dt - start_dt).days + 1

    all_obs: list[dict] = []
    all_pred: list[dict] = []

    for d in range(min(total_days, 31)):
        date_str = (start_dt + timedelta(days=d)).strftime("%Y%m%d")

        try:
            resp = req.get(
                f"{base_url}/tideObs/search.do",
                params={"ServiceKey": KHOA_KEY, "ObsCode": obs_code, "Date": date_str, "ResultType": "json"},
                timeout=15,
            )
            if resp.ok:
                items = resp.json().get("result", {}).get("data", [])
                for item in items:
                    rt, tl = item.get("record_time", ""), item.get("tide_level", "")
                    if rt and tl:
                        try:
                            all_obs.append({"일시": pd.Timestamp(rt), "조위": float(tl)})
                        except (ValueError, TypeError):
                            pass
        except Exception:
            pass

        try:
            resp = req.get(
                f"{base_url}/tideObsPre/search.do",
                params={"ServiceKey": KHOA_KEY, "ObsCode": obs_code, "Date": date_str, "ResultType": "json"},
                timeout=15,
            )
            if resp.ok:
                items = resp.json().get("result", {}).get("data", [])
                for item in items:
                    rt, tl = item.get("record_time", ""), item.get("tide_level", "")
                    if rt and tl:
                        try:
                            ts = pd.Timestamp(rt)
                            if ts.minute == 0:
                                all_pred.append({"일시": ts, "KHOA예측": float(tl)})
                        except (ValueError, TypeError):
                            pass
        except Exception:
            pass

        time.sleep(0.05)

    if not all_obs:
        # fallback: 기존 client
        fetch_start = start_dt.strftime("%Y%m%d")
        client = _get_khoa_client()
        return client.fetch_tide_data(obs_code, fetch_start, days=min(total_days, 31))

    df_min = pd.DataFrame(all_obs).sort_values("일시").drop_duplicates(subset=["일시"]).reset_index(drop=True)

    min_hour = df_min["일시"].min().floor("h")
    max_hour = df_min["일시"].max().floor("h")
    hourly_index = pd.date_range(min_hour, max_hour, freq="h")

    hourly_rows = []
    for h in hourly_index:
        window = df_min[
            (df_min["일시"] >= h - timedelta(minutes=2)) &
            (df_min["일시"] <= h + timedelta(minutes=2))
        ]
        if not window.empty:
            hourly_rows.append({"일시": h, "실측조위": round(float(window["조위"].mean()), 1)})

    if not hourly_rows:
        fetch_start = start_dt.strftime("%Y%m%d")
        client = _get_khoa_client()
        return client.fetch_tide_data(obs_code, fetch_start, days=min(total_days, 31))

    df_hourly = pd.DataFrame(hourly_rows)

    if all_pred:
        df_pred = pd.DataFrame(all_pred).sort_values("일시").drop_duplicates(subset=["일시"])
        df_hourly = df_hourly.merge(df_pred, on="일시", how="left")
    else:
        df_hourly["KHOA예측"] = np.nan

    # DB에 저장
    result = df_hourly.sort_values("일시").reset_index(drop=True)
    if not result.empty:
        try:
            saved = _db.save_tide_observations(obs_code, result)
            logger.info(f"[tide_obs] {obs_code}: {saved}건 저장 (KHOA Open API)")
        except Exception as e:
            logger.warning(f"[tide_obs] {obs_code}: DB 저장 실패 - {e}")

    return result


def tide_historical_prediction(obs_code: str, start_date: str, end_date: str) -> dict:
    """과거 기간에 대한 조위 AI 롤링 예측 수행.

    Args:
        obs_code: 관측소 코드 (예: "DT_0001")
        start_date: 시작 날짜 (YYYY-MM-DD)
        end_date: 종료 날짜 (YYYY-MM-DD)
    """
    import torch

    if obs_code not in TIDE_STATION_INFO:
        return {"predictions": [], "error": f"지원하지 않는 관측소: {obs_code}"}

    station_info = TIDE_STATION_INFO[obs_code]
    group = station_info["group"]

    cache = _get_tide_model(group)
    model = cache["model"]
    scaler = cache["scaler"]
    device = cache["device"]

    INPUT_LEN = 24
    M2_PERIOD = 12.42

    # Extra 24h before start for first prediction window
    fetch_start = (datetime.strptime(start_date, "%Y-%m-%d") - timedelta(hours=24)).strftime("%Y-%m-%d")
    df = _fetch_tide_data_range(obs_code, fetch_start, end_date)

    if df.empty or len(df) < INPUT_LEN:
        return {"predictions": [], "error": f"데이터 부족 ({len(df)}행)"}

    input_size = cache.get("input_size", 3)

    df = df.sort_values("일시").reset_index(drop=True)

    # 연속 정시 reindex → 결측 시간대를 보간으로 채움
    full_range = pd.date_range(df["일시"].min(), df["일시"].max(), freq="h")
    df = df.set_index("일시").reindex(full_range).rename_axis("일시").reset_index()
    df["실측조위"] = df["실측조위"].interpolate(method="linear", limit_direction="both")
    if "KHOA예측" in df.columns:
        df["KHOA예측"] = df["KHOA예측"].interpolate(method="linear", limit_direction="both")
    df = df.dropna(subset=["실측조위"]).reset_index(drop=True)

    df["hour"] = df["일시"].dt.hour
    df["sin_hour"] = np.sin(2 * np.pi * df["hour"] / M2_PERIOD)
    df["cos_hour"] = np.cos(2 * np.pi * df["hour"] / M2_PERIOD)

    n = len(df)
    if n < INPUT_LEN:
        return {"predictions": [], "error": f"결측 제거 후 데이터 부족 ({n}행)"}

    if input_size == 1:
        feature_data = df[["실측조위"]].values
    else:
        feature_data = df[["실측조위", "sin_hour", "cos_hour"]].values
    feature_scaled = scaler.transform(feature_data)

    tide_all = df["실측조위"].values
    times_all = df["일시"].values

    def _infer(start_idx: int):
        seq = feature_scaled[start_idx : start_idx + INPUT_LEN]
        X = torch.tensor(seq, dtype=torch.float32).unsqueeze(0).to(device)
        with torch.no_grad():
            y_scaled = model(X).cpu().numpy().flatten()
        if input_size == 1:
            return scaler.inverse_transform(y_scaled.reshape(-1, 1)).flatten()
        else:
            dummy = np.zeros(INPUT_LEN)
            pred_features = np.column_stack([y_scaled, dummy, dummy])
            return scaler.inverse_transform(pred_features)[:, 0]

    # Rolling predictions
    predictions = []
    seen: set[str] = set()
    range_start = pd.Timestamp(start_date)

    start = 0
    while start + INPUT_LEN <= n:
        pred = _infer(start)
        pred_start = start + INPUT_LEN

        for j in range(INPUT_LEN):
            idx = pred_start + j
            if idx < n:
                t = pd.Timestamp(times_all[idx])
                t_str = str(t)
                if t >= range_start and t_str not in seen:
                    seen.add(t_str)
                    predictions.append({
                        "datetime": t_str,
                        "ai_prediction": round(float(pred[j]), 1),
                        "actual": round(float(tide_all[idx]), 1),
                    })

        start += INPUT_LEN

    return {"predictions": predictions, "count": len(predictions)}


# ---------------------------------------------------------------------------
# FastAPI 엔드포인트
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    wave_stations = list(STATION_INFO.keys())
    tide_stations = list(TIDE_STATION_INFO.keys())
    return {
        "status": "ok",
        "wave_stations": wave_stations,
        "tide_stations": tide_stations,
    }


@app.get("/wave/predict")
async def wave_predict(station: str = Query(default="22108")):
    if station not in STATION_INFO:
        return {"error": f"지원하지 않는 관측소: {station}. 지원: {list(STATION_INFO.keys())}"}
    try:
        result = wave_unified_prediction(station)
        return result
    except Exception as e:
        return {"error": str(e)}


@app.get("/tide/predict")
async def tide_predict(station: str = Query(default="DT_0001")):
    if station not in TIDE_STATION_INFO:
        return {"error": f"지원하지 않는 관측소: {station}. 지원: {list(TIDE_STATION_INFO.keys())}"}
    try:
        result = tide_unified_prediction(station)
        return result
    except Exception as e:
        return {"error": str(e)}


# ---------------------------------------------------------------------------
# DB 조회 엔드포인트 (Next.js API routes에서 호출)
# ---------------------------------------------------------------------------

_db = OceanDB()


@app.get("/wave/data")
async def wave_data(
    station: str = Query(default="22108"),
    hours: Optional[int] = Query(default=None),
    start: Optional[str] = Query(default=None, description="YYYY-MM-DD"),
    end: Optional[str] = Query(default=None, description="YYYY-MM-DD"),
):
    """DB에서 파고 관측 데이터 조회. Next.js 기존 응답 포맷과 동일."""
    try:
        if start:
            dt_start = start + " 00:00:00"
            dt_end = (end or datetime.now().strftime("%Y-%m-%d")) + " 23:59:59"
        else:
            h = hours or 120
            dt_end = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            dt_start = (datetime.now() - timedelta(hours=h)).strftime("%Y-%m-%d %H:%M:%S")

        df = _db.get_wave_observations(station, dt_start, dt_end)
        if df.empty:
            return []

        result = []
        for _, row in df.iterrows():
            result.append({
                "datetime": str(row["일시"]),
                "wave_height": _none_float(row.get("유의파고(m)")),
                "max_wave": _none_float(row.get("최대파고(m)")),
                "wind_speed": _none_float(row.get("풍속(m/s)")),
                "wind_dir": _none_float(row.get("풍향(deg)")),
                "wave_period": _none_float(row.get("파주기(sec)")),
                "water_temp": _none_float(row.get("수온(°C)")),
            })
        return result
    except Exception as e:
        return {"error": str(e)}


@app.get("/tide/data")
async def tide_data(
    station: str = Query(default="DT_0001"),
    days: Optional[int] = Query(default=None),
    start: Optional[str] = Query(default=None, description="YYYY-MM-DD"),
    end: Optional[str] = Query(default=None, description="YYYY-MM-DD"),
):
    """DB에서 조위 관측 데이터 조회. Next.js 기존 응답 포맷과 동일."""
    try:
        if start:
            dt_start = start + " 00:00:00"
            dt_end = (end or datetime.now().strftime("%Y-%m-%d")) + " 23:59:59"
        else:
            d = days or 7
            dt_end = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            dt_start = (datetime.now() - timedelta(days=d)).strftime("%Y-%m-%d %H:%M:%S")

        df = _db.get_tide_observations(station, dt_start, dt_end)
        if df.empty:
            return []

        result = []
        for _, row in df.iterrows():
            result.append({
                "datetime": str(row["일시"]),
                "tide_level": _none_float(row.get("실측조위")),
                "khoa_prediction": _none_float(row.get("KHOA예측")),
            })
        return result
    except Exception as e:
        return {"error": str(e)}


@app.get("/tide/retro-predict")
async def tide_retro_predict(
    station: str = Query(default="DT_0001"),
    start: str = Query(description="YYYY-MM-DD"),
    end: str = Query(description="YYYY-MM-DD"),
):
    """과거 기간에 대한 조위 AI 롤링 예측 수행."""
    if station not in TIDE_STATION_INFO:
        return {"predictions": [], "error": f"지원하지 않는 관측소: {station}"}
    try:
        result = tide_historical_prediction(station, start, end)
        return result
    except Exception as e:
        return {"predictions": [], "error": str(e)}


@app.get("/tide/prediction-history")
async def tide_prediction_history(
    station: str = Query(default="DT_0001"),
    start: Optional[str] = Query(default=None, description="YYYY-MM-DD"),
    end: Optional[str] = Query(default=None, description="YYYY-MM-DD"),
):
    """DB에서 조위 AI 예측 이력 조회 (target_time 기준)."""
    try:
        dt_start = (start or "2025-01-01") + " 00:00:00"
        dt_end = (end or datetime.now().strftime("%Y-%m-%d")) + " 23:59:59"

        conn = _db._get_conn()
        try:
            query = """
                SELECT target_time, predicted_value, actual_value
                FROM tide_predictions
                WHERE obs_code = ?
                  AND target_time BETWEEN ? AND ?
                ORDER BY target_time, predicted_at DESC
            """
            rows = conn.execute(query, (station, dt_start, dt_end)).fetchall()

            seen: dict[str, dict] = {}
            for r in rows:
                dt = r["target_time"]
                if dt not in seen:
                    seen[dt] = {
                        "datetime": dt,
                        "ai_prediction": round(r["predicted_value"], 1) if r["predicted_value"] else None,
                    }

            return list(seen.values())
        finally:
            conn.close()
    except Exception as e:
        return {"error": str(e)}


@app.get("/stations")
async def stations():
    """DB에 저장된 모든 관측소 목록과 데이터 범위."""
    try:
        wave = _db.list_wave_stations()
        tide = _db.list_tide_stations()
        return {"wave_stations": wave, "tide_stations": tide}
    except Exception as e:
        return {"error": str(e)}


@app.get("/wave/statistics")
async def wave_statistics(station: str = Query(default="22108")):
    """파고 관측 데이터 통계 요약."""
    try:
        end = datetime.now()
        start = end - timedelta(hours=120)
        rows = _db.get_wave_observations(
            station, start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M")
        )
        if not rows:
            kma = _get_kma_client()
            df = kma.fetch_wave_data(station, hours=120)
            if df is not None and len(df) > 0:
                heights = df["유의파고"].dropna().astype(float).tolist()
            else:
                return {"error": "데이터를 가져올 수 없습니다."}
        else:
            heights = [float(r["유의파고"]) for r in rows if r.get("유의파고") is not None]

        if not heights:
            return {"error": "유효한 파고 데이터가 없습니다."}

        name = STATION_INFO.get(station, {}).get("name", station)
        return {
            "station_id": station,
            "station_name": name,
            "count": len(heights),
            "period_hours": 120,
            "mean": round(sum(heights) / len(heights), 2),
            "max": round(max(heights), 2),
            "min": round(min(heights), 2),
            "std": round((sum((h - sum(heights)/len(heights))**2 for h in heights) / len(heights))**0.5, 2),
            "latest": round(heights[-1], 2) if heights else None,
            "trend": "상승" if len(heights) >= 6 and sum(heights[-3:]) / 3 > sum(heights[:3]) / 3 else "하강" if len(heights) >= 6 and sum(heights[-3:]) / 3 < sum(heights[:3]) / 3 else "보합",
        }
    except Exception as e:
        return {"error": str(e)}


@app.get("/tide/compare")
async def tide_compare(
    station: str = Query(default="DT_0001"),
    start: str = Query(description="YYYYMMDD"),
    days: int = Query(default=5),
):
    """실측 vs KHOA예측 vs AI예측 비교."""
    try:
        khoa = _get_khoa_client()
        results = []
        for d in range(days):
            date = (datetime.strptime(start, "%Y%m%d") + timedelta(days=d)).strftime("%Y%m%d")
            try:
                obs_df = khoa.fetch_obs(station, date)
                pred_df = khoa.fetch_prediction(station, date)
                if obs_df is not None and len(obs_df) > 0:
                    for _, row in obs_df.iterrows():
                        entry = {
                            "datetime": str(row.get("datetime", "")),
                            "actual": _none_float(row.get("관측값")),
                        }
                        if pred_df is not None and len(pred_df) > 0:
                            match = pred_df[pred_df["datetime"] == row.get("datetime")]
                            entry["khoa_pred"] = _none_float(match.iloc[0].get("예측값")) if len(match) > 0 else None
                        else:
                            entry["khoa_pred"] = None
                        results.append(entry)
            except Exception:
                continue

        if not results:
            return {"error": "비교 데이터를 가져올 수 없습니다."}

        actuals = [r["actual"] for r in results if r["actual"] is not None]
        khoa_preds = [r["khoa_pred"] for r in results if r["khoa_pred"] is not None and r["actual"] is not None]
        actual_for_khoa = [r["actual"] for r in results if r["khoa_pred"] is not None and r["actual"] is not None]

        name = TIDE_STATION_INFO.get(station, {}).get("name", station)
        resp = {
            "station": station,
            "station_name": name,
            "period": f"{start} ~ {days}일",
            "total_records": len(results),
            "sample": results[:48],  # 최대 2일치 샘플
        }
        if khoa_preds and actual_for_khoa:
            mae = sum(abs(a - p) for a, p in zip(actual_for_khoa, khoa_preds)) / len(khoa_preds)
            resp["khoa_mae_cm"] = round(mae, 1)
        if actuals:
            resp["actual_range"] = {"min": round(min(actuals), 1), "max": round(max(actuals), 1)}

        return resp
    except Exception as e:
        return {"error": str(e)}


def _none_float(val) -> float | None:
    """NaN/None을 JSON-safe None으로 변환."""
    if val is None:
        return None
    try:
        f = float(val)
        if pd.isna(f):
            return None
        return round(f, 4)
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# DB 저장 엔드포인트 (Next.js API routes에서 fire-and-forget으로 호출)
# ---------------------------------------------------------------------------

@app.post("/wave/save-observations")
async def wave_save_observations(request: Request):
    """파고 관측 데이터를 DB에 저장. Next.js wave-data API route에서 호출."""
    try:
        body = await request.json()
        station_id = body.get("station_id")
        records = body.get("records", [])
        if not station_id or not records:
            return {"saved": 0}

        rows = []
        for r in records:
            rows.append((
                station_id,
                r.get("datetime", ""),
                _none_float(r.get("wave_height")),
                _none_float(r.get("max_wave")),
                _none_float(r.get("wind_speed")),
                _none_float(r.get("wind_dir")),
                _none_float(r.get("wave_period")),
                _none_float(r.get("water_temp")),
                None,  # wind_u
                None,  # wind_v
            ))

        inserted = 0
        with _db._write_lock:
            conn = _db._get_conn()
            try:
                cursor = conn.executemany(
                    """INSERT OR IGNORE INTO wave_observations
                       (station_id, observed_at, wave_height, wave_max,
                        wind_speed, wind_dir, wave_period, water_temp, wind_u, wind_v)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    rows,
                )
                inserted = cursor.rowcount
                conn.commit()
            finally:
                conn.close()

        logger.info("wave save: station=%s, received=%d, inserted=%d", station_id, len(records), inserted)
        return {"saved": inserted, "received": len(records)}
    except Exception as e:
        logger.error("wave save error: %s", e)
        return {"error": str(e), "saved": 0}


@app.post("/tide/save-observations")
async def tide_save_observations(request: Request):
    """조위 관측 데이터를 DB에 저장. Next.js tide-data API route에서 호출."""
    try:
        body = await request.json()
        obs_code = body.get("obs_code")
        records = body.get("records", [])
        if not obs_code or not records:
            return {"saved": 0}

        rows = []
        for r in records:
            tide_level = _none_float(r.get("tide_level"))
            khoa_pred = _none_float(r.get("khoa_prediction"))
            # 실측 또는 KHOA예측 중 하나라도 있어야 저장
            if tide_level is None and khoa_pred is None:
                continue
            rows.append((
                obs_code,
                r.get("datetime", ""),
                tide_level,
                khoa_pred,
            ))

        inserted = 0
        with _db._write_lock:
            conn = _db._get_conn()
            try:
                cursor = conn.executemany(
                    """INSERT OR IGNORE INTO tide_observations
                       (obs_code, observed_at, tide_level, khoa_pred)
                       VALUES (?, ?, ?, ?)""",
                    rows,
                )
                inserted = cursor.rowcount
                conn.commit()
            finally:
                conn.close()

        logger.info("tide save: obs_code=%s, received=%d, inserted=%d", obs_code, len(records), inserted)
        return {"saved": inserted, "received": len(records)}
    except Exception as e:
        logger.error("tide save error: %s", e)
        return {"error": str(e), "saved": 0}


@app.on_event("startup")
async def startup_event():
    """FastAPI 시작 시 스케줄러 자동 실행."""
    from scheduler import start_scheduler
    start_scheduler()
    import logging
    logging.getLogger(__name__).info("스케줄러가 FastAPI와 함께 시작되었습니다.")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
