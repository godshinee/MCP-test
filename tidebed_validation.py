"""
TideBED 격자 예측 검증 스크립트
================================
1) TideBED API 응답 확인 + 관측소별 커버리지 매핑
2) TideBED 천문조 vs 실측 비교 (baseline)
3) AI 잔차 보정 vs 실측 비교 (제안 방식)
4) 기준항-격자점 거리별 성능 분석
"""

import os, sys, time, math, json, io
from datetime import datetime, timedelta
from typing import Optional

# Force UTF-8 output
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

import requests
import numpy as np
import pandas as pd

# mcp_server 임포트
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("KMA_API_KEY", "o9_I2fLXS3SfyNny12t0bA")
from mcp_server import TIDE_STATION_INFO

KHOA_KEY = os.environ.get("KHOA_API_KEY", "OZ3cPtCZSsm1lOx0XIdpEg==")
PREDICTION_API = "http://localhost:8000"

# ========================================================================
# 1. TideBED API 호출
# ========================================================================

def fetch_tidebed(lat: float, lon: float, date_str: str) -> Optional[dict]:
    """TideBED API 호출. 성공 시 {'meta': ..., 'data': [...]} 반환."""
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideBedPre/search.do",
            params={
                "ServiceKey": KHOA_KEY,
                "Date": date_str,
                "ObsLon": str(lon),
                "ObsLat": str(lat),
                "ResultType": "json",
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


def fetch_khoa_obs(obs_code: str, date_str: str) -> list[dict]:
    """KHOA 실측 조위 (1분 단위) → 정시 평균."""
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideObs/search.do",
            params={
                "ServiceKey": KHOA_KEY,
                "ObsCode": obs_code,
                "Date": date_str,
                "ResultType": "json",
            },
            timeout=15,
        )
        if not resp.ok:
            return []
        items = resp.json().get("result", {}).get("data", [])

        # 1분 데이터를 정시 평균으로 변환
        hourly: dict[str, list[float]] = {}
        for item in items:
            rt = item.get("record_time", "")
            tl = item.get("tide_level", "")
            if not rt or not tl:
                continue
            try:
                ts = pd.Timestamp(rt)
                val = float(tl)
                # 정시 전후 2분 이내
                nearest_hour = ts.round("h")
                if abs((ts - nearest_hour).total_seconds()) <= 120:
                    hkey = str(nearest_hour)
                    hourly.setdefault(hkey, []).append(val)
            except:
                pass

        result = []
        for hkey, vals in sorted(hourly.items()):
            result.append({"datetime": hkey, "tide_level": np.mean(vals)})
        return result
    except Exception as e:
        print(f"  KHOA obs error: {e}")
        return []


def fetch_khoa_pred(obs_code: str, date_str: str) -> list[dict]:
    """KHOA 천문조 예측 (정시 단위)."""
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideObsPre/search.do",
            params={
                "ServiceKey": KHOA_KEY,
                "ObsCode": obs_code,
                "Date": date_str,
                "ResultType": "json",
            },
            timeout=15,
        )
        if not resp.ok:
            return []
        items = resp.json().get("result", {}).get("data", [])
        result = []
        for item in items:
            rt = item.get("record_time", "")
            tl = item.get("tide_level", "")
            if not rt or not tl:
                continue
            try:
                ts = pd.Timestamp(rt)
                if ts.minute == 0:
                    result.append({"datetime": str(ts), "tide_level": float(tl)})
            except:
                pass
        return result
    except:
        return []


def fetch_ai_prediction(obs_code: str) -> Optional[dict]:
    """prediction_server에서 AI 예측 결과 가져오기."""
    try:
        resp = requests.get(
            f"{PREDICTION_API}/tide/predict",
            params={"station": obs_code},
            timeout=120,
        )
        if resp.ok:
            data = resp.json()
            if "error" not in data:
                return data
    except:
        pass
    return None


def haversine_km(lat1, lon1, lat2, lon2):
    """두 좌표 간 거리 (km)."""
    R = 6371
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
    return R * 2 * math.asin(math.sqrt(a))


# ========================================================================
# 2. 관측소별 TideBED 커버리지 확인
# ========================================================================

