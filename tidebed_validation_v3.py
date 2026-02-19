"""
TideBED 격자 예측 검증 스크립트 v3
====================================
KHOA의 실제 TideBED 방식을 정확히 구현:

KHOA 공식 방법:
  1. 기준 관측소의 4개 조화상수(M2,S2,K1,O1)로 천문조 예측
  2. 격자점의 4개 조화상수로 천문조 예측
  3. 두 천문조를 비교 → 조시차(시간차), 조고비(진폭비) 산출
  4. 기준 관측소의 tideObsPre 예보에 조시차/조고비 적용 → 격자점 예보

핵심 인사이트:
  - TideBED의 obs_level == KHOA tideObsPre (동일 기준면, 0.02cm 차이)
  - 조시차/조고비는 상대적 차이 → 기준면 문제 없음
  - AI 보정은 기준항 예보를 개선하는 데 사용
    → 개선된 예보에 조시차/조고비 적용 = 올바른 순서

검증 방법:
  [A] TideBED 천문조만 (baseline)
  [B] KHOA station tideObsPre (baseline2 - 관측소가 있는 경우)
  [C] KHOA 방식 재현: 기준항 tideObsPre → 조시차/조고비 → 격자점 예측
  [D] 기준항 실측 → 조시차/조고비 → 격자점 예측 (실측 기반 best-case)
  [E] 기준항 (tideObsPre + 잔차보정) → 조시차/조고비 → 격자점 예측 (AI 시뮬)
"""

import os, sys, time, math, json, io
from datetime import datetime, timedelta
from typing import Optional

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
# API 호출 함수들
# ========================================================================

def fetch_tidebed(lat: float, lon: float, date_str: str) -> Optional[dict]:
    """TideBED API 호출."""
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideBedPre/search.do",
            params={
                "ServiceKey": KHOA_KEY, "Date": date_str,
                "ObsLon": str(lon), "ObsLat": str(lat), "ResultType": "json",
            },
            timeout=15,
        )
        if not resp.ok:
            return None
        result = resp.json().get("result", {})
        if "error" in result:
            return None
        return result
    except Exception as e:
        print(f"  TideBED error: {e}")
        return None


def fetch_khoa_obs_hourly(obs_code: str, date_str: str) -> dict[str, float]:
    """KHOA 실측 (1분) -> 정시 평균. {datetime_str: level_cm}"""
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideObs/search.do",
            params={"ServiceKey": KHOA_KEY, "ObsCode": obs_code, "Date": date_str, "ResultType": "json"},
            timeout=15,
        )
        if not resp.ok:
            return {}
        items = resp.json().get("result", {}).get("data", [])
        hourly: dict[str, list[float]] = {}
        for item in items:
            rt, tl = item.get("record_time", ""), item.get("tide_level", "")
            if not rt or not tl:
                continue
            try:
                ts = pd.Timestamp(rt)
                val = float(tl)
                # 정시 +/- 2분 이내만
                nearest = ts.round("h")
                if abs((ts - nearest).total_seconds()) <= 120:
                    hourly.setdefault(str(nearest), []).append(val)
            except:
                pass
        return {k: np.mean(v) for k, v in hourly.items()}
    except:
        return {}


def fetch_khoa_pred_hourly(obs_code: str, date_str: str) -> dict[str, float]:
    """KHOA tideObsPre 천문조 예측 (정시). {datetime_str: level_cm}"""
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideObsPre/search.do",
            params={"ServiceKey": KHOA_KEY, "ObsCode": obs_code, "Date": date_str, "ResultType": "json"},
            timeout=15,
        )
        if not resp.ok:
            return {}
        items = resp.json().get("result", {}).get("data", [])
        result = {}
        for item in items:
            rt, tl = item.get("record_time", ""), item.get("tide_level", "")
            if not rt or not tl:
                continue
            try:
                ts = pd.Timestamp(rt)
                if ts.minute == 0:
                    result[str(ts)] = float(tl)
            except:
                pass
        return result
    except:
        return {}


def haversine_km(lat1, lon1, lat2, lon2):
    R = 6371
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
    return R * 2 * math.asin(math.sqrt(a))


