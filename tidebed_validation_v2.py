"""
TideBED 격자 예측 검증 스크립트 v2
====================================
올바른 조시차/조고비 방식 적용:

[방법 A] TideBED 천문조만 (baseline)
  = TideBED API의 tide_level 그대로

[방법 B] KHOA 관측소 천문조 (baseline2)
  = tideObsPre API의 관측소 전용 천문조

[방법 C] TideBED + AI 기상조 보정 (제안 방식)
  1. 기준항: 실측 - KHOA천문조 = 기상조 잔차
  2. 조고비 = 격자점 조차 / 기준항 조차 (TideBED에서 계산)
  3. 격자점 예측 = TideBED천문조 + 잔차 × 조고비 (조시차도 적용)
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
                nearest = ts.round("h")
                if abs((ts - nearest).total_seconds()) <= 120:
                    hourly.setdefault(str(nearest), []).append(val)
            except:
                pass
        return {k: np.mean(v) for k, v in hourly.items()}
    except:
        return {}


def fetch_khoa_pred_hourly(obs_code: str, date_str: str) -> dict[str, float]:
    """KHOA 천문조 예측 (정시). {datetime_str: level_cm}"""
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

    Returns:
        {
            'reference_station': str,
            'time_shift_min': float,  # 조시차 (분)
            'tide_range_ratio': float,  # 조고비 (격자조차/기준조차)
            'obs_hourly': {datetime_str: obs_level},  # 기준항 천문조 (정시)
            'tide_hourly': {datetime_str: tide_level},  # 격자점 천문조 (정시)
            'obs_to_tide_time': {obs_dt: tide_dt},  # 시간 매핑
        }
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

    # 조시차 (일정한 값)
    time_shifts = [(tt - ot).total_seconds() / 60 for ot, tt in zip(obs_times, tide_times)]
    time_shift = np.median(time_shifts)

    # 조고비 (조차 비율)
    obs_range = max(obs_levels) - min(obs_levels)
    tide_range = max(tide_levels) - min(tide_levels)
    tide_range_ratio = tide_range / obs_range if obs_range > 0 else 1.0

    # 정시 데이터 추출 (obs 기준 정시 → 가장 가까운 1분 값)
    obs_hourly: dict[str, float] = {}
    tide_hourly: dict[str, float] = {}
    obs_to_tide_time: dict[str, str] = {}

    for i, ot in enumerate(obs_times):
        if ot.minute == 0 and ot.second == 0:
            obs_key = str(ot)
            tide_key = str(tide_times[i])
            obs_hourly[obs_key] = obs_levels[i]

            # tide_time에서 가장 가까운 정시 찾기
            tt = tide_times[i]
            nearest_hour = tt.round("h")
            tide_hourly[str(nearest_hour)] = tide_levels[i]
            obs_to_tide_time[obs_key] = str(nearest_hour)

    return {
        "reference_station": ref_station,
        "time_shift_min": round(time_shift, 1),
        "tide_range_ratio": round(tide_range_ratio, 4),
        "obs_range": round(obs_range, 1),
        "tide_range": round(tide_range, 1),
        "obs_hourly": obs_hourly,
        "tide_hourly": tide_hourly,
        "obs_to_tide_time": obs_to_tide_time,
    }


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

    방법:
    A) TideBED(타겟 좌표)의 tide_level → 격자 천문조
    B) KHOA tideObsPre(타겟) → 관측소 천문조
    C) TideBED 천문조 + (기준항 실측-천문조) × 조고비 → AI 보정

    ground truth: 타겟 실측 (tideObs)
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

    # --- A. TideBED (타겟 좌표) ---
    print("\n[A] TideBED fetch...")
    all_tidebed_tide: dict[str, float] = {}  # 격자점 천문조 (정시)
    all_tidebed_obs: dict[str, float] = {}   # 기준항 천문조 (정시)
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

    # --- B. 타겟 실측 (ground truth) ---
    print("[B] target actual obs...")
    target_actual: dict[str, float] = {}
    for ds in date_strings:
        target_actual.update(fetch_khoa_obs_hourly(target_code, ds))
        time.sleep(0.1)
    print(f"  target actual: {len(target_actual)}h")

    # --- C. KHOA 천문조 (타겟 관측소 전용) ---
    print("[C] KHOA astro pred (target station)...")
    target_khoa_pred: dict[str, float] = {}
    for ds in date_strings:
        target_khoa_pred.update(fetch_khoa_pred_hourly(target_code, ds))
        time.sleep(0.1)
    print(f"  KHOA pred: {len(target_khoa_pred)}h")

    # --- D. 기준항 잔차 (실측 - KHOA천문조) ---
    print("[D] ref station residual...")
    ref_actual: dict[str, float] = {}
    ref_khoa: dict[str, float] = {}
    for ds in date_strings:
        ref_actual.update(fetch_khoa_obs_hourly(ref_code, ds))
        ref_khoa.update(fetch_khoa_pred_hourly(ref_code, ds))
        time.sleep(0.1)

    # 기준항 잔차 = 실측 - 천문조 (기상조 성분)
    ref_residual: dict[str, float] = {}
    for dt in ref_actual:
        if dt in ref_khoa:
            ref_residual[dt] = ref_actual[dt] - ref_khoa[dt]
    print(f"  ref actual: {len(ref_actual)}h, ref khoa: {len(ref_khoa)}h, residual: {len(ref_residual)}h")

    # --- E. 비교 ---
    print("\n[E] comparison...")

    # 공통 시간대 (타겟 실측 + TideBED + KHOA + 기준항 잔차 모두 있는 시간)
    common_times = sorted(
        set(all_tidebed_tide.keys())
        & set(target_actual.keys())
        & set(target_khoa_pred.keys())
        & set(ref_residual.keys())
    )

    if len(common_times) < 10:
        print(f"  [!] insufficient common hours: {len(common_times)}")
        # 디버깅: 각 set의 크기와 일부 키 출력
        print(f"    tidebed_tide keys sample: {list(all_tidebed_tide.keys())[:3]}")
        print(f"    target_actual keys sample: {list(target_actual.keys())[:3]}")
        print(f"    target_khoa keys sample: {list(target_khoa_pred.keys())[:3]}")
        print(f"    ref_residual keys sample: {list(ref_residual.keys())[:3]}")
        return None

    print(f"  common hours: {len(common_times)}")

    actuals = np.array([target_actual[t] for t in common_times])
    actual_range = actuals.max() - actuals.min()

    # Method A: TideBED 천문조만
    tidebed_vals = np.array([all_tidebed_tide[t] for t in common_times])

    # Method B: KHOA 관측소 천문조
    khoa_vals = np.array([target_khoa_pred[t] for t in common_times])

    # Method C: TideBED + 잔차(raw)
    ratio = transform_info["tide_range_ratio"]
    residuals = np.array([ref_residual[t] for t in common_times])
    corrected_vals = tidebed_vals + residuals * ratio

    # Method D: TideBED + zero-mean 잔차 (기준면 offset 제거)
    # 잔차에서 평균(=기준면 차이)을 빼서 순수 기상조 변동만 남김
    residuals_zm = residuals - residuals.mean()
    corrected_zm_vals = tidebed_vals + residuals_zm * ratio

    # 오차
    def calc_metrics(pred, actual):
        errors = np.abs(pred - actual)
        mae = float(errors.mean())
        rmse = float(np.sqrt((errors**2).mean()))
        ar = float(actual.max() - actual.min())
        nmae = (mae / ar * 100) if ar > 0 else 0
        return {"mae": round(mae, 2), "rmse": round(rmse, 2), "nmae": round(nmae, 2)}

    m_tidebed = calc_metrics(tidebed_vals, actuals)
    m_khoa = calc_metrics(khoa_vals, actuals)
    m_corrected = calc_metrics(corrected_vals, actuals)
    m_corrected_zm = calc_metrics(corrected_zm_vals, actuals)

    # 잔차 통계
    res_stats = {
        "mean": round(float(residuals.mean()), 2),
        "std": round(float(residuals.std()), 2),
        "max_abs": round(float(np.abs(residuals).max()), 2),
    }

    improvement = m_tidebed["mae"] - m_corrected["mae"]
    pct = (improvement / m_tidebed["mae"] * 100) if m_tidebed["mae"] > 0 else 0
    improvement_zm = m_tidebed["mae"] - m_corrected_zm["mae"]
    pct_zm = (improvement_zm / m_tidebed["mae"] * 100) if m_tidebed["mae"] > 0 else 0

    print(f"\n  {'Method':<40s} {'MAE(cm)':>10s} {'RMSE(cm)':>10s} {'nMAE(%)':>10s}")
    print(f"  {'-'*70}")
    print(f"  {'A. TideBED astro only':<40s} {m_tidebed['mae']:>10.2f} {m_tidebed['rmse']:>10.2f} {m_tidebed['nmae']:>10.2f}")
    print(f"  {'B. KHOA station astro':<40s} {m_khoa['mae']:>10.2f} {m_khoa['rmse']:>10.2f} {m_khoa['nmae']:>10.2f}")
    print(f"  {'C. TideBED + raw residual':<40s} {m_corrected['mae']:>10.2f} {m_corrected['rmse']:>10.2f} {m_corrected['nmae']:>10.2f}")
    print(f"  {'D. TideBED + zero-mean residual':<40s} {m_corrected_zm['mae']:>10.2f} {m_corrected_zm['rmse']:>10.2f} {m_corrected_zm['nmae']:>10.2f}")
    print(f"\n  ratio={ratio:.4f}, residual mean={res_stats['mean']}cm std={res_stats['std']}cm")
    print(f"  C(raw):      {improvement:+.2f}cm ({pct:+.1f}%) vs TideBED")
    print(f"  D(zero-mean): {improvement_zm:+.2f}cm ({pct_zm:+.1f}%) vs TideBED")

    return {
        "target": target_code,
        "target_name": target_info["name_kr"],
        "ref": ref_code,
        "ref_name": ref_info["name_kr"],
        "distance_km": round(dist, 1),
        "tidebed_ref": transform_info["reference_station"],
        "time_shift_min": transform_info["time_shift_min"],
        "range_ratio": transform_info["tide_range_ratio"],
        "common_hours": len(common_times),
        "actual_range": round(float(actual_range), 1),
        "tidebed_only": m_tidebed,
        "khoa_pred": m_khoa,
        "tidebed_raw_corrected": m_corrected,
        "tidebed_zm_corrected": m_corrected_zm,
        "residual_stats": res_stats,
        "improvement_raw_cm": round(improvement, 2),
        "improvement_zm_cm": round(improvement_zm, 2),
        "improvement_zm_pct": round(pct_zm, 1),
    }


# ========================================================================
# 메인
# ========================================================================

def main():
    print("TideBED v2: tidal range ratio correction")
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
                "m2": meta.get("tide_m2_amp", "?"),
            }
            print(f"  [O] {code} {info['name_kr']:6s} ref={meta.get('reference_station','?')}")
        else:
            print(f"  [X] {code} {info['name_kr']:6s}")

    print(f"\nTideBED OK: {len(tidebed_ok)}/{len(TIDE_STATION_INFO)}")

    # 2. 검증 쌍: TideBED 지원 관측소끼리 (10~150km)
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

    # 거리 구간별 대표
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
        time.sleep(0.5)

    # 4. 종합
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)

    if not results:
        print("No results")
        return

    print(f"\n{'target':>8s} {'ref':>8s} {'dist':>6s} "
          f"{'TideBED':>9s} {'KHOA':>9s} {'C.raw':>9s} {'D.zero-m':>9s} {'D improv':>9s}")
    print("-" * 80)

    for r in sorted(results, key=lambda x: x["distance_km"]):
        print(f"{r['target_name']:>8s} {r['ref_name']:>8s} {r['distance_km']:>5.1f}km "
              f"{r['tidebed_only']['mae']:>7.1f}cm "
              f"{r['khoa_pred']['mae']:>7.1f}cm "
              f"{r['tidebed_raw_corrected']['mae']:>7.1f}cm "
              f"{r['tidebed_zm_corrected']['mae']:>7.1f}cm "
              f"{r['improvement_zm_cm']:>+7.1f}cm")

    print("-" * 80)
    avg_tb = np.mean([r["tidebed_only"]["mae"] for r in results])
    avg_kh = np.mean([r["khoa_pred"]["mae"] for r in results])
    avg_raw = np.mean([r["tidebed_raw_corrected"]["mae"] for r in results])
    avg_zm = np.mean([r["tidebed_zm_corrected"]["mae"] for r in results])
    avg_im = avg_tb - avg_zm
    print(f"{'AVG':>8s} {'':>8s} {'':>6s} "
          f"{avg_tb:>7.1f}cm {avg_kh:>7.1f}cm {avg_raw:>7.1f}cm {avg_zm:>7.1f}cm {avg_im:>+7.1f}cm")

    # 거리별 평균
    print(f"\n--- Distance-based analysis (D: zero-mean) ---")
    for lo, hi in [(10, 30), (30, 60), (60, 100), (100, 150)]:
        bin_r = [r for r in results if lo <= r["distance_km"] < hi]
        if bin_r:
            b_tb = np.mean([r["tidebed_only"]["mae"] for r in bin_r])
            b_zm = np.mean([r["tidebed_zm_corrected"]["mae"] for r in bin_r])
            b_im = b_tb - b_zm
            print(f"  {lo:>3d}~{hi:>3d}km (n={len(bin_r):>2d}): "
                  f"TideBED={b_tb:.1f}cm -> D.zero-mean={b_zm:.1f}cm ({b_im:+.1f}cm)")

    # JSON 저장
    out = os.path.join(os.path.dirname(__file__), "tidebed_validation_v2_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()