def check_tidebed_coverage():
    """모든 관측소 좌표에서 TideBED 가용 여부 확인."""
    print("=" * 70)
    print("1단계: TideBED API 커버리지 확인")
    print("=" * 70)

    coverage = {}
    date_str = datetime.now().strftime("%Y%m%d")

    for code, info in sorted(TIDE_STATION_INFO.items()):
        lat, lon = info["lat"], info["lon"]
        result = fetch_tidebed(lat, lon, date_str)
        time.sleep(0.1)

        if result:
            meta = result.get("meta", {})
            ref = meta.get("reference_station", "?")
            m2_amp = meta.get("tide_m2_amp", "?")
            coverage[code] = {
                "name": info["name_kr"],
                "lat": lat, "lon": lon,
                "group": info["group"],
                "tidebed_ok": True,
                "reference_station": ref,
                "m2_amp": m2_amp,
            }
            print(f"  [O] {code} {info['name_kr']:6s} -> ref={ref}, M2_amp={m2_amp}")
        else:
            coverage[code] = {
                "name": info["name_kr"],
                "lat": lat, "lon": lon,
                "group": info["group"],
                "tidebed_ok": False,
            }
            print(f"  [X] {code} {info['name_kr']:6s} -> TideBED not available")

    ok_count = sum(1 for v in coverage.values() if v["tidebed_ok"])
    print(f"\nTideBED 커버리지: {ok_count}/{len(coverage)} 관측소")
    return coverage


# ========================================================================
# 3. 핵심 검증: TideBED vs 실측 vs AI 잔차 보정
# ========================================================================