# ========================================================================
# TideBED 변환 관계 추출 (조시차, 조고비)
# ========================================================================

def extract_tidebed_transform(tidebed_result: dict) -> dict:
    """
    TideBED 응답에서 기준항→격자점 변환 관계를 추출.

    TideBED 응답 구조:
    - obs_time/obs_level: 기준 관측소의 천문조 (= tideObsPre와 동일 기준면)
    - tide_time/tide_level: 격자점의 천문조

    조시차 = tide_time - obs_time (동일 row에서)
    조고비 = 격자점 조차 / 기준항 조차
    """
    meta = tidebed_result.get("meta", {})
    data = tidebed_result.get("data", [])

    ref_station = meta.get("reference_station", "?")

    # 1분 단위 데이터 파싱
    obs_times, tide_times = [], []
    obs_levels, tide_levels = [], []
    for item in data:
        ot, tt = item.get("obs_time", ""), item.get("tide_time", "")
        ol, tl = item.get("obs_level", ""), item.get("tide_level", "")
        if ot and tt and ol and tl:
            try:
                obs_times.append(pd.Timestamp(ot))
                tide_times.append(pd.Timestamp(tt))
                obs_levels.append(float(ol))
                tide_levels.append(float(tl))
            except:
                pass

    if not obs_times:
        return {}

    # 조시차 (일정한 값, 분)
    time_shifts = [(tt - ot).total_seconds() / 60 for ot, tt in zip(obs_times, tide_times)]
    time_shift = np.median(time_shifts)

    # 조고비 (조차 비율)
    obs_range = max(obs_levels) - min(obs_levels)
    tide_range = max(tide_levels) - min(tide_levels)
    tide_range_ratio = tide_range / obs_range if obs_range > 0 else 1.0

    # 분 단위 매핑 (보간용)
    # obs_time → obs_level, tide_time → tide_level
    obs_minute_map: dict[str, float] = {}
    tide_minute_map: dict[str, float] = {}
    for i in range(len(obs_times)):
        obs_minute_map[str(obs_times[i])] = obs_levels[i]
        tide_minute_map[str(tide_times[i])] = tide_levels[i]

    # 정시 데이터 추출
    obs_hourly: dict[str, float] = {}
    tide_hourly: dict[str, float] = {}
    for i, ot in enumerate(obs_times):
        if ot.minute == 0 and ot.second == 0:
            obs_hourly[str(ot)] = obs_levels[i]
    for i, tt in enumerate(tide_times):
        if tt.minute == 0 and tt.second == 0:
            tide_hourly[str(tt)] = tide_levels[i]

    return {
        "reference_station": ref_station,
        "time_shift_min": round(time_shift, 1),
        "tide_range_ratio": round(tide_range_ratio, 4),
        "obs_range": round(obs_range, 1),
        "tide_range": round(tide_range, 1),
        "obs_hourly": obs_hourly,
        "tide_hourly": tide_hourly,
        "obs_minute_map": obs_minute_map,
        "tide_minute_map": tide_minute_map,
    }


def apply_transform(ref_values: dict[str, float], time_shift_min: float,
                     tide_range_ratio: float, ref_mean: float) -> dict[str, float]:
    """
    KHOA 방식으로 기준항 값 → 격자점 값 변환.

    KHOA 공식:
        격자점_level = (기준항_level - 기준항_평균) × 조고비 + 격자점_평균

    여기서 격자점 평균은 기준항 평균 × 조고비 + offset인데,
    실제로는 TideBED가 제공하는 tide_level의 평균을 사용.

    단순화:
        격자점 예측 = TideBED_tide_mean + (기준항 - 기준항_mean) × 조고비

    더 정확한 구현:
        1. 기준항 값에서 조시차 적용 (시간 shift)
        2. 기준항 변동에 조고비 적용 (진폭 scaling)
    """
    result: dict[str, float] = {}

    for dt_str, val in ref_values.items():
        try:
            ts = pd.Timestamp(dt_str)
            # 조시차 적용: 기준항 00:00 → 격자점 00:00+shift
            shifted_ts = ts + pd.Timedelta(minutes=time_shift_min)
            # 가장 가까운 정시로 반올림
            shifted_hour = shifted_ts.round("h")

            # 변동분에 조고비 적용
            deviation = val - ref_mean
            grid_val = ref_mean + deviation * tide_range_ratio

            result[str(shifted_hour)] = grid_val
        except:
            pass

    return result


