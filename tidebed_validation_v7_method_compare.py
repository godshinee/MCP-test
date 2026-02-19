"""
TideBED v7: KHOA 공식 방식 vs 내 구현 방식 비교
================================================
실측값으로 두 방식의 정확도를 직접 비교

[방식 1] 내 구현 (v3b~v6): 단일 ratio + median shift
  - 조고비 = (전체 tide_range) / (전체 obs_range)
  - 조시차 = median(tide_time - obs_time)
  - 변환: grid = tide_mean + (ref - obs_mean) × ratio

[방식 2] KHOA 공식: 고저조별 개별 처리
  - 고조/저조 시각을 각각 식별
  - 고조 조시차 = 격자점 고조시각 - 기준항 고조시각
  - 저조 조시차 = 격자점 저조시각 - 기준항 저조시각
  - 고조 조고비 = 격자점 고조높이 / 기준항 고조높이
  - 저조 조고비 = 격자점 저조높이 / 기준항 저조높이
  - 변환: 고조/저조 사이를 보간하여 시간별 값 생성

비교 대상:
  [A] TideBED 천문조 (baseline)
  [B] KHOA tideObsPre (관측소 전용)
  [M1] 방식1: 단일 ratio (ref 실측 → 변환)
  [M2] 방식2: KHOA 공식 (ref 실측 → 변환)
  [D] TideBED API의 tide_level 그대로 (=KHOA가 계산한 격자점 천문조)
"""

import os, sys, time, math, json, io
from datetime import datetime, timedelta
from typing import Optional
from scipy.signal import argrelextrema

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

import requests
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("KMA_API_KEY", "o9_I2fLXS3SfyNny12t0bA")
from mcp_server import TIDE_STATION_INFO

KHOA_KEY = os.environ.get("KHOA_API_KEY", "OZ3cPtCZSsm1lOx0XIdpEg==")


# ========================================================================
# ref name → code
# ========================================================================
def build_name_to_code_map():
    m = {}
    for code, info in TIDE_STATION_INFO.items():
        m[info["name_kr"]] = code
    m["인천송도"] = "DT_0052"; m["경인항"] = "DT_0044"
    m["잠진도"] = "DT_0093"; m["굴업도"] = "DT_0065"
    m["복사초"] = "DT_0094"; m["안흥"] = "DT_0067"
    return m
NAME_TO_CODE = build_name_to_code_map()


# ========================================================================
# API
# ========================================================================
def fetch_tidebed(lat, lon, date_str):
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideBedPre/search.do",
            params={"ServiceKey": KHOA_KEY, "Date": date_str,
                    "ObsLon": str(lon), "ObsLat": str(lat), "ResultType": "json"},
            timeout=15)
        if not resp.ok: return None
        result = resp.json().get("result", {})
        return None if "error" in result else result
    except: return None

def fetch_khoa_obs_hourly(obs_code, date_str):
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideObs/search.do",
            params={"ServiceKey": KHOA_KEY, "ObsCode": obs_code, "Date": date_str, "ResultType": "json"},
            timeout=15)
        if not resp.ok: return {}
        items = resp.json().get("result", {}).get("data", [])
        hourly = {}
        for item in items:
            rt, tl = item.get("record_time",""), item.get("tide_level","")
            if not rt or not tl: continue
            try:
                ts = pd.Timestamp(rt); val = float(tl)
                nearest = ts.round("h")
                if abs((ts - nearest).total_seconds()) <= 120:
                    hourly.setdefault(str(nearest), []).append(val)
            except: pass
        return {k: np.mean(v) for k, v in hourly.items()}
    except: return {}

def fetch_khoa_pred_hourly(obs_code, date_str):
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideObsPre/search.do",
            params={"ServiceKey": KHOA_KEY, "ObsCode": obs_code, "Date": date_str, "ResultType": "json"},
            timeout=15)
        if not resp.ok: return {}
        items = resp.json().get("result", {}).get("data", [])
        result = {}
        for item in items:
            rt, tl = item.get("record_time",""), item.get("tide_level","")
            if not rt or not tl: continue
            try:
                ts = pd.Timestamp(rt)
                if ts.minute == 0: result[str(ts)] = float(tl)
            except: pass
        return result
    except: return {}