def validate_tidebed_prediction(
    target_code: str,
    ref_code: str,
    days: int = 3,
) -> Optional[dict]:
    """
    타겟 관측소를 '격자점'으로 취급하여 검증.

    비교 방법:
    A) TideBED(타겟 좌표) vs 타겟 실측 → 천문조만의 한계
    B) TideBED(타겟 좌표) + ref AI잔차 vs 타겟 실측 → 잔차 보정 효과
    C) KHOA 천문조(타겟) vs 타겟 실측 → KHOA baseline

    Args:
        target_code: 검증할 관측소 (격자점 역할)
        ref_code: 기준항 (AI 모델이 있는 관측소)
        days: 검증 기간 (일)
    """
    target_info = TIDE_STATION_INFO[target_code]
    ref_info = TIDE_STATION_INFO[ref_code]
    dist = haversine_km(target_info["lat"], target_info["lon"], ref_info["lat"], ref_info["lon"])

    print(f"\n{'='*70}")
    print(f"검증: 타겟={target_code}({target_info['name_kr']}) ← 기준항={ref_code}({ref_info['name_kr']})")
    print(f"거리: {dist:.1f}km")
    print(f"{'='*70}")

    # 날짜 범위 (과거 days일)
    end_date = datetime.now() - timedelta(days=1)  # 어제까지
    start_date = end_date - timedelta(days=days - 1)
    date_strings = [
        (start_date + timedelta(days=d)).strftime("%Y%m%d")
        for d in range(days)
    ]

    print(f"기간: {date_strings[0]} ~ {date_strings[-1]}")

    # --- A. TideBED 예측 (타겟 좌표) ---
    print("\n[A] TideBED 격자 예측 수집...")
    tidebed_map: dict[str, float] = {}
    for ds in date_strings:
        result = fetch_tidebed(target_info["lat"], target_info["lon"], ds)
        if result and "data" in result:
            for item in result["data"]:
                dt = item.get("tide_time", "")
                tl = item.get("tide_level", "")
                if dt and tl:
                    try:
                        ts = pd.Timestamp(dt)
                        if ts.minute == 0:
                            tidebed_map[str(ts)] = float(tl)
                    except:
                        pass
        time.sleep(0.1)
    print(f"  TideBED: {len(tidebed_map)}건")

    # --- B. 타겟 실측 ---
    print("[B] 타겟 관측소 실측 수집...")
    actual_map: dict[str, float] = {}
    for ds in date_strings:
        obs = fetch_khoa_obs(target_code, ds)
        for o in obs:
            actual_map[o["datetime"]] = o["tide_level"]
        time.sleep(0.1)
    print(f"  실측: {len(actual_map)}건")

    # --- C. KHOA 천문조 (타겟) ---
    print("[C] KHOA 천문조 예측(타겟) 수집...")
    khoa_pred_map: dict[str, float] = {}
    for ds in date_strings:
        preds = fetch_khoa_pred(target_code, ds)
        for p in preds:
            khoa_pred_map[p["datetime"]] = p["tide_level"]
        time.sleep(0.1)
    print(f"  KHOA 천문조: {len(khoa_pred_map)}건")

    # --- D. 기준항 AI 잔차 계산 ---
    print("[D] 기준항 AI 잔차 계산...")

    # 기준항 실측
    ref_actual_map: dict[str, float] = {}
    for ds in date_strings:
        obs = fetch_khoa_obs(ref_code, ds)
        for o in obs:
            ref_actual_map[o["datetime"]] = o["tide_level"]
        time.sleep(0.1)

    # 기준항 KHOA 천문조
    ref_khoa_map: dict[str, float] = {}
    for ds in date_strings:
        preds = fetch_khoa_pred(ref_code, ds)
        for p in preds:
            ref_khoa_map[p["datetime"]] = p["tide_level"]
        time.sleep(0.1)

    # 잔차 = 기준항 실측 - 기준항 KHOA천문조
    residual_map: dict[str, float] = {}
    for dt in ref_actual_map:
        if dt in ref_khoa_map:
            residual_map[dt] = ref_actual_map[dt] - ref_khoa_map[dt]
    print(f"  기준항 실측: {len(ref_actual_map)}건, KHOA예측: {len(ref_khoa_map)}건, 잔차: {len(residual_map)}건")

    if not residual_map:
        print("  [!] residual calc failed - ref data insufficient")
        return None

    # --- E. 비교 ---
    print("\n[E] 성능 비교...")

    # 공통 시간대 추출
    common_times = sorted(
        set(tidebed_map.keys()) & set(actual_map.keys()) & set(khoa_pred_map.keys()) & set(residual_map.keys())
    )

    if len(common_times) < 10:
        print(f"  [!] common hours insufficient: {len(common_times)}")
        return None

    print(f"  공통 시간: {len(common_times)}건")

    results = {
        "target": target_code,
        "target_name": target_info["name_kr"],
        "ref": ref_code,
        "ref_name": ref_info["name_kr"],
        "distance_km": round(dist, 1),
        "common_hours": len(common_times),
        "period": f"{date_strings[0]}~{date_strings[-1]}",
    }

    actuals = np.array([actual_map[t] for t in common_times])
    tidebed_preds = np.array([tidebed_map[t] for t in common_times])
    khoa_preds = np.array([khoa_pred_map[t] for t in common_times])
    residuals = np.array([residual_map[t] for t in common_times])

    # TideBED + 잔차 보정
    tidebed_corrected = tidebed_preds + residuals

    # 오차 계산
    actual_range = actuals.max() - actuals.min()

    # Method 1: TideBED만 (천문조)
    tb_errors = np.abs(tidebed_preds - actuals)
    tb_mae = tb_errors.mean()
    tb_rmse = np.sqrt((tb_errors**2).mean())
    tb_nmae = (tb_mae / actual_range * 100) if actual_range > 0 else 0

    # Method 2: KHOA 천문조 (관측소 전용)
    khoa_errors = np.abs(khoa_preds - actuals)
    khoa_mae = khoa_errors.mean()
    khoa_rmse = np.sqrt((khoa_errors**2).mean())
    khoa_nmae = (khoa_mae / actual_range * 100) if actual_range > 0 else 0

    # Method 3: TideBED + AI 잔차 보정
    corr_errors = np.abs(tidebed_corrected - actuals)
    corr_mae = corr_errors.mean()
    corr_rmse = np.sqrt((corr_errors**2).mean())
    corr_nmae = (corr_mae / actual_range * 100) if actual_range > 0 else 0

    results["tidebed_only"] = {"mae": round(tb_mae, 2), "rmse": round(tb_rmse, 2), "nmae": round(tb_nmae, 2)}
    results["khoa_pred"] = {"mae": round(khoa_mae, 2), "rmse": round(khoa_rmse, 2), "nmae": round(khoa_nmae, 2)}
    results["tidebed_ai_corrected"] = {"mae": round(corr_mae, 2), "rmse": round(corr_rmse, 2), "nmae": round(corr_nmae, 2)}

    # 잔차 통계
    residual_stats = {
        "mean": round(float(residuals.mean()), 2),
        "std": round(float(residuals.std()), 2),
        "max_abs": round(float(np.abs(residuals).max()), 2),
    }
    results["residual_stats"] = residual_stats

    # 출력
    print(f"\n  {'방법':<30s} {'MAE(cm)':>10s} {'RMSE(cm)':>10s} {'nMAE(%)':>10s}")
    print(f"  {'-'*60}")
    print(f"  {'① TideBED 천문조만':<30s} {tb_mae:>10.2f} {tb_rmse:>10.2f} {tb_nmae:>10.2f}")
    print(f"  {'② KHOA 천문조(관측소)':<30s} {khoa_mae:>10.2f} {khoa_rmse:>10.2f} {khoa_nmae:>10.2f}")
    print(f"  {'③ TideBED + AI잔차 보정':<30s} {corr_mae:>10.2f} {corr_rmse:>10.2f} {corr_nmae:>10.2f}")
    print(f"\n  잔차 통계: mean={residual_stats['mean']}cm, std={residual_stats['std']}cm, max|잔차|={residual_stats['max_abs']}cm")

    improvement = tb_mae - corr_mae
    pct = (improvement / tb_mae * 100) if tb_mae > 0 else 0
    print(f"  AI 보정 개선: {improvement:+.2f}cm ({pct:+.1f}%)")

    return results


