"""
TideBED 격자 예측 검증 스크립트 v3b
====================================
v3의 문제점 수정: TideBED의 reference_station에 해당하는 실제 관측소를 사용

v3에서 발견된 문제:
  - TideBED가 격자점에 할당하는 기준항(reference_station)이 있는데,
    우리가 임의의 ref 관측소 데이터를 넣으면 조시차/조고비가 맞지 않음
  - 예: 영종대교의 TideBED ref="경인항"인데, 덕적도 데이터를 넣으면 안됨

v3b 해결:
  1. TideBED reference_station 이름 → KHOA obs_code 자동 매핑
  2. TideBED가 지정한 기준항의 실제 데이터(실측 + tideObsPre)를 사용
  3. 기준항 예보 개선 → 조시차/조고비 적용 = KHOA 공식 방식 정확 재현

검증:
  [A] TideBED 천문조만 (baseline)
  [B] KHOA tideObsPre of target (관측소 전용 천문조, upper bound)
  [C] TideBED ref의 tideObsPre → 조시차/조고비 → 격자점 (KHOA 방식 재현)
  [D] TideBED ref의 실측 → 조시차/조고비 → 격자점 (실측 기반 best-case)
  [E] TideBED ref의 (tideObsPre + 잔차) → 조시차/조고비 → 격자점 (=D와 동일, AI upper bound)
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
# TideBED reference_station 이름 → KHOA obs_code 매핑
# ========================================================================

# TideBED API가 반환하는 reference_station 이름은 KHOA 관측소 이름과 동일하지 않을 수 있음
# name_kr 기반 매핑 + 수동 보정
def build_name_to_code_map() -> dict[str, str]:
    """name_kr → obs_code 매핑 + TideBED 전용 이름 추가"""
    m: dict[str, str] = {}
    for code, info in TIDE_STATION_INFO.items():
        m[info["name_kr"]] = code
    # TideBED가 사용하는 이름이 KHOA와 다른 경우 수동 추가
    m["인천송도"] = "DT_0052"
    m["경인항"] = "DT_0044"  # 영종대교 ≈ 경인항 (같은 위치)
    m["잠진도"] = "DT_0093"  # 소무의도 ≈ 잠진도
    m["굴업도"] = "DT_0065"  # 덕적도 ≈ 굴업도
    m["복사초"] = "DT_0094"  # 서거차도 ≈ 복사초
    m["안흥"] = "DT_0067"
    return m

NAME_TO_CODE = build_name_to_code_map()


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
    """KHOA 실측 (1분) -> 정시 평균."""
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
                nearest = ts.round("h")
                if abs((ts - nearest).total_seconds()) <= 120:
                    hourly.setdefault(str(nearest), []).append(val)
            except:
                pass
        return {k: np.mean(v) for k, v in hourly.items()}
    except:
        return {}


def fetch_khoa_pred_hourly(obs_code: str, date_str: str) -> dict[str, float]:
    """KHOA tideObsPre 정시."""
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
# TideBED 변환 관계 추출
# ========================================================================

def extract_tidebed_transform(tidebed_result: dict) -> dict:
    """TideBED 응답에서 조시차, 조고비, 1분/정시 데이터를 추출."""
    meta = tidebed_result.get("meta", {})
    data = tidebed_result.get("data", [])

    ref_station = meta.get("reference_station", "?")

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

    # 조시차
    time_shifts = [(tt - ot).total_seconds() / 60 for ot, tt in zip(obs_times, tide_times)]
    time_shift = np.median(time_shifts)

    # 조고비
    obs_range = max(obs_levels) - min(obs_levels)
    tide_range = max(tide_levels) - min(tide_levels)
    tide_range_ratio = tide_range / obs_range if obs_range > 0 else 1.0

    # 기준항 평균 / 격자점 평균 (기준면 보정용)
    obs_mean = np.mean(obs_levels)
    tide_mean = np.mean(tide_levels)

    # 정시 데이터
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
        "obs_mean": round(obs_mean, 2),
        "tide_mean": round(tide_mean, 2),
        "obs_hourly": obs_hourly,
        "tide_hourly": tide_hourly,
    }


def transform_ref_to_grid(
    ref_values: dict[str, float],
    time_shift_min: float,
    tide_range_ratio: float,
    tidebed_obs_mean: float,
    tidebed_tide_mean: float,
) -> dict[str, float]:
    """
    KHOA TideBED 공식 방식으로 기준항 값 → 격자점 값 변환.

    공식:
        격자점 = tidebed_tide_mean + (기준항값 - tidebed_obs_mean) × 조고비

    tidebed_obs_mean: TideBED가 계산한 기준항 천문조 평균 (= tideObsPre 평균과 동일)
    tidebed_tide_mean: TideBED가 계산한 격자점 천문조 평균

    이렇게 하면:
    1. 기준항 값에서 기준항 천문조 평균을 빼서 "변동 성분" 추출
    2. 변동 성분에 조고비를 곱해서 격자점 스케일로 조정
    3. 격자점 천문조 평균을 더해서 격자점 기준면으로 복원
    → 기준면이 자연스럽게 처리됨 (기준항 기준면 → 격자점 기준면)
    """
    result: dict[str, float] = {}

    for dt_str, val in ref_values.items():
        try:
            ts = pd.Timestamp(dt_str)
            # 조시차 적용
            shifted_ts = ts + pd.Timedelta(minutes=time_shift_min)
            shifted_hour = shifted_ts.round("h")

            # 변동분에 조고비 적용 + 격자점 기준면으로 offset
            deviation = val - tidebed_obs_mean
            grid_val = tidebed_tide_mean + deviation * tide_range_ratio

            result[str(shifted_hour)] = grid_val
        except:
            pass

    return result


# ========================================================================
# 검증 로직
# ========================================================================

def validate_station(
    target_code: str,
    days: int = 3,
) -> Optional[dict]:
    """
    타겟 관측소 좌표를 격자점으로 취급하여 검증.

    TideBED가 지정하는 reference_station의 실제 관측소 데이터를 사용.
    (외부에서 임의의 ref를 넣지 않음)
    """
    target_info = TIDE_STATION_INFO[target_code]

    print(f"\n{'='*70}")
    print(f"target={target_code}({target_info['name_kr']})")
    print(f"{'='*70}")

    end_date = datetime.now() - timedelta(days=1)
    start_date = end_date - timedelta(days=days - 1)
    date_strings = [(start_date + timedelta(days=d)).strftime("%Y%m%d") for d in range(days)]
    print(f"period: {date_strings[0]} ~ {date_strings[-1]}")

    # === 1. TideBED (타겟 좌표) ===
    print("\n[1] TideBED fetch (target coords)...")
    all_tidebed_tide: dict[str, float] = {}
    all_tidebed_obs: dict[str, float] = {}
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
        print("  [!] TideBED not available")
        return None

    ref_name = transform_info["reference_station"]
    ratio = transform_info["tide_range_ratio"]
    time_shift = transform_info["time_shift_min"]
    tidebed_obs_mean = transform_info["obs_mean"]
    tidebed_tide_mean = transform_info["tide_mean"]

    print(f"  ref_station='{ref_name}', shift={time_shift}min, ratio={ratio:.4f}")
    print(f"  tidebed_obs_mean={tidebed_obs_mean}cm, tidebed_tide_mean={tidebed_tide_mean}cm")
    print(f"  tidebed_tide: {len(all_tidebed_tide)}h, tidebed_obs: {len(all_tidebed_obs)}h")

    # === 2. TideBED ref_station → KHOA obs_code ===
    ref_code = NAME_TO_CODE.get(ref_name)
    if not ref_code:
        print(f"  [!] Cannot map ref_station '{ref_name}' to KHOA code")
        # name_kr로 한번 더 시도
        for code, info in TIDE_STATION_INFO.items():
            if ref_name in info["name_kr"] or info["name_kr"] in ref_name:
                ref_code = code
                print(f"  [!] Fuzzy match: '{ref_name}' -> {code}({info['name_kr']})")
                break
    if not ref_code:
        print(f"  [!] Skipping: no code for '{ref_name}'")
        return None

    ref_info = TIDE_STATION_INFO.get(ref_code)
    if not ref_info:
        print(f"  [!] Code {ref_code} not in TIDE_STATION_INFO")
        return None

    dist = haversine_km(target_info["lat"], target_info["lon"], ref_info["lat"], ref_info["lon"])
    print(f"  ref_code={ref_code}({ref_info['name_kr']}), dist_to_target={dist:.1f}km")

    # === 3. 타겟 실측 (ground truth) ===
    print("[3] target actual obs...")
    target_actual: dict[str, float] = {}
    for ds in date_strings:
        target_actual.update(fetch_khoa_obs_hourly(target_code, ds))
        time.sleep(0.1)
    print(f"  target actual: {len(target_actual)}h")

    # === 4. KHOA tideObsPre (타겟 관측소 전용) ===
    print("[4] KHOA tideObsPre (target station)...")
    target_khoa_pred: dict[str, float] = {}
    for ds in date_strings:
        target_khoa_pred.update(fetch_khoa_pred_hourly(target_code, ds))
        time.sleep(0.1)
    print(f"  KHOA pred (target): {len(target_khoa_pred)}h")

    # === 5. TideBED 기준항 데이터 ===
    print(f"[5] TideBED ref station ({ref_code}) data...")
    ref_actual: dict[str, float] = {}
    ref_khoa_pred: dict[str, float] = {}
    for ds in date_strings:
        ref_actual.update(fetch_khoa_obs_hourly(ref_code, ds))
        ref_khoa_pred.update(fetch_khoa_pred_hourly(ref_code, ds))
        time.sleep(0.1)
    print(f"  ref actual: {len(ref_actual)}h, ref KHOA pred: {len(ref_khoa_pred)}h")

    # 기준항 잔차 = 실측 - 천문조
    ref_residual: dict[str, float] = {}
    for dt in ref_actual:
        if dt in ref_khoa_pred:
            ref_residual[dt] = ref_actual[dt] - ref_khoa_pred[dt]
    print(f"  ref residual: {len(ref_residual)}h")

    # === 6. 격자점 변환 ===
    print("[6] grid transform...")

    # C: ref tideObsPre → transform → grid
    grid_from_pred = transform_ref_to_grid(
        ref_khoa_pred, time_shift, ratio, tidebed_obs_mean, tidebed_tide_mean
    )

    # D: ref 실측 → transform → grid (best-case)
    grid_from_actual = transform_ref_to_grid(
        ref_actual, time_shift, ratio, tidebed_obs_mean, tidebed_tide_mean
    )

    # E: ref (tideObsPre + 잔차) → transform → grid
    # 이것은 AI가 기상조 잔차를 완벽하게 예측한 경우 = ref 실측과 동일
    ref_corrected: dict[str, float] = {}
    for dt_str in ref_khoa_pred:
        if dt_str in ref_residual:
            ref_corrected[dt_str] = ref_khoa_pred[dt_str] + ref_residual[dt_str]
        else:
            ref_corrected[dt_str] = ref_khoa_pred[dt_str]
    grid_from_corrected = transform_ref_to_grid(
        ref_corrected, time_shift, ratio, tidebed_obs_mean, tidebed_tide_mean
    )

    print(f"  grid_from_pred: {len(grid_from_pred)}h, grid_from_actual: {len(grid_from_actual)}h, grid_from_corrected: {len(grid_from_corrected)}h")

    # === 7. 비교 ===
    print("\n[7] comparison...")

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
        sets_info = {
            "tidebed_tide": set(all_tidebed_tide.keys()),
            "target_actual": set(target_actual.keys()),
            "target_khoa": set(target_khoa_pred.keys()),
            "grid_pred": set(grid_from_pred.keys()),
            "grid_actual": set(grid_from_actual.keys()),
            "grid_corrected": set(grid_from_corrected.keys()),
        }
        for name, s in sets_info.items():
            sample = sorted(list(s))[:3]
            print(f"    {name}: {len(s)}h, sample={sample}")
        return None

    print(f"  common hours: {len(common_times)}")

    actuals = np.array([target_actual[t] for t in common_times])
    actual_range = actuals.max() - actuals.min()

    tidebed_vals = np.array([all_tidebed_tide[t] for t in common_times])
    khoa_vals = np.array([target_khoa_pred[t] for t in common_times])
    pred_grid_vals = np.array([grid_from_pred[t] for t in common_times])
    actual_grid_vals = np.array([grid_from_actual[t] for t in common_times])
    corrected_grid_vals = np.array([grid_from_corrected[t] for t in common_times])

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

    # 디버깅: 샘플 값 출력
    print(f"\n  Sample (first 3 common hours):")
    for t in common_times[:3]:
        print(f"    {t}: actual={target_actual[t]:.1f}, TideBED={all_tidebed_tide[t]:.1f}, "
              f"KHOA_pred={target_khoa_pred[t]:.1f}, C.grid={grid_from_pred[t]:.1f}, D.grid={grid_from_actual[t]:.1f}")

    print(f"\n  {'Method':<52s} {'MAE':>7s} {'RMSE':>7s} {'Bias':>7s} {'nMAE%':>7s}")
    print(f"  {'-'*80}")
    print(f"  {'A. TideBED astro only':<52s} {m_A['mae']:>7.2f} {m_A['rmse']:>7.2f} {m_A['bias']:>7.2f} {m_A['nmae']:>7.2f}")
    print(f"  {'B. KHOA station tideObsPre (upper bound)':<52s} {m_B['mae']:>7.2f} {m_B['rmse']:>7.2f} {m_B['bias']:>7.2f} {m_B['nmae']:>7.2f}")
    print(f"  {'C. ref_tideObsPre -> transform -> grid':<52s} {m_C['mae']:>7.2f} {m_C['rmse']:>7.2f} {m_C['bias']:>7.2f} {m_C['nmae']:>7.2f}")
    print(f"  {'D. ref_actual -> transform -> grid (best)':<52s} {m_D['mae']:>7.2f} {m_D['rmse']:>7.2f} {m_D['bias']:>7.2f} {m_D['nmae']:>7.2f}")
    print(f"  {'E. ref_(pred+residual) -> transform (AI upper)':<52s} {m_E['mae']:>7.2f} {m_E['rmse']:>7.2f} {m_E['bias']:>7.2f} {m_E['nmae']:>7.2f}")

    print(f"\n  ratio={ratio:.4f}, shift={time_shift:.1f}min, dist_target_to_ref={dist:.1f}km")
    print(f"  ref residual: mean={res_stats.get('mean','?')}cm, std={res_stats.get('std','?')}cm")
    print(f"  actual range: {actual_range:.1f}cm")

    improv_D_vs_A = m_A["mae"] - m_D["mae"]
    improv_E_vs_A = m_A["mae"] - m_E["mae"]
    improv_D_vs_B = m_B["mae"] - m_D["mae"]
    print(f"\n  D(ref실측) vs A(TideBED): {improv_D_vs_A:+.2f}cm")
    print(f"  E(AI상한) vs A(TideBED): {improv_E_vs_A:+.2f}cm")
    print(f"  D(ref실측) vs B(KHOA관측소): {improv_D_vs_B:+.2f}cm")

    return {
        "target": target_code,
        "target_name": target_info["name_kr"],
        "tidebed_ref_name": ref_name,
        "ref_code": ref_code,
        "ref_name": ref_info["name_kr"],
        "distance_to_ref_km": round(dist, 1),
        "time_shift_min": time_shift,
        "range_ratio": ratio,
        "tidebed_obs_mean": tidebed_obs_mean,
        "tidebed_tide_mean": tidebed_tide_mean,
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
        "improv_D_vs_B": round(improv_D_vs_B, 2),
    }


# ========================================================================
# 메인
# ========================================================================

def main():
    print("TideBED v3b: KHOA method with correct ref station")
    print(f"time: {datetime.now()}\n")

    # 1. TideBED 커버리지
    print("=" * 70)
    print("Step 1: TideBED coverage + ref station mapping")
    print("=" * 70)

    date_str = datetime.now().strftime("%Y%m%d")
    tidebed_stations: dict[str, dict] = {}

    for code, info in sorted(TIDE_STATION_INFO.items()):
        result = fetch_tidebed(info["lat"], info["lon"], date_str)
        time.sleep(0.1)
        if result:
            meta = result.get("meta", {})
            ref_name = meta.get("reference_station", "?")
            ref_code = NAME_TO_CODE.get(ref_name, "?")
            tidebed_stations[code] = {
                "name": info["name_kr"],
                "ref_name": ref_name,
                "ref_code": ref_code,
            }
            mark = "[O]" if ref_code != "?" else "[?]"
            print(f"  {mark} {code} {info['name_kr']:6s} ref='{ref_name}' -> {ref_code}")
        else:
            print(f"  [X] {code} {info['name_kr']:6s}")

    print(f"\nTideBED OK: {len(tidebed_stations)}/{len(TIDE_STATION_INFO)}")

    # ref_code 매핑 안된 것 필터
    testable = {k: v for k, v in tidebed_stations.items() if v["ref_code"] != "?"}
    print(f"Testable (ref mapped): {len(testable)}/{len(tidebed_stations)}")

    # 2. 검증 대상 선택: 관측소 중 TideBED의 ref와 자기자신이 아닌 것 우선
    # (자기 ref가 자기자신이면 조시차=0, 조고비≈1 → 의미없음)
    print("\n" + "=" * 70)
    print("Step 2: select test stations")
    print("=" * 70)

    all_targets = []
    self_ref_targets = []
    for code, info in testable.items():
        ref_code = info["ref_code"]
        is_self_ref = (ref_code == code)
        if is_self_ref:
            self_ref_targets.append(code)
        all_targets.append((code, ref_code, is_self_ref))

    print(f"\nSelf-ref (조시차≈0, 조고비≈1): {len(self_ref_targets)}")
    for code in self_ref_targets:
        print(f"  {code}({testable[code]['name']}) ref='{testable[code]['ref_name']}'")

    other_targets = [(c, r) for c, r, s in all_targets if not s]
    print(f"\nOther-ref (변환 의미있음): {len(other_targets)}")
    for code, ref in other_targets:
        print(f"  {code}({testable[code]['name']}) ref='{testable[code]['ref_name']}' -> {ref}")

    # 모든 testable 관측소 검증 (self-ref 포함)
    targets = [code for code, _, _ in all_targets]
    print(f"\nTotal test targets: {len(targets)}")

    # 3. 검증 실행
    print("\n" + "=" * 70)
    print("Step 3: validation")
    print("=" * 70)

    results = []
    for code in targets:
        try:
            res = validate_station(code, days=3)
            if res:
                results.append(res)
        except Exception as e:
            print(f"  [FAIL] {code}: {e}")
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

    # self-ref vs other-ref 분리
    self_results = [r for r in results if r["ref_code"] == r["target"]]
    other_results = [r for r in results if r["ref_code"] != r["target"]]

    for label, rlist in [("SELF-REF (ref=자기자신)", self_results), ("OTHER-REF (ref!=target)", other_results)]:
        if not rlist:
            continue
        print(f"\n--- {label} (n={len(rlist)}) ---")
        print(f"{'target':>8s} {'ref':>8s} {'dist':>6s} {'shift':>5s} {'ratio':>6s} "
              f"{'A.TBed':>8s} {'B.KHOA':>8s} {'C.PrTf':>8s} {'D.ObTf':>8s} {'D-A':>7s}")
        print("-" * 90)

        for r in sorted(rlist, key=lambda x: x["distance_to_ref_km"]):
            print(f"{r['target_name']:>8s} {r['ref_name']:>8s} {r['distance_to_ref_km']:>5.1f}km "
                  f"{r['time_shift_min']:>4.0f}m {r['range_ratio']:>6.4f} "
                  f"{r['A_tidebed_only']['mae']:>6.1f}cm "
                  f"{r['B_khoa_station']['mae']:>6.1f}cm "
                  f"{r['C_pred_transfer']['mae']:>6.1f}cm "
                  f"{r['D_actual_transfer']['mae']:>6.1f}cm "
                  f"{r['improv_D_vs_A']:>+6.1f}cm")

        avg_A = np.mean([r["A_tidebed_only"]["mae"] for r in rlist])
        avg_B = np.mean([r["B_khoa_station"]["mae"] for r in rlist])
        avg_C = np.mean([r["C_pred_transfer"]["mae"] for r in rlist])
        avg_D = np.mean([r["D_actual_transfer"]["mae"] for r in rlist])
        print(f"{'AVG':>8s} {'':>8s} {'':>6s} {'':>5s} {'':>6s} "
              f"{avg_A:>6.1f}cm {avg_B:>6.1f}cm {avg_C:>6.1f}cm {avg_D:>6.1f}cm {avg_A-avg_D:>+6.1f}cm")

    # 전체 통계
    print(f"\n--- ALL STATIONS (n={len(results)}) ---")
    for key, label in [("A_tidebed_only", "A.TideBED only"),
                       ("B_khoa_station", "B.KHOA station"),
                       ("C_pred_transfer", "C.pred transfer"),
                       ("D_actual_transfer", "D.actual transfer"),
                       ("E_corrected_transfer", "E.AI upper bound")]:
        avg_mae = np.mean([r[key]["mae"] for r in results])
        avg_rmse = np.mean([r[key]["rmse"] for r in results])
        avg_bias = np.mean([r[key]["bias"] for r in results])
        print(f"  {label:<25s}: MAE={avg_mae:.2f}cm, RMSE={avg_rmse:.2f}cm, Bias={avg_bias:.2f}cm")

    # 핵심 결론
    avg_A = np.mean([r["A_tidebed_only"]["mae"] for r in results])
    avg_B = np.mean([r["B_khoa_station"]["mae"] for r in results])
    avg_D = np.mean([r["D_actual_transfer"]["mae"] for r in results])
    avg_E = np.mean([r["E_corrected_transfer"]["mae"] for r in results])

    print(f"\n--- KEY FINDINGS ---")
    print(f"  1. TideBED 천문조 (A): {avg_A:.2f}cm")
    print(f"  2. KHOA 관측소 전용 (B): {avg_B:.2f}cm (TideBED 대비 {avg_A-avg_B:+.2f}cm)")
    print(f"  3. 기준항 실측 전달 (D): {avg_D:.2f}cm (TideBED 대비 {avg_A-avg_D:+.2f}cm)")
    print(f"  4. AI 보정 상한 (E=D): {avg_E:.2f}cm (TideBED 대비 {avg_A-avg_E:+.2f}cm)")

    if avg_D < avg_A:
        print(f"\n  [O] 기준항 실측 전달이 TideBED보다 {avg_A-avg_D:.2f}cm 개선!")
        print(f"      → AI 기상조 예측을 기준항에 적용하면 격자점 정확도 향상 가능")
    else:
        print(f"\n  [!] 기준항 실측 전달이 TideBED보다 {avg_D-avg_A:.2f}cm 악화")
        print(f"      → 변환 과정에서 추가 오차 발생, 검토 필요")

    # JSON 저장
    out = os.path.join(os.path.dirname(__file__), "tidebed_validation_v3b_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()