def haversine_km(lat1, lon1, lat2, lon2):
    R = 6371
    dlat, dlon = math.radians(lat2-lat1), math.radians(lon2-lon1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1))*math.cos(math.radians(lat2))*math.sin(dlon/2)**2
    return R * 2 * math.asin(math.sqrt(a))


# ========================================================================
# TideBED 데이터 파싱 (1분 단위 전체)
# ========================================================================
def parse_tidebed_full(tidebed_result):
    """TideBED 응답에서 1분 단위 전체 데이터 + 메타 추출"""
    meta = tidebed_result.get("meta", {})
    data = tidebed_result.get("data", [])
    ref_station = meta.get("reference_station", "?")

    records = []
    for item in data:
        ot, tt = item.get("obs_time",""), item.get("tide_time","")
        ol, tl = item.get("obs_level",""), item.get("tide_level","")
        if ot and tt and ol and tl:
            try:
                records.append({
                    "obs_time": pd.Timestamp(ot),
                    "tide_time": pd.Timestamp(tt),
                    "obs_level": float(ol),
                    "tide_level": float(tl),
                })
            except: pass

    if not records:
        return None

    df = pd.DataFrame(records)
    return {"ref_station": ref_station, "meta": meta, "df": df}


# ========================================================================
# 방식 1: 단일 ratio (기존)
# ========================================================================
def method1_single_ratio(tidebed_df):
    """기존 방식: 단일 조고비 + median 조시차"""
    obs_levels = tidebed_df["obs_level"].values
    tide_levels = tidebed_df["tide_level"].values

    obs_range = obs_levels.max() - obs_levels.min()
    tide_range = tide_levels.max() - tide_levels.min()
    ratio = tide_range / obs_range if obs_range > 0 else 1.0

    time_shifts = (tidebed_df["tide_time"] - tidebed_df["obs_time"]).dt.total_seconds() / 60
    time_shift = float(time_shifts.median())

    obs_mean = float(obs_levels.mean())
    tide_mean = float(tide_levels.mean())

    return {
        "ratio": round(ratio, 4),
        "time_shift_min": round(time_shift, 1),
        "obs_mean": round(obs_mean, 2),
        "tide_mean": round(tide_mean, 2),
    }

def apply_method1(ref_values, params):
    """방식1 변환 적용"""
    result = {}
    ratio = params["ratio"]
    shift = params["time_shift_min"]
    obs_mean = params["obs_mean"]
    tide_mean = params["tide_mean"]
    for dt_str, val in ref_values.items():
        try:
            ts = pd.Timestamp(dt_str)
            shifted = (ts + pd.Timedelta(minutes=shift)).round("h")
            result[str(shifted)] = tide_mean + (val - obs_mean) * ratio
        except: pass
    return result


# ========================================================================
# 방식 2: KHOA 공식 (고저조별 개별 처리)
# ========================================================================
def find_high_low_tides_idx(levels, order=180):
    """시계열에서 고조/저조 인덱스를 식별 (argrelextrema 기반)

    tide_level은 정수 반올림되어 연속 동일값이 많아 argrelextrema 실패 가능.
    따라서 obs_level (소수점 있음) 기준으로 인덱스를 찾는 것을 권장.
    """
    levels_arr = np.array(levels, dtype=float)

    # argrelextrema: strict greater/less
    high_idx = argrelextrema(levels_arr, np.greater, order=order)[0]
    low_idx = argrelextrema(levels_arr, np.less, order=order)[0]

    # fallback: greater_equal 시도 (정수 반올림 데이터용)
    if len(high_idx) < 2 or len(low_idx) < 2:
        high_idx = argrelextrema(levels_arr, np.greater_equal, order=order)[0]
        low_idx = argrelextrema(levels_arr, np.less_equal, order=order)[0]
        # greater_equal은 플래토 전체를 반환하므로 클러스터 중앙만 취함
        high_idx = _decluster(high_idx, min_gap=order)
        low_idx = _decluster(low_idx, min_gap=order)

    return high_idx, low_idx


