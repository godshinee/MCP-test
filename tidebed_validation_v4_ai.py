"""
TideBED 격자 예측 검증 v4: 실제 AI(ConvLSTM) 예측값 활용
=========================================================
v3b에서 확인된 것: 기준항 실측 전달 시 MAE 4.9cm (상한)
v4: 실제 ConvLSTM 예측값으로 잔차를 추출하여 격자 전달 시 실제 성능 측정

방법:
  [A] TideBED 천문조만 (baseline)
  [B] KHOA tideObsPre (관측소 전용, upper bound)
  [C] TideBED ref tideObsPre → 변환 (천문조 transfer)
  [D] TideBED ref 실측 → 변환 (실측 transfer, best-case)
  [F] TideBED ref AI예측 → 변환 (AI transfer, 실제 성능) ← NEW!

  F에서:
    1. ConvLSTM으로 기준항의 미래 24h 조위 예측
    2. AI예측 - tideObsPre = AI 잔차(기상조 예측)
    3. tidebed_tide + AI잔차 × 조고비 (조시차 적용) = 격자점 예측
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
from mcp_server import TIDE_STATION_INFO, _get_tide_model, _get_khoa_client

KHOA_KEY = os.environ.get("KHOA_API_KEY", "OZ3cPtCZSsm1lOx0XIdpEg==")


# ========================================================================
# TideBED ref 이름 → KHOA obs_code
# ========================================================================

def build_name_to_code_map() -> dict[str, str]:
    m: dict[str, str] = {}
    for code, info in TIDE_STATION_INFO.items():
        m[info["name_kr"]] = code
    m["인천송도"] = "DT_0052"
    m["경인항"] = "DT_0044"
    m["잠진도"] = "DT_0093"
    m["굴업도"] = "DT_0065"
    m["복사초"] = "DT_0094"
    m["안흥"] = "DT_0067"
    return m

NAME_TO_CODE = build_name_to_code_map()


# ========================================================================
# API 호출
# ========================================================================

def fetch_tidebed(lat: float, lon: float, date_str: str) -> Optional[dict]:
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideBedPre/search.do",
            params={"ServiceKey": KHOA_KEY, "Date": date_str,
                    "ObsLon": str(lon), "ObsLat": str(lat), "ResultType": "json"},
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
# TideBED 변환
# ========================================================================

def extract_tidebed_transform(tidebed_result: dict) -> dict:
    meta = tidebed_result.get("meta", {})
    data = tidebed_result.get("data", [])
    ref_station = meta.get("reference_station", "?")

    obs_times, tide_times, obs_levels, tide_levels = [], [], [], []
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

    time_shifts = [(tt - ot).total_seconds() / 60 for ot, tt in zip(obs_times, tide_times)]
    time_shift = np.median(time_shifts)
    obs_range = max(obs_levels) - min(obs_levels)
    tide_range = max(tide_levels) - min(tide_levels)
    ratio = tide_range / obs_range if obs_range > 0 else 1.0
    obs_mean = np.mean(obs_levels)
    tide_mean = np.mean(tide_levels)

    obs_hourly, tide_hourly = {}, {}
    for i, ot in enumerate(obs_times):
        if ot.minute == 0 and ot.second == 0:
            obs_hourly[str(ot)] = obs_levels[i]
    for i, tt in enumerate(tide_times):
        if tt.minute == 0 and tt.second == 0:
            tide_hourly[str(tt)] = tide_levels[i]

    return {
        "reference_station": ref_station,
        "time_shift_min": round(time_shift, 1),
        "tide_range_ratio": round(ratio, 4),
        "obs_range": round(obs_range, 1),
        "tide_range": round(tide_range, 1),
        "obs_mean": round(obs_mean, 2),
        "tide_mean": round(tide_mean, 2),
        "obs_hourly": obs_hourly,
        "tide_hourly": tide_hourly,
    }


def transform_ref_to_grid(ref_values: dict[str, float], time_shift_min: float,
                          ratio: float, obs_mean: float, tide_mean: float) -> dict[str, float]:
    result = {}
    for dt_str, val in ref_values.items():
        try:
            ts = pd.Timestamp(dt_str)
            shifted = ts + pd.Timedelta(minutes=time_shift_min)
            shifted_hour = shifted.round("h")
            deviation = val - obs_mean
            grid_val = tide_mean + deviation * ratio
            result[str(shifted_hour)] = grid_val
        except:
            pass
    return result


# ========================================================================
# ConvLSTM 예측
# ========================================================================

def predict_convlstm(obs_code: str, pred_date_str: str) -> dict[str, float]:
    """
    ConvLSTM으로 기준항의 24h 조위 예측.
    Returns: {datetime_str: predicted_level_cm}
    """
    import torch

    station_info = TIDE_STATION_INFO[obs_code]
    group = station_info["group"]

    try:
        cache = _get_tide_model(group)
    except FileNotFoundError as e:
        print(f"    [!] Model not found for group {group}: {e}")
        return {}

    model = cache["model"]
    scaler = cache["scaler"]
    device = cache["device"]
    input_size = cache.get("input_size", 3)

    # 데이터 수집
    pred_date = datetime.strptime(pred_date_str, "%Y%m%d")
    start_date = (pred_date - timedelta(days=2)).strftime("%Y%m%d")

    client = _get_khoa_client()
    df = client.fetch_tide_data(obs_code, start_date, days=4)

    if df.empty or len(df) < 24:
        print(f"    [!] Insufficient data for {obs_code}: {len(df)} rows")
        return {}

    # 전처리
    df = df.sort_values("일시").reset_index(drop=True)
    full_range = pd.date_range(df["일시"].min(), df["일시"].max(), freq="h")
    df = df.set_index("일시").reindex(full_range).rename_axis("일시").reset_index()
    df["실측조위"] = df["실측조위"].interpolate(method="linear", limit_direction="both")
    df = df.dropna(subset=["실측조위"]).reset_index(drop=True)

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

    # 예측 날짜 인덱스
    pred_date_fmt = pred_date.strftime("%Y-%m-%d")
    pred_indices = df[df["일시"].dt.strftime("%Y-%m-%d") == pred_date_fmt].index

    if len(pred_indices) == 0 or pred_indices[0] < 24:
        print(f"    [!] Cannot find pred start for {pred_date_fmt}")
        return {}

    pred_start = pred_indices[0]
    input_df = df.iloc[pred_start - 24:pred_start]

    if len(input_df) < 24:
        return {}

    # ConvLSTM 추론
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

    # 시간 매핑
    output_times = df.iloc[pred_start:pred_start + 24]["일시"].values
    result = {}
    for i in range(min(24, len(output_times))):
        ts = pd.Timestamp(output_times[i])
        if ts.minute == 0:
            result[str(ts)] = round(float(model_pred[i]), 2)

    return result


# ========================================================================
# 검증
# ========================================================================

def validate_station_with_ai(target_code: str, days: int = 3) -> Optional[dict]:
    """
    타겟 관측소를 격자점으로 가정하여, 실제 AI 예측 기반 격자 전달 성능 측정.
    """
    target_info = TIDE_STATION_INFO[target_code]

    print(f"\n{'='*70}")
    print(f"target={target_code}({target_info['name_kr']})")
    print(f"{'='*70}")

    end_date = datetime.now() - timedelta(days=1)
    start_date = end_date - timedelta(days=days - 1)
    date_strings = [(start_date + timedelta(days=d)).strftime("%Y%m%d") for d in range(days)]
    print(f"period: {date_strings[0]} ~ {date_strings[-1]}")

    # 1. TideBED
    print("\n[1] TideBED fetch...")
    all_tidebed_tide, all_tidebed_obs = {}, {}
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
    obs_mean = transform_info["obs_mean"]
    tide_mean = transform_info["tide_mean"]
    print(f"  ref='{ref_name}', shift={time_shift}min, ratio={ratio:.4f}")

    # 2. ref → KHOA code
    ref_code = NAME_TO_CODE.get(ref_name)
    if not ref_code:
        for code, info in TIDE_STATION_INFO.items():
            if ref_name in info["name_kr"] or info["name_kr"] in ref_name:
                ref_code = code
                break
    if not ref_code:
        print(f"  [!] Cannot map '{ref_name}'")
        return None

    ref_info = TIDE_STATION_INFO[ref_code]
    dist = haversine_km(target_info["lat"], target_info["lon"], ref_info["lat"], ref_info["lon"])
    print(f"  ref_code={ref_code}({ref_info['name_kr']}), dist={dist:.1f}km")

    # 3. 타겟 실측
    print("[3] target actual...")
    target_actual = {}
    for ds in date_strings:
        target_actual.update(fetch_khoa_obs_hourly(target_code, ds))
        time.sleep(0.1)
    print(f"  target actual: {len(target_actual)}h")

    # 4. 타겟 KHOA pred
    print("[4] target KHOA pred...")
    target_khoa_pred = {}
    for ds in date_strings:
        target_khoa_pred.update(fetch_khoa_pred_hourly(target_code, ds))
        time.sleep(0.1)
    print(f"  target KHOA pred: {len(target_khoa_pred)}h")

    # 5. 기준항 데이터
    print(f"[5] ref station ({ref_code}) data...")
    ref_actual, ref_khoa_pred = {}, {}
    for ds in date_strings:
        ref_actual.update(fetch_khoa_obs_hourly(ref_code, ds))
        ref_khoa_pred.update(fetch_khoa_pred_hourly(ref_code, ds))
        time.sleep(0.1)
    print(f"  ref actual: {len(ref_actual)}h, ref KHOA pred: {len(ref_khoa_pred)}h")

    # 기준항 잔차 (실측)
    ref_residual = {}
    for dt in ref_actual:
        if dt in ref_khoa_pred:
            ref_residual[dt] = ref_actual[dt] - ref_khoa_pred[dt]

    # 6. ConvLSTM 예측 (기준항)
    print(f"[6] ConvLSTM prediction for ref {ref_code}...")
    ref_ai_pred = {}
    for ds in date_strings:
        day_pred = predict_convlstm(ref_code, ds)
        ref_ai_pred.update(day_pred)
        print(f"  {ds}: {len(day_pred)}h predicted")

    if not ref_ai_pred:
        print("  [!] AI prediction failed")
        return None

    print(f"  total AI predictions: {len(ref_ai_pred)}h")

    # AI 잔차 = AI예측 - tideObsPre
    ref_ai_residual = {}
    for dt in ref_ai_pred:
        if dt in ref_khoa_pred:
            ref_ai_residual[dt] = ref_ai_pred[dt] - ref_khoa_pred[dt]
    print(f"  AI residual (AI - tideObsPre): {len(ref_ai_residual)}h")

    # 기준항 AI 예측의 자체 정확도 (참고용)
    ai_vs_actual_errors = []
    for dt in ref_ai_pred:
        if dt in ref_actual:
            ai_vs_actual_errors.append(abs(ref_ai_pred[dt] - ref_actual[dt]))
    if ai_vs_actual_errors:
        ref_ai_mae = np.mean(ai_vs_actual_errors)
        print(f"  ref AI 자체 정확도: MAE={ref_ai_mae:.2f}cm (기준항에서의 AI 예측 오차)")

    # 7. 격자 변환
    print("[7] grid transform...")

    # C: ref tideObsPre → transform
    grid_from_pred = transform_ref_to_grid(ref_khoa_pred, time_shift, ratio, obs_mean, tide_mean)

    # D: ref 실측 → transform (best-case)
    grid_from_actual = transform_ref_to_grid(ref_actual, time_shift, ratio, obs_mean, tide_mean)

    # F: ref AI예측 → transform (실제 AI 성능)
    grid_from_ai = transform_ref_to_grid(ref_ai_pred, time_shift, ratio, obs_mean, tide_mean)

    print(f"  C.pred: {len(grid_from_pred)}h, D.actual: {len(grid_from_actual)}h, F.ai: {len(grid_from_ai)}h")

    # 8. 비교
    print("\n[8] comparison...")

    common_times = sorted(
        set(all_tidebed_tide.keys())
        & set(target_actual.keys())
        & set(target_khoa_pred.keys())
        & set(grid_from_pred.keys())
        & set(grid_from_actual.keys())
        & set(grid_from_ai.keys())
    )

    if len(common_times) < 10:
        print(f"  [!] insufficient common hours: {len(common_times)}")
        # 디버깅
        sets_info = {
            "tidebed_tide": set(all_tidebed_tide.keys()),
            "target_actual": set(target_actual.keys()),
            "target_khoa": set(target_khoa_pred.keys()),
            "grid_pred": set(grid_from_pred.keys()),
            "grid_actual": set(grid_from_actual.keys()),
            "grid_ai": set(grid_from_ai.keys()),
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
    pred_grid = np.array([grid_from_pred[t] for t in common_times])
    actual_grid = np.array([grid_from_actual[t] for t in common_times])
    ai_grid = np.array([grid_from_ai[t] for t in common_times])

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
    m_C = calc_metrics(pred_grid, actuals)
    m_D = calc_metrics(actual_grid, actuals)
    m_F = calc_metrics(ai_grid, actuals)

    print(f"\n  {'Method':<55s} {'MAE':>7s} {'RMSE':>7s} {'Bias':>7s} {'nMAE%':>7s}")
    print(f"  {'-'*83}")
    print(f"  {'A. TideBED astro only':<55s} {m_A['mae']:>7.2f} {m_A['rmse']:>7.2f} {m_A['bias']:>7.2f} {m_A['nmae']:>7.2f}")
    print(f"  {'B. KHOA station tideObsPre':<55s} {m_B['mae']:>7.2f} {m_B['rmse']:>7.2f} {m_B['bias']:>7.2f} {m_B['nmae']:>7.2f}")
    print(f"  {'C. ref tideObsPre -> transform':<55s} {m_C['mae']:>7.2f} {m_C['rmse']:>7.2f} {m_C['bias']:>7.2f} {m_C['nmae']:>7.2f}")
    print(f"  {'D. ref actual -> transform (best-case)':<55s} {m_D['mae']:>7.2f} {m_D['rmse']:>7.2f} {m_D['bias']:>7.2f} {m_D['nmae']:>7.2f}")
    print(f"  {'F. ref AI(ConvLSTM) -> transform  *** NEW ***':<55s} {m_F['mae']:>7.2f} {m_F['rmse']:>7.2f} {m_F['bias']:>7.2f} {m_F['nmae']:>7.2f}")

    improv_F_vs_A = m_A["mae"] - m_F["mae"]
    improv_F_vs_B = m_B["mae"] - m_F["mae"]
    print(f"\n  F(AI) vs A(TideBED): {improv_F_vs_A:+.2f}cm")
    print(f"  F(AI) vs B(KHOA): {improv_F_vs_B:+.2f}cm")
    print(f"  F(AI) vs D(best): F={m_F['mae']:.2f}cm, D={m_D['mae']:.2f}cm (gap={m_F['mae']-m_D['mae']:.2f}cm)")

    ref_ai_mae_val = round(np.mean(ai_vs_actual_errors), 2) if ai_vs_actual_errors else None

    return {
        "target": target_code,
        "target_name": target_info["name_kr"],
        "tidebed_ref_name": ref_name,
        "ref_code": ref_code,
        "ref_name": ref_info["name_kr"],
        "distance_to_ref_km": round(dist, 1),
        "time_shift_min": time_shift,
        "range_ratio": ratio,
        "common_hours": len(common_times),
        "actual_range": round(float(actual_range), 1),
        "A_tidebed_only": m_A,
        "B_khoa_station": m_B,
        "C_pred_transfer": m_C,
        "D_actual_transfer": m_D,
        "F_ai_transfer": m_F,
        "ref_ai_mae": ref_ai_mae_val,
        "improv_F_vs_A": round(improv_F_vs_A, 2),
        "improv_F_vs_B": round(improv_F_vs_B, 2),
    }


# ========================================================================
# 메인
# ========================================================================

def main():
    print("TideBED v4: AI(ConvLSTM) 격자 예측 실전 검증")
    print(f"time: {datetime.now()}\n")

    # Self-ref 관측소만 테스트 (v3b에서 유효성 확인된 것)
    # 향화도/교본초는 TideBED 자체 문제, 안산은 Other-ref → 제외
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
        "DT_0093",  # 소무의도
        "DT_0094",  # 서거차도
    ]

    results = []
    for code in test_stations:
        name = TIDE_STATION_INFO[code]["name_kr"]
        print(f"\n>>> Testing {code}({name})...")
        try:
            res = validate_station_with_ai(code, days=3)
            if res:
                results.append(res)
        except Exception as e:
            print(f"  [FAIL] {e}")
            import traceback
            traceback.print_exc()
        time.sleep(0.5)

    # 종합
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)

    if not results:
        print("No results")
        return

    print(f"\n{'target':>8s} {'ref':>8s} {'A.TBed':>8s} {'B.KHOA':>8s} {'C.PrTf':>8s} {'D.ObTf':>8s} "
          f"{'F.AI':>8s} {'F-A':>7s} {'F-B':>7s} {'refAI':>7s}")
    print("-" * 95)

    for r in results:
        ref_ai_str = f"{r['ref_ai_mae']:.1f}cm" if r['ref_ai_mae'] else "?"
        print(f"{r['target_name']:>8s} {r['ref_name']:>8s} "
              f"{r['A_tidebed_only']['mae']:>6.1f}cm "
              f"{r['B_khoa_station']['mae']:>6.1f}cm "
              f"{r['C_pred_transfer']['mae']:>6.1f}cm "
              f"{r['D_actual_transfer']['mae']:>6.1f}cm "
              f"{r['F_ai_transfer']['mae']:>6.1f}cm "
              f"{r['improv_F_vs_A']:>+6.1f}cm "
              f"{r['improv_F_vs_B']:>+6.1f}cm "
              f"{ref_ai_str:>7s}")

    print("-" * 95)

    avg = {}
    for key in ["A_tidebed_only", "B_khoa_station", "C_pred_transfer", "D_actual_transfer", "F_ai_transfer"]:
        avg[key] = np.mean([r[key]["mae"] for r in results])

    print(f"{'AVG':>8s} {'':>8s} "
          f"{avg['A_tidebed_only']:>6.1f}cm "
          f"{avg['B_khoa_station']:>6.1f}cm "
          f"{avg['C_pred_transfer']:>6.1f}cm "
          f"{avg['D_actual_transfer']:>6.1f}cm "
          f"{avg['F_ai_transfer']:>6.1f}cm "
          f"{avg['A_tidebed_only']-avg['F_ai_transfer']:>+6.1f}cm "
          f"{avg['B_khoa_station']-avg['F_ai_transfer']:>+6.1f}cm")

    print(f"\n--- KEY RESULTS ---")
    print(f"  A. TideBED 천문조:    {avg['A_tidebed_only']:.2f}cm")
    print(f"  B. KHOA 관측소전용:    {avg['B_khoa_station']:.2f}cm")
    print(f"  C. 천문조 전달:       {avg['C_pred_transfer']:.2f}cm")
    print(f"  D. 실측 전달 (상한):  {avg['D_actual_transfer']:.2f}cm")
    print(f"  F. AI 예측 전달:      {avg['F_ai_transfer']:.2f}cm  *** 핵심 결과 ***")
    print(f"\n  F vs A: {avg['A_tidebed_only']-avg['F_ai_transfer']:+.2f}cm (TideBED 대비)")
    print(f"  F vs B: {avg['B_khoa_station']-avg['F_ai_transfer']:+.2f}cm (KHOA 관측소 대비)")
    print(f"  F vs D: gap={avg['F_ai_transfer']-avg['D_actual_transfer']:.2f}cm (이론적 상한과의 차이)")

    ref_ai_maes = [r["ref_ai_mae"] for r in results if r["ref_ai_mae"] is not None]
    if ref_ai_maes:
        print(f"\n  기준항 AI 예측 정확도 (avg): {np.mean(ref_ai_maes):.2f}cm")

    # JSON 저장
    out = os.path.join(os.path.dirname(__file__), "tidebed_validation_v4_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()