# ========================================================================
# 검증 로직
# ========================================================================

def validate_pair(
    target_code: str,
    ref_code: str,
    days: int = 3,
) -> Optional[dict]:
    """
    타겟 관측소를 격자점으로 취급하여 검증.

    [A] TideBED 천문조만 (baseline)
    [B] KHOA tideObsPre of target station (관측소 있을때만 가능)
    [C] KHOA 방식 재현: ref tideObsPre → 조시차/조고비 → 격자점
    [D] ref 실측 → 조시차/조고비 → 격자점 (best-case)
    [E] ref (tideObsPre + 실측잔차) → 조시차/조고비 → 격자점 (AI 시뮬)
    """
    target_info = TIDE_STATION_INFO[target_code]
    ref_info = TIDE_STATION_INFO[ref_code]
    dist = haversine_km(target_info["lat"], target_info["lon"], ref_info["lat"], ref_info["lon"])

    print(f"\n{'='*70}")
    print(f"target={target_code}({target_info['name_kr']}) <- ref={ref_code}({ref_info['name_kr']}) dist={dist:.1f}km")
    print(f"{'='*70}")

    end_date = datetime.now() - timedelta(days=1)
    start_date = end_date - timedelta(days=days - 1)
    date_strings = [(start_date + timedelta(days=d)).strftime("%Y%m%d") for d in range(days)]
    print(f"period: {date_strings[0]} ~ {date_strings[-1]}")

    # === 1. TideBED (타겟 좌표) ===
    print("\n[1] TideBED fetch (target coords)...")
    all_tidebed_tide: dict[str, float] = {}   # 격자점 천문조 (정시)
    all_tidebed_obs: dict[str, float] = {}    # 기준항 천문조 (정시)
    transform_info = None

    for ds in date_strings:
        result = fetch_tidebed(target_info["lat"], target_info["lon"], ds)
        if result:
            t = extract_tidebed_transform(result)
            if t:
                transform_info = t
                all_tidebed_tide.update(t["tide_hourly"])
                all_tidebed_obs.update(t["obs_hourly"])
        time.sleep(0.1)

    if not transform_info:
        print("  [!] TideBED not available for target")
        return None

    print(f"  ref_station={transform_info['reference_station']}, "
          f"time_shift={transform_info['time_shift_min']}min, "
          f"range_ratio={transform_info['tide_range_ratio']:.4f}")
    print(f"  obs_range={transform_info['obs_range']}cm, tide_range={transform_info['tide_range']}cm")
    print(f"  tidebed_tide: {len(all_tidebed_tide)}h, tidebed_obs: {len(all_tidebed_obs)}h")

    ratio = transform_info["tide_range_ratio"]
    time_shift = transform_info["time_shift_min"]

    # === 2. 타겟 실측 (ground truth) ===
    print("[2] target actual obs...")
    target_actual: dict[str, float] = {}
    for ds in date_strings:
        target_actual.update(fetch_khoa_obs_hourly(target_code, ds))
        time.sleep(0.1)
    print(f"  target actual: {len(target_actual)}h")

    # === 3. KHOA 천문조 (타겟 관측소 전용) - Baseline B ===
    print("[3] KHOA tideObsPre (target station)...")
    target_khoa_pred: dict[str, float] = {}
    for ds in date_strings:
        target_khoa_pred.update(fetch_khoa_pred_hourly(target_code, ds))
        time.sleep(0.1)
    print(f"  KHOA pred (target): {len(target_khoa_pred)}h")

    # === 4. 기준항 데이터 (실측 + KHOA천문조) ===
    print("[4] ref station data...")
    ref_actual: dict[str, float] = {}
    ref_khoa_pred: dict[str, float] = {}
    for ds in date_strings:
        ref_actual.update(fetch_khoa_obs_hourly(ref_code, ds))
        ref_khoa_pred.update(fetch_khoa_pred_hourly(ref_code, ds))
        time.sleep(0.1)
    print(f"  ref actual: {len(ref_actual)}h, ref KHOA pred: {len(ref_khoa_pred)}h")

    # 기준항 잔차 = 실측 - 천문조 (기상조 성분)
    ref_residual: dict[str, float] = {}
    for dt in ref_actual:
        if dt in ref_khoa_pred:
            ref_residual[dt] = ref_actual[dt] - ref_khoa_pred[dt]
    print(f"  ref residual (obs - pred): {len(ref_residual)}h")

    # === 5. 변환 적용 (KHOA 방식 구현) ===
    print("[5] apply KHOA transform...")

    # 기준항 평균: TideBED obs_level의 평균 사용 (기준면에 맞춤)
    tidebed_obs_mean = np.mean(list(all_tidebed_obs.values())) if all_tidebed_obs else 0
    tidebed_tide_mean = np.mean(list(all_tidebed_tide.values())) if all_tidebed_tide else 0

    # Method C: ref KHOA pred → 조시차/조고비 → 격자점
    # 기준항 tideObsPre의 변동에 조고비 적용 + 조시차로 시간 이동
    ref_pred_mean = np.mean(list(ref_khoa_pred.values())) if ref_khoa_pred else 0
    grid_from_pred: dict[str, float] = {}
    for dt_str, pred_val in ref_khoa_pred.items():
        try:
            ts = pd.Timestamp(dt_str)
            shifted_ts = ts + pd.Timedelta(minutes=time_shift)
            shifted_hour = shifted_ts.round("h")
            # 변동분에 조고비 적용, 격자점 평균 기준으로 offset
            deviation = pred_val - ref_pred_mean
            grid_val = tidebed_tide_mean + deviation * ratio
            grid_from_pred[str(shifted_hour)] = grid_val
        except:
            pass

    # Method D: ref 실측 → 조시차/조고비 → 격자점 (best-case)
    ref_actual_mean = np.mean(list(ref_actual.values())) if ref_actual else 0
    grid_from_actual: dict[str, float] = {}
    for dt_str, obs_val in ref_actual.items():
        try:
            ts = pd.Timestamp(dt_str)
            shifted_ts = ts + pd.Timedelta(minutes=time_shift)
            shifted_hour = shifted_ts.round("h")
            deviation = obs_val - ref_actual_mean
            grid_val = tidebed_tide_mean + deviation * ratio
            grid_from_actual[str(shifted_hour)] = grid_val
        except:
            pass

    # Method E: ref (tideObsPre + 잔차) → 조시차/조고비 → 격자점
    # = AI가 기준항의 잔차(기상조)를 완벽히 예측한 경우를 시뮬
    ref_corrected: dict[str, float] = {}
    for dt_str in ref_khoa_pred:
        if dt_str in ref_residual:
            ref_corrected[dt_str] = ref_khoa_pred[dt_str] + ref_residual[dt_str]
    ref_corrected_mean = np.mean(list(ref_corrected.values())) if ref_corrected else 0

    grid_from_corrected: dict[str, float] = {}
    for dt_str, val in ref_corrected.items():
        try:
            ts = pd.Timestamp(dt_str)
            shifted_ts = ts + pd.Timedelta(minutes=time_shift)
            shifted_hour = shifted_ts.round("h")
            deviation = val - ref_corrected_mean
            grid_val = tidebed_tide_mean + deviation * ratio
            grid_from_corrected[str(shifted_hour)] = grid_val
        except:
            pass

    print(f"  grid_from_pred: {len(grid_from_pred)}h")
    print(f"  grid_from_actual: {len(grid_from_actual)}h")
    print(f"  grid_from_corrected: {len(grid_from_corrected)}h")

    # === 6. 비교 ===
    print("\n[6] comparison...")

    # 공통 시간대
    common_times = sorted(
        set(all_tidebed_tide.keys())
        & set(target_actual.keys())
        & set(target_khoa_pred.keys())
        & set(grid_from_pred.keys())
        & set(grid_from_actual.keys())
        & set(grid_from_corrected.keys())
    )

    if len(common_times) < 10:
        print(f"  [!] insufficient common hours: {len(common_times)}")
        # 디버깅
        sets = {
            "tidebed_tide": set(all_tidebed_tide.keys()),
            "target_actual": set(target_actual.keys()),
            "target_khoa": set(target_khoa_pred.keys()),
            "grid_pred": set(grid_from_pred.keys()),
            "grid_actual": set(grid_from_actual.keys()),
            "grid_corrected": set(grid_from_corrected.keys()),
        }
        for name, s in sets.items():
            sample = sorted(list(s))[:3]
            print(f"    {name}: {len(s)}h, sample={sample}")
        return None

    print(f"  common hours: {len(common_times)}")

    actuals = np.array([target_actual[t] for t in common_times])
    actual_range = actuals.max() - actuals.min()

    # Method A: TideBED 천문조만
    tidebed_vals = np.array([all_tidebed_tide[t] for t in common_times])

    # Method B: KHOA station tideObsPre
    khoa_vals = np.array([target_khoa_pred[t] for t in common_times])

    # Method C: ref KHOA pred → transform → 격자점
    pred_grid_vals = np.array([grid_from_pred[t] for t in common_times])

    # Method D: ref 실측 → transform → 격자점 (best-case)
    actual_grid_vals = np.array([grid_from_actual[t] for t in common_times])

    # Method E: ref 보정 → transform → 격자점 (AI 시뮬)
    corrected_grid_vals = np.array([grid_from_corrected[t] for t in common_times])

    # 오차 계산
    def calc_metrics(pred, actual):
        errors = np.abs(pred - actual)
        mae = float(errors.mean())
        rmse = float(np.sqrt((errors**2).mean()))
        ar = float(actual.max() - actual.min())
        nmae = (mae / ar * 100) if ar > 0 else 0
        bias = float((pred - actual).mean())
        return {"mae": round(mae, 2), "rmse": round(rmse, 2), "nmae": round(nmae, 2), "bias": round(bias, 2)}

    m_A = calc_metrics(tidebed_vals, actuals)
    m_B = calc_metrics(khoa_vals, actuals)
    m_C = calc_metrics(pred_grid_vals, actuals)
    m_D = calc_metrics(actual_grid_vals, actuals)
    m_E = calc_metrics(corrected_grid_vals, actuals)

    # 잔차 통계
    res_stats = {}
    if ref_residual:
        res_vals = np.array(list(ref_residual.values()))
        res_stats = {
            "mean": round(float(res_vals.mean()), 2),
            "std": round(float(res_vals.std()), 2),
            "max_abs": round(float(np.abs(res_vals).max()), 2),
        }

    print(f"\n  {'Method':<50s} {'MAE':>7s} {'RMSE':>7s} {'Bias':>7s} {'nMAE%':>7s}")
    print(f"  {'-'*78}")
    print(f"  {'A. TideBED astro only':<50s} {m_A['mae']:>7.2f} {m_A['rmse']:>7.2f} {m_A['bias']:>7.2f} {m_A['nmae']:>7.2f}")
    print(f"  {'B. KHOA station tideObsPre':<50s} {m_B['mae']:>7.2f} {m_B['rmse']:>7.2f} {m_B['bias']:>7.2f} {m_B['nmae']:>7.2f}")
    print(f"  {'C. ref tideObsPre -> transform -> grid':<50s} {m_C['mae']:>7.2f} {m_C['rmse']:>7.2f} {m_C['bias']:>7.2f} {m_C['nmae']:>7.2f}")
    print(f"  {'D. ref actual -> transform -> grid (best)':<50s} {m_D['mae']:>7.2f} {m_D['rmse']:>7.2f} {m_D['bias']:>7.2f} {m_D['nmae']:>7.2f}")
    print(f"  {'E. ref (pred+residual) -> transform -> grid':<50s} {m_E['mae']:>7.2f} {m_E['rmse']:>7.2f} {m_E['bias']:>7.2f} {m_E['nmae']:>7.2f}")

    print(f"\n  ratio={ratio:.4f}, time_shift={time_shift:.1f}min")
    print(f"  ref residual: mean={res_stats.get('mean','?')}cm, std={res_stats.get('std','?')}cm")
    print(f"  actual range: {actual_range:.1f}cm")

    # 핵심 비교: C vs D, D vs A
    improv_D_vs_A = m_A["mae"] - m_D["mae"]
    improv_E_vs_A = m_A["mae"] - m_E["mae"]
    improv_E_vs_C = m_C["mae"] - m_E["mae"]
    print(f"\n  D(실측) vs A(TideBED): {improv_D_vs_A:+.2f}cm")
    print(f"  E(보정) vs A(TideBED): {improv_E_vs_A:+.2f}cm")
    print(f"  E(보정) vs C(천문조transfer): {improv_E_vs_C:+.2f}cm")

    return {
        "target": target_code,
        "target_name": target_info["name_kr"],
        "ref": ref_code,
        "ref_name": ref_info["name_kr"],
        "distance_km": round(dist, 1),
        "tidebed_ref": transform_info["reference_station"],
        "time_shift_min": transform_info["time_shift_min"],
        "range_ratio": ratio,
        "common_hours": len(common_times),
        "actual_range": round(float(actual_range), 1),
        "A_tidebed_only": m_A,
        "B_khoa_station": m_B,
        "C_pred_transfer": m_C,
        "D_actual_transfer": m_D,
        "E_corrected_transfer": m_E,
        "residual_stats": res_stats,
        "improv_D_vs_A": round(improv_D_vs_A, 2),
        "improv_E_vs_A": round(improv_E_vs_A, 2),
        "improv_E_vs_C": round(improv_E_vs_C, 2),
    }