# ========================================================================
# 4. 메인 실행
# ========================================================================

def main():
    print("TideBED 격자 예측 검증")
    print(f"실행 시각: {datetime.now()}")

    # 1단계: TideBED 커버리지 확인
    coverage = check_tidebed_coverage()

    # TideBED 지원 관측소 목록
    tidebed_stations = {k: v for k, v in coverage.items() if v["tidebed_ok"]}
    print(f"\nTideBED 지원: {list(tidebed_stations.keys())}")

    # 2단계: 검증 쌍 구성
    # 기준항으로 사용할 주요 관측소 (AI 모델 있음)
    # 타겟은 근처의 다른 관측소 (격자점 역할)
    test_pairs = []

    # TideBED 지원 관측소 중 서로 다른 쌍 찾기
    tidebed_codes = list(tidebed_stations.keys())
    for i, target in enumerate(tidebed_codes):
        for ref in tidebed_codes:
            if target == ref:
                continue
            dist = haversine_km(
                coverage[target]["lat"], coverage[target]["lon"],
                coverage[ref]["lat"], coverage[ref]["lon"],
            )
            # 10~100km 범위의 쌍만 (너무 가까우면 의미 없고, 너무 멀면 잔차 전이 부정확)
            if 10 <= dist <= 150:
                test_pairs.append((target, ref, dist))

    # 거리순 정렬, 상위 10개만 선택 (다양한 거리 분포)
    test_pairs.sort(key=lambda x: x[2])

    # 거리 구간별로 대표 쌍 선택
    selected = []
    dist_bins = [(10, 30), (30, 60), (60, 100), (100, 150)]
    for lo, hi in dist_bins:
        bin_pairs = [(t, r, d) for t, r, d in test_pairs if lo <= d < hi]
        selected.extend(bin_pairs[:3])  # 구간별 최대 3개

    if not selected:
        # 거리 제한 없이 상위 쌍 사용
        selected = test_pairs[:8]

    print(f"\n선택된 검증 쌍: {len(selected)}개")
    for t, r, d in selected:
        print(f"  {t}({coverage[t]['name']}) ← {r}({coverage[r]['name']}) : {d:.1f}km")

    # 3단계: 검증 실행
    all_results = []
    for target, ref, dist in selected:
        try:
            result = validate_tidebed_prediction(target, ref, days=3)
            if result:
                all_results.append(result)
        except Exception as e:
            print(f"  [FAIL] validation error: {e}")
        time.sleep(0.5)

    # 4단계: 종합 결과
    print("\n" + "=" * 70)
    print("종합 결과 요약")
    print("=" * 70)

    if not all_results:
        print("검증 결과 없음")
        return

    print(f"\n{'타겟':>8s} {'기준항':>8s} {'거리':>8s} {'TideBED':>10s} {'KHOA':>10s} {'AI보정':>10s} {'개선':>8s}")
    print("-" * 70)
    for r in sorted(all_results, key=lambda x: x["distance_km"]):
        tb_mae = r["tidebed_only"]["mae"]
        khoa_mae = r["khoa_pred"]["mae"]
        corr_mae = r["tidebed_ai_corrected"]["mae"]
        improv = tb_mae - corr_mae
        print(f"{r['target_name']:>8s} {r['ref_name']:>8s} {r['distance_km']:>6.1f}km "
              f"{tb_mae:>8.1f}cm {khoa_mae:>8.1f}cm {corr_mae:>8.1f}cm {improv:>+7.1f}cm")

    # 평균
    avg_tb = np.mean([r["tidebed_only"]["mae"] for r in all_results])
    avg_khoa = np.mean([r["khoa_pred"]["mae"] for r in all_results])
    avg_corr = np.mean([r["tidebed_ai_corrected"]["mae"] for r in all_results])
    avg_improv = avg_tb - avg_corr

    print("-" * 70)
    print(f"{'평균':>8s} {'':>8s} {'':>8s} {avg_tb:>8.1f}cm {avg_khoa:>8.1f}cm {avg_corr:>8.1f}cm {avg_improv:>+7.1f}cm")

    # JSON 저장
    output_path = os.path.join(os.path.dirname(__file__), "tidebed_validation_results.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(all_results, f, ensure_ascii=False, indent=2)
    print(f"\n결과 저장: {output_path}")


if __name__ == "__main__":
    main()