def _decluster(indices, min_gap=120):
    """연속/근접 인덱스를 클러스터로 묶어 중앙값만 반환"""
    if len(indices) == 0:
        return indices
    clusters = []
    current = [indices[0]]
    for i in range(1, len(indices)):
        if indices[i] - indices[i-1] <= min_gap:
            current.append(indices[i])
        else:
            clusters.append(current)
            current = [indices[i]]
    clusters.append(current)
    return np.array([c[len(c)//2] for c in clusters])


def method2_khoa_official(tidebed_df):
    """
    KHOA 공식 방식: 고저조별 조시차/조고비

    핵심: obs_level (소수점) 에서 고저조 인덱스를 찾고,
    해당 인덱스의 obs/tide 시간·레벨을 매핑하여 조시차/조고비 산출.
    (tide_level이 정수 반올림이라 직접 극값 탐색 불가)
    """
    obs_times = tidebed_df["obs_time"].values
    obs_levels = tidebed_df["obs_level"].values
    tide_times = tidebed_df["tide_time"].values
    tide_levels = tidebed_df["tide_level"].values

    # obs_level에서 고저조 인덱스 찾기
    high_idx, low_idx = find_high_low_tides_idx(obs_levels, order=180)

    if len(high_idx) < 2 or len(low_idx) < 2:
        high_idx, low_idx = find_high_low_tides_idx(obs_levels, order=120)
    if len(high_idx) < 1 or len(low_idx) < 1:
        high_idx, low_idx = find_high_low_tides_idx(obs_levels, order=60)

    if len(high_idx) == 0 or len(low_idx) == 0:
        return None

    # 같은 인덱스에서 obs/tide 모두 추출
    obs_highs = [(obs_times[i], obs_levels[i]) for i in high_idx]
    obs_lows = [(obs_times[i], obs_levels[i]) for i in low_idx]
    tide_highs = [(tide_times[i], tide_levels[i]) for i in high_idx]
    tide_lows = [(tide_times[i], tide_levels[i]) for i in low_idx]

    # 각 고조별 조시차/조고비 계산
    high_shifts, high_ratios = [], []
    for i in range(len(obs_highs)):
        ot, ol = obs_highs[i]
        tt, tl = tide_highs[i]
        dt_min = (pd.Timestamp(tt) - pd.Timestamp(ot)).total_seconds() / 60
        high_shifts.append(dt_min)
        if ol != 0:
            high_ratios.append(tl / ol)

    low_shifts, low_ratios = [], []
    for i in range(len(obs_lows)):
        ot, ol = obs_lows[i]
        tt, tl = tide_lows[i]
        dt_min = (pd.Timestamp(tt) - pd.Timestamp(ot)).total_seconds() / 60
        low_shifts.append(dt_min)
        if ol != 0:
            low_ratios.append(tl / ol)

    if not high_shifts or not low_shifts:
        return None

    # 평균 고조/저조 레벨 (기준면 보정용)
    obs_high_mean = np.mean([l for _, l in obs_highs])
    obs_low_mean = np.mean([l for _, l in obs_lows])
    tide_high_mean = np.mean([l for _, l in tide_highs])
    tide_low_mean = np.mean([l for _, l in tide_lows])

    return {
        "high_shift_min": round(float(np.mean(high_shifts)), 1),
        "low_shift_min": round(float(np.mean(low_shifts)), 1),
        "high_ratio": round(float(np.mean(high_ratios)), 4) if high_ratios else 1.0,
        "low_ratio": round(float(np.mean(low_ratios)), 4) if low_ratios else 1.0,
        "obs_high_mean": round(obs_high_mean, 2),
        "obs_low_mean": round(obs_low_mean, 2),
        "tide_high_mean": round(tide_high_mean, 2),
        "tide_low_mean": round(tide_low_mean, 2),
        "n_highs": len(obs_highs),
        "n_lows": len(obs_lows),
    }


def apply_method2(ref_values, params, ref_khoa_pred=None):
    """
    방식2 변환 적용: 고저조별 개별 처리

    기본 원리:
    1. ref 값의 시계열에서 현재 위치가 고조에 가까운지 저조에 가까운지 판단
    2. 고조 근처면 고조 조시차/조고비 적용, 저조 근처면 저조 적용
    3. 중간 구간은 선형 보간

    간소화 구현:
    - ref_khoa_pred (천문조)의 고저조 시각을 기준으로 고조/저조 구간 판별
    - 각 시간의 "고조 가중치" 계산 (0=저조, 1=고조)
    - 가중 평균으로 조시차/조고비 적용
    """
    if not ref_khoa_pred:
        # 천문조 없으면 단순 평균 사용
        avg_shift = (params["high_shift_min"] + params["low_shift_min"]) / 2
        avg_ratio = (params["high_ratio"] + params["low_ratio"]) / 2
        obs_mean = (params["obs_high_mean"] + params["obs_low_mean"]) / 2
        tide_mean = (params["tide_high_mean"] + params["tide_low_mean"]) / 2
        result = {}
        for dt_str, val in ref_values.items():
            try:
                ts = pd.Timestamp(dt_str)
                shifted = (ts + pd.Timedelta(minutes=avg_shift)).round("h")
                result[str(shifted)] = tide_mean + (val - obs_mean) * avg_ratio
            except: pass
        return result

    # 천문조에서 고저조 식별
    sorted_times = sorted(ref_khoa_pred.keys())
    pred_levels = [ref_khoa_pred[t] for t in sorted_times]

    if len(pred_levels) < 10:
        # 데이터 부족 → 단순 평균
        avg_shift = (params["high_shift_min"] + params["low_shift_min"]) / 2
        avg_ratio = (params["high_ratio"] + params["low_ratio"]) / 2
        obs_mean = (params["obs_high_mean"] + params["obs_low_mean"]) / 2
        tide_mean = (params["tide_high_mean"] + params["tide_low_mean"]) / 2
        result = {}
        for dt_str, val in ref_values.items():
            try:
                ts = pd.Timestamp(dt_str)
                shifted = (ts + pd.Timedelta(minutes=avg_shift)).round("h")
                result[str(shifted)] = tide_mean + (val - obs_mean) * avg_ratio
            except: pass
        return result

    # 정시 데이터에서 고저조 식별
    highs_idx = argrelextrema(np.array(pred_levels), np.greater, order=3)[0]
    lows_idx = argrelextrema(np.array(pred_levels), np.less, order=3)[0]

    # 각 시간에 대해 고조 가중치 (0~1) 계산
    pred_min = min(pred_levels)
    pred_max = max(pred_levels)
    pred_range = pred_max - pred_min if pred_max > pred_min else 1

    result = {}
    for dt_str, val in ref_values.items():
        try:
            # 이 시간의 천문조 값으로 고조/저조 비율 결정
            pred_val = ref_khoa_pred.get(dt_str)
            if pred_val is None:
                # 가장 가까운 시간의 천문조
                closest = min(sorted_times, key=lambda t: abs((pd.Timestamp(t)-pd.Timestamp(dt_str)).total_seconds()))
                pred_val = ref_khoa_pred[closest]

            # high_weight: 0(저조) ~ 1(고조)
            high_weight = (pred_val - pred_min) / pred_range

            # 가중 조시차/조고비
            shift = params["high_shift_min"] * high_weight + params["low_shift_min"] * (1 - high_weight)
            ratio = params["high_ratio"] * high_weight + params["low_ratio"] * (1 - high_weight)

            # 가중 기준면
            obs_base = params["obs_high_mean"] * high_weight + params["obs_low_mean"] * (1 - high_weight)
            tide_base = params["tide_high_mean"] * high_weight + params["tide_low_mean"] * (1 - high_weight)

            ts = pd.Timestamp(dt_str)
            shifted = (ts + pd.Timedelta(minutes=shift)).round("h")
            grid_val = tide_base + (val - obs_base) * ratio

            result[str(shifted)] = grid_val
        except:
            pass

    return result


# ========================================================================
# 검증
# ========================================================================
def validate_station(target_code, days=3):
    """Self-ref 관측소에서 방식1 vs 방식2 비교"""
    target_info = TIDE_STATION_INFO[target_code]

    print(f"\n{'='*70}")
    print(f"target={target_code}({target_info['name_kr']})")
    print(f"{'='*70}")

    end_date = datetime.now() - timedelta(days=1)
    start_date = end_date - timedelta(days=days-1)
    dates = [(start_date + timedelta(days=d)).strftime("%Y%m%d") for d in range(days)]

    # 1. TideBED
    print("[1] TideBED...")
    all_tidebed_data = []
    all_tide_hourly = {}
    for ds in dates:
        r = fetch_tidebed(target_info["lat"], target_info["lon"], ds)
        if r:
            parsed = parse_tidebed_full(r)
            if parsed:
                all_tidebed_data.append(parsed)
                # 정시 tide_level 추출
                for _, row in parsed["df"].iterrows():
                    tt = row["tide_time"]
                    if tt.minute == 0 and tt.second == 0:
                        all_tide_hourly[str(tt)] = row["tide_level"]
        time.sleep(0.1)

    if not all_tidebed_data:
        print("  [!] TideBED not available"); return None

    ref_station = all_tidebed_data[0]["ref_station"]
    ref_code = NAME_TO_CODE.get(ref_station)
    if not ref_code:
        print(f"  [!] Cannot map '{ref_station}'"); return None

    # 전체 TideBED df 합치기
    combined_df = pd.concat([d["df"] for d in all_tidebed_data], ignore_index=True)
    combined_df = combined_df.sort_values("obs_time").reset_index(drop=True)

    # 방식1 파라미터
    m1_params = method1_single_ratio(combined_df)
    print(f"  M1: ratio={m1_params['ratio']}, shift={m1_params['time_shift_min']}min")

    # 방식2 파라미터
    m2_params = method2_khoa_official(combined_df)
    if m2_params:
        print(f"  M2: high_shift={m2_params['high_shift_min']}min, low_shift={m2_params['low_shift_min']}min")
        print(f"      high_ratio={m2_params['high_ratio']}, low_ratio={m2_params['low_ratio']}")
        print(f"      obs_high={m2_params['obs_high_mean']}cm, obs_low={m2_params['obs_low_mean']}cm")
        print(f"      tide_high={m2_params['tide_high_mean']}cm, tide_low={m2_params['tide_low_mean']}cm")
    else:
        print("  M2: [!] failed to extract high/low tides")

    # 2. 타겟 실측 + KHOA
    print("[2] target data...")
    target_actual, target_khoa = {}, {}
    for ds in dates:
        target_actual.update(fetch_khoa_obs_hourly(target_code, ds))
        target_khoa.update(fetch_khoa_pred_hourly(target_code, ds))
        time.sleep(0.1)

    # 3. ref 데이터
    ref_info = TIDE_STATION_INFO[ref_code]
    dist = haversine_km(target_info["lat"], target_info["lon"], ref_info["lat"], ref_info["lon"])
    print(f"[3] ref={ref_code}({ref_info['name_kr']}), dist={dist:.1f}km")

    ref_actual, ref_khoa = {}, {}
    for ds in dates:
        ref_actual.update(fetch_khoa_obs_hourly(ref_code, ds))
        ref_khoa.update(fetch_khoa_pred_hourly(ref_code, ds))
        time.sleep(0.1)

    # 4. 변환
    print("[4] transform...")

    # M1: 단일 ratio (ref 실측)
    grid_m1 = apply_method1(ref_actual, m1_params)

    # M2: KHOA 공식 (ref 실측)
    grid_m2 = {}
    if m2_params:
        grid_m2 = apply_method2(ref_actual, m2_params, ref_khoa)

    # M1-pred: 단일 ratio (ref 천문조)
    grid_m1_pred = apply_method1(ref_khoa, m1_params)

    # M2-pred: KHOA 공식 (ref 천문조)
    grid_m2_pred = {}
    if m2_params:
        grid_m2_pred = apply_method2(ref_khoa, m2_params, ref_khoa)

    print(f"  M1: {len(grid_m1)}h, M2: {len(grid_m2)}h")

    # 5. 비교
    print("[5] comparison...")

    sets = [set(all_tide_hourly.keys()), set(target_actual.keys()), set(target_khoa.keys()),
            set(grid_m1.keys())]
    if grid_m2: sets.append(set(grid_m2.keys()))

    common = sorted(set.intersection(*sets))

    if len(common) < 10:
        print(f"  [!] insufficient: {len(common)}"); return None

    print(f"  common: {len(common)}h")

    actuals = np.array([target_actual[t] for t in common])
    actual_range = float(actuals.max() - actuals.min())

    def calc_m(pred_dict, times=common):
        p = np.array([pred_dict[t] for t in times])
        a = np.array([target_actual[t] for t in times])
        e = np.abs(p-a)
        ar = float(a.max()-a.min())
        return {"mae": round(float(e.mean()),2), "rmse": round(float(np.sqrt((e**2).mean())),2),
                "bias": round(float((p-a).mean()),2), "nmae": round(float(e.mean()/ar*100),2) if ar>0 else 0}

    m_A = calc_m(all_tide_hourly)
    m_B = calc_m(target_khoa)
    m_M1 = calc_m(grid_m1)
    m_M2 = calc_m(grid_m2) if grid_m2 else None
    m_M1p = calc_m(grid_m1_pred) if set(grid_m1_pred.keys()) & set(common) == set(common) else None
    m_M2p = calc_m(grid_m2_pred) if grid_m2_pred and set(grid_m2_pred.keys()) & set(common) == set(common) else None

    print(f"\n  {'Method':<55s} {'MAE':>7s} {'RMSE':>7s} {'Bias':>7s} {'nMAE%':>7s}")
    print(f"  {'-'*83}")
    print(f"  {'A. TideBED 천문조 (baseline)':<55s} {m_A['mae']:>7.2f} {m_A['rmse']:>7.2f} {m_A['bias']:>7.2f} {m_A['nmae']:>7.2f}")
    print(f"  {'B. KHOA tideObsPre (관측소 전용)':<55s} {m_B['mae']:>7.2f} {m_B['rmse']:>7.2f} {m_B['bias']:>7.2f} {m_B['nmae']:>7.2f}")
    print(f"  {'M1. 내방식: ref실측 → 단일ratio변환':<55s} {m_M1['mae']:>7.2f} {m_M1['rmse']:>7.2f} {m_M1['bias']:>7.2f} {m_M1['nmae']:>7.2f}")
    if m_M2:
        print(f"  {'M2. KHOA방식: ref실측 → 고저조별변환':<55s} {m_M2['mae']:>7.2f} {m_M2['rmse']:>7.2f} {m_M2['bias']:>7.2f} {m_M2['nmae']:>7.2f}")
    if m_M1p:
        print(f"  {'M1p. 내방식: ref천문조 → 단일ratio변환':<55s} {m_M1p['mae']:>7.2f} {m_M1p['rmse']:>7.2f} {m_M1p['bias']:>7.2f} {m_M1p['nmae']:>7.2f}")
    if m_M2p:
        print(f"  {'M2p. KHOA방식: ref천문조 → 고저조별변환':<55s} {m_M2p['mae']:>7.2f} {m_M2p['rmse']:>7.2f} {m_M2p['bias']:>7.2f} {m_M2p['nmae']:>7.2f}")

    print(f"\n  actual_range={actual_range:.1f}cm, dist_to_ref={dist:.1f}km")
    if m_M2:
        diff = m_M1["mae"] - m_M2["mae"]
        print(f"  M1 vs M2: {diff:+.2f}cm ({'KHOA방식 승' if diff > 0 else '내방식 승' if diff < 0 else '동일'})")

    return {
        "target": target_code,
        "target_name": target_info["name_kr"],
        "ref_code": ref_code,
        "ref_name": ref_info["name_kr"],
        "dist_km": round(dist, 1),
        "actual_range": actual_range,
        "common_hours": len(common),
        "m1_params": m1_params,
        "m2_params": m2_params,
        "A": m_A, "B": m_B,
        "M1": m_M1, "M2": m_M2,
        "M1p": m_M1p, "M2p": m_M2p,
    }


# ========================================================================
# 메인
# ========================================================================
def main():
    print("TideBED v7: KHOA 공식 방식 vs 내 구현 방식 비교")
    print(f"time: {datetime.now()}\n")

    # Self-ref 관측소 (v3b에서 확인된 것)
    test_stations = [
        "DT_0007",  # 목포
        "DT_0017",  # 대산
        "DT_0020",  # 울산
        "DT_0021",  # 추자도
        "DT_0024",  # 장항
        "DT_0031",  # 거문도
        "DT_0037",  # 어청도
        "DT_0043",  # 영흥도
        "DT_0044",  # 영종대교
        "DT_0049",  # 광양
        "DT_0050",  # 태안
        "DT_0051",  # 서천마량
        "DT_0056",  # 부산항신항
        "DT_0061",  # 삼천포
        "DT_0065",  # 덕적도
    ]

    results = []
    for code in test_stations:
        try:
            res = validate_station(code, days=3)
            if res: results.append(res)
        except Exception as e:
            print(f"  [FAIL] {code}: {e}")
            import traceback; traceback.print_exc()
        time.sleep(0.5)

    # 종합
    print("\n" + "=" * 70)
    print("SUMMARY: 방식 비교")
    print("=" * 70)

    if not results:
        print("No results"); return

    print(f"\n{'target':>8s} {'range':>6s} {'A.TBed':>8s} {'B.KHOA':>8s} "
          f"{'M1.내방식':>8s} {'M2.KHOA':>8s} {'M1-M2':>7s} {'승자':>6s}")
    print("-" * 75)

    m1_wins, m2_wins, ties = 0, 0, 0
    for r in results:
        m2_str = f"{r['M2']['mae']:.1f}cm" if r['M2'] else "N/A"
        if r['M2']:
            diff = r['M1']['mae'] - r['M2']['mae']
            if abs(diff) < 0.1: winner = "동일"; ties += 1
            elif diff > 0: winner = "KHOA"; m2_wins += 1
            else: winner = "내방식"; m1_wins += 1
            diff_str = f"{diff:+.1f}cm"
        else:
            diff_str = "N/A"; winner = "?"

        print(f"{r['target_name']:>8s} {r['actual_range']:>5.0f}cm "
              f"{r['A']['mae']:>6.1f}cm {r['B']['mae']:>6.1f}cm "
              f"{r['M1']['mae']:>6.1f}cm {m2_str:>8s} "
              f"{diff_str:>7s} {winner:>6s}")

    print("-" * 75)
    avg_A = np.mean([r["A"]["mae"] for r in results])
    avg_B = np.mean([r["B"]["mae"] for r in results])
    avg_M1 = np.mean([r["M1"]["mae"] for r in results])
    m2_results = [r for r in results if r["M2"]]
    avg_M2 = np.mean([r["M2"]["mae"] for r in m2_results]) if m2_results else 0

    print(f"{'AVG':>8s} {'':>6s} {avg_A:>6.1f}cm {avg_B:>6.1f}cm "
          f"{avg_M1:>6.1f}cm {avg_M2:>6.1f}cm {avg_M1-avg_M2:>+6.1f}cm")

    print(f"\n내방식 승: {m1_wins}, KHOA방식 승: {m2_wins}, 동일: {ties}")

    # 천문조 전달 비교 (M1p vs M2p)
    print(f"\n--- 천문조 전달 비교 (ref tideObsPre → 변환) ---")
    for r in results:
        if r["M1p"] and r["M2p"]:
            diff = r["M1p"]["mae"] - r["M2p"]["mae"]
            print(f"  {r['target_name']:>8s}: M1p={r['M1p']['mae']:.1f}cm, M2p={r['M2p']['mae']:.1f}cm ({diff:+.1f}cm)")

    # JSON
    out = os.path.join(os.path.dirname(__file__), "tidebed_validation_v7_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()