# ========================================================================
# 메인
# ========================================================================

def main():
    print("TideBED v3: KHOA official method validation")
    print(f"time: {datetime.now()}\n")

    # 1. TideBED 커버리지
    print("=" * 70)
    print("Step 1: TideBED coverage check")
    print("=" * 70)

    date_str = datetime.now().strftime("%Y%m%d")
    tidebed_ok = {}
    for code, info in sorted(TIDE_STATION_INFO.items()):
        result = fetch_tidebed(info["lat"], info["lon"], date_str)
        time.sleep(0.1)
        if result:
            meta = result.get("meta", {})
            tidebed_ok[code] = {
                "name": info["name_kr"],
                "lat": info["lat"], "lon": info["lon"],
                "ref": meta.get("reference_station", "?"),
            }
            print(f"  [O] {code} {info['name_kr']:6s} ref={meta.get('reference_station','?')}")
        else:
            print(f"  [X] {code} {info['name_kr']:6s}")

    print(f"\nTideBED OK: {len(tidebed_ok)}/{len(TIDE_STATION_INFO)}")

    # 2. 검증 쌍
    print("\n" + "=" * 70)
    print("Step 2: build test pairs")
    print("=" * 70)

    codes = list(tidebed_ok.keys())
    pairs = []
    for t in codes:
        for r in codes:
            if t == r:
                continue
            d = haversine_km(
                TIDE_STATION_INFO[t]["lat"], TIDE_STATION_INFO[t]["lon"],
                TIDE_STATION_INFO[r]["lat"], TIDE_STATION_INFO[r]["lon"],
            )
            if 10 <= d <= 150:
                pairs.append((t, r, d))

    pairs.sort(key=lambda x: x[2])

    # 거리 구간별 대표 (다양한 거리 커버)
    selected = []
    for lo, hi in [(10, 30), (30, 60), (60, 100), (100, 150)]:
        bin_p = [(t, r, d) for t, r, d in pairs if lo <= d < hi]
        selected.extend(bin_p[:3])

    if not selected:
        selected = pairs[:8]

    print(f"Selected: {len(selected)} pairs")
    for t, r, d in selected:
        print(f"  {t}({tidebed_ok[t]['name']}) <- {r}({tidebed_ok[r]['name']}) {d:.1f}km")

    # 3. 검증 실행
    print("\n" + "=" * 70)
    print("Step 3: validation")
    print("=" * 70)

    results = []
    for t, r, d in selected:
        try:
            res = validate_pair(t, r, days=3)
            if res:
                results.append(res)
        except Exception as e:
            print(f"  [FAIL] {e}")
            import traceback
            traceback.print_exc()
        time.sleep(0.5)

    # 4. 종합
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)

    if not results:
        print("No results")
        return

    print(f"\n{'target':>8s} {'<-ref':>8s} {'dist':>6s} "
          f"{'A.TBed':>8s} {'B.KHOA':>8s} {'C.PrTf':>8s} {'D.ObTf':>8s} {'E.CrTf':>8s} {'E-A':>7s}")
    print("-" * 85)

    for r in sorted(results, key=lambda x: x["distance_km"]):
        print(f"{r['target_name']:>8s} {r['ref_name']:>8s} {r['distance_km']:>5.1f}km "
              f"{r['A_tidebed_only']['mae']:>6.1f}cm "
              f"{r['B_khoa_station']['mae']:>6.1f}cm "
              f"{r['C_pred_transfer']['mae']:>6.1f}cm "
              f"{r['D_actual_transfer']['mae']:>6.1f}cm "
              f"{r['E_corrected_transfer']['mae']:>6.1f}cm "
              f"{r['improv_E_vs_A']:>+6.1f}cm")

    print("-" * 85)
    for key, label in [("A_tidebed_only","A.TBed"), ("B_khoa_station","B.KHOA"),
                       ("C_pred_transfer","C.PrTf"), ("D_actual_transfer","D.ObTf"),
                       ("E_corrected_transfer","E.CrTf")]:
        avg = np.mean([r[key]["mae"] for r in results])
        print(f"  AVG {label}: {avg:.2f}cm", end="")
    print()

    # 거리별 분석
    print(f"\n--- Distance-based analysis ---")
    for lo, hi in [(10, 30), (30, 60), (60, 100), (100, 150)]:
        bin_r = [r for r in results if lo <= r["distance_km"] < hi]
        if bin_r:
            b_A = np.mean([r["A_tidebed_only"]["mae"] for r in bin_r])
            b_D = np.mean([r["D_actual_transfer"]["mae"] for r in bin_r])
            b_E = np.mean([r["E_corrected_transfer"]["mae"] for r in bin_r])
            print(f"  {lo:>3d}~{hi:>3d}km (n={len(bin_r):>2d}): "
                  f"A.TideBED={b_A:.1f}cm, D.actual_tf={b_D:.1f}cm, E.corrected_tf={b_E:.1f}cm")

    # 핵심 질문 답변
    print(f"\n--- Key questions ---")
    avg_A = np.mean([r["A_tidebed_only"]["mae"] for r in results])
    avg_B = np.mean([r["B_khoa_station"]["mae"] for r in results])
    avg_C = np.mean([r["C_pred_transfer"]["mae"] for r in results])
    avg_D = np.mean([r["D_actual_transfer"]["mae"] for r in results])
    avg_E = np.mean([r["E_corrected_transfer"]["mae"] for r in results])

    print(f"  Q1: TideBED만으로 충분한가?")
    print(f"      A.TideBED={avg_A:.2f}cm vs B.KHOA(관측소전용)={avg_B:.2f}cm")
    print(f"  Q2: 조시차/조고비 변환이 유효한가?")
    print(f"      C.천문조transfer={avg_C:.2f}cm (TideBED {avg_A:.2f}cm과 비교)")
    print(f"  Q3: 기준항 실측 전달이 개선을 만드는가?")
    print(f"      D.실측transfer={avg_D:.2f}cm (TideBED보다 {avg_A-avg_D:+.2f}cm)")
    print(f"  Q4: AI보정이 의미있는 개선을 만드는가?")
    print(f"      E.보정transfer={avg_E:.2f}cm (TideBED보다 {avg_A-avg_E:+.2f}cm)")
    print(f"      (E는 AI가 잔차를 완벽히 예측한 경우의 상한)")

    # JSON 저장
    out = os.path.join(os.path.dirname(__file__), "tidebed_validation_v3_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()
