"""
TideBED 격자 예측 v5: 교차 관측소 검증 (Cross-station)
=======================================================
핵심 질문: 관측소 A의 AI 예측을 관측소 B 위치로 격자 전달하면 정확도는?

검증 방법:
  - TideBED 지원 관측소 쌍을 거리별로 구성 (10~200km)
  - 기준항(ref)의 ConvLSTM 예측 → 조시차/조고비 → 타겟(target) 위치 격자점 예측
  - 타겟의 실측과 비교

비교 대상:
  [A] TideBED 천문조만 (타겟 좌표)
  [B] KHOA tideObsPre (타겟 관측소 전용)
  [C] ref tideObsPre → 변환 → 격자점 (천문조 transfer)
  [D] ref 실측 → 변환 → 격자점 (best-case)
  [F] ref AI(ConvLSTM) → 변환 → 격자점 (실제 AI)
  [G] target AI(ConvLSTM) 직접 예측 (비교용: 관측소가 있을 때)
"""

import os, sys, time, math, json, io
from datetime import datetime, timedelta
from typing import Optional

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

import requests
import numpy as np
import pandas as pd
import torch

sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("KMA_API_KEY", "o9_I2fLXS3SfyNny12t0bA")
from mcp_server import TIDE_STATION_INFO, _get_tide_model, _get_khoa_client

KHOA_KEY = os.environ.get("KHOA_API_KEY", "OZ3cPtCZSsm1lOx0XIdpEg==")


# ========================================================================
# ref name → code
# ========================================================================
def build_name_to_code_map():
    m = {}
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
    except:
        return None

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
            rt, tl = item.get("record_time", ""), item.get("tide_level", "")
            if not rt or not tl: continue
            try:
                ts = pd.Timestamp(rt)
                val = float(tl)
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
            rt, tl = item.get("record_time", ""), item.get("tide_level", "")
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
# TideBED transform
# ========================================================================

def extract_tidebed_transform(tidebed_result):
    meta = tidebed_result.get("meta", {})
    data = tidebed_result.get("data", [])
    ref_station = meta.get("reference_station", "?")

    obs_times, tide_times, obs_levels, tide_levels = [], [], [], []
    for item in data:
        ot, tt = item.get("obs_time",""), item.get("tide_time","")
        ol, tl = item.get("obs_level",""), item.get("tide_level","")
        if ot and tt and ol and tl:
            try:
                obs_times.append(pd.Timestamp(ot)); tide_times.append(pd.Timestamp(tt))
                obs_levels.append(float(ol)); tide_levels.append(float(tl))
            except: pass
    if not obs_times: return {}

    time_shifts = [(tt-ot).total_seconds()/60 for ot,tt in zip(obs_times,tide_times)]
    time_shift = np.median(time_shifts)
    obs_range = max(obs_levels)-min(obs_levels)
    tide_range = max(tide_levels)-min(tide_levels)
    ratio = tide_range/obs_range if obs_range>0 else 1.0

    obs_hourly, tide_hourly = {}, {}
    for i, ot in enumerate(obs_times):
        if ot.minute==0 and ot.second==0: obs_hourly[str(ot)] = obs_levels[i]
    for i, tt in enumerate(tide_times):
        if tt.minute==0 and tt.second==0: tide_hourly[str(tt)] = tide_levels[i]

    return {
        "reference_station": ref_station,
        "time_shift_min": round(time_shift, 1),
        "tide_range_ratio": round(ratio, 4),
        "obs_mean": round(np.mean(obs_levels), 2),
        "tide_mean": round(np.mean(tide_levels), 2),
        "obs_range": round(obs_range, 1),
        "tide_range": round(tide_range, 1),
        "obs_hourly": obs_hourly,
        "tide_hourly": tide_hourly,
    }

def transform_ref_to_grid(ref_values, time_shift_min, ratio, obs_mean, tide_mean):
    result = {}
    for dt_str, val in ref_values.items():
        try:
            ts = pd.Timestamp(dt_str)
            shifted = (ts + pd.Timedelta(minutes=time_shift_min)).round("h")
            result[str(shifted)] = tide_mean + (val - obs_mean) * ratio
        except: pass
    return result


# ========================================================================
# ConvLSTM 예측
# ========================================================================

def predict_convlstm(obs_code, pred_date_str):
    station_info = TIDE_STATION_INFO[obs_code]
    group = station_info["group"]
    try:
        cache = _get_tide_model(group)
    except FileNotFoundError:
        return {}

    model, scaler, device = cache["model"], cache["scaler"], cache["device"]
    input_size = cache.get("input_size", 3)

    pred_date = datetime.strptime(pred_date_str, "%Y%m%d")
    start_date = (pred_date - timedelta(days=2)).strftime("%Y%m%d")
    client = _get_khoa_client()
    df = client.fetch_tide_data(obs_code, start_date, days=4)
    if df.empty or len(df) < 24: return {}

    df = df.sort_values("일시").reset_index(drop=True)
    full_range = pd.date_range(df["일시"].min(), df["일시"].max(), freq="h")
    df = df.set_index("일시").reindex(full_range).rename_axis("일시").reset_index()
    df["실측조위"] = df["실측조위"].interpolate(method="linear", limit_direction="both")
    df = df.dropna(subset=["실측조위"]).reset_index(drop=True)

    df["hour"] = df["일시"].dt.hour
    M2 = 12.42
    df["sin_hour"] = np.sin(2*np.pi*df["hour"]/M2)
    df["cos_hour"] = np.cos(2*np.pi*df["hour"]/M2)

    if input_size == 1:
        feat = df[["실측조위"]].values
        scaled = scaler.transform(feat)
        cols = ["s0"]
    else:
        feat = df[["실측조위","sin_hour","cos_hour"]].values
        scaled = scaler.transform(feat)
        cols = ["s0","s1","s2"]
    for i, c in enumerate(cols): df[c] = scaled[:, i]

    pred_idx = df[df["일시"].dt.strftime("%Y-%m-%d") == pred_date.strftime("%Y-%m-%d")].index
    if len(pred_idx) == 0 or pred_idx[0] < 24: return {}

    ps = pred_idx[0]
    seq = df.iloc[ps-24:ps][cols].values
    X = torch.tensor(seq, dtype=torch.float32).unsqueeze(0).to(device)
    with torch.no_grad():
        yp = model(X).cpu().numpy().flatten()

    if input_size == 1:
        pred = scaler.inverse_transform(yp.reshape(-1,1)).flatten()
    else:
        pred = scaler.inverse_transform(np.column_stack([yp, np.zeros(24), np.zeros(24)]))[:, 0]

    times = df.iloc[ps:ps+24]["일시"].values
    return {str(pd.Timestamp(times[i])): round(float(pred[i]),2) for i in range(min(24,len(times)))}


# ========================================================================
# 교차 검증
# ========================================================================

def validate_cross(target_code, ref_code, days=3):
    """ref의 AI 예측 → 타겟 좌표로 격자 전달, 타겟 실측과 비교"""
    target_info = TIDE_STATION_INFO[target_code]
    ref_info = TIDE_STATION_INFO[ref_code]
    dist = haversine_km(target_info["lat"], target_info["lon"], ref_info["lat"], ref_info["lon"])

    print(f"\n{'='*70}")
    print(f"target={target_code}({target_info['name_kr']}) <- ref={ref_code}({ref_info['name_kr']}) dist={dist:.1f}km")
    print(f"{'='*70}")

    end_date = datetime.now() - timedelta(days=1)
    start_date = end_date - timedelta(days=days-1)
    dates = [(start_date + timedelta(days=d)).strftime("%Y%m%d") for d in range(days)]

    # 1. TideBED (타겟 좌표) - 기준항 정보 포함
    print("[1] TideBED (target coords)...")
    all_tide, all_obs = {}, {}
    tf = None
    for ds in dates:
        r = fetch_tidebed(target_info["lat"], target_info["lon"], ds)
        if r:
            t = extract_tidebed_transform(r)
            if t: tf = t; all_tide.update(t["tide_hourly"]); all_obs.update(t["obs_hourly"])
        time.sleep(0.1)
    if not tf:
        print("  [!] TideBED not available"); return None

    # TideBED가 할당한 기준항 확인
    tidebed_ref = tf["reference_station"]
    tidebed_ref_code = NAME_TO_CODE.get(tidebed_ref)
    print(f"  TideBED ref='{tidebed_ref}' -> {tidebed_ref_code}")
    print(f"  shift={tf['time_shift_min']}min, ratio={tf['tide_range_ratio']:.4f}")

    ratio = tf["tide_range_ratio"]
    time_shift = tf["time_shift_min"]
    obs_mean = tf["obs_mean"]
    tide_mean = tf["tide_mean"]

    # 2. 타겟 실측 + KHOA pred
    print("[2] target data...")
    target_actual, target_khoa = {}, {}
    for ds in dates:
        target_actual.update(fetch_khoa_obs_hourly(target_code, ds))
        target_khoa.update(fetch_khoa_pred_hourly(target_code, ds))
        time.sleep(0.1)
    print(f"  actual: {len(target_actual)}h, KHOA: {len(target_khoa)}h")

    # 3. ref 데이터
    print(f"[3] ref ({ref_code}) data...")
    ref_actual, ref_khoa = {}, {}
    for ds in dates:
        ref_actual.update(fetch_khoa_obs_hourly(ref_code, ds))
        ref_khoa.update(fetch_khoa_pred_hourly(ref_code, ds))
        time.sleep(0.1)
    print(f"  ref actual: {len(ref_actual)}h, ref KHOA: {len(ref_khoa)}h")

    # 4. TideBED 기준항 데이터 (ref와 다를 수 있음)
    tidebed_ref_actual, tidebed_ref_khoa = {}, {}
    if tidebed_ref_code and tidebed_ref_code != ref_code:
        print(f"[4] TideBED ref ({tidebed_ref_code}) data...")
        for ds in dates:
            tidebed_ref_actual.update(fetch_khoa_obs_hourly(tidebed_ref_code, ds))
            tidebed_ref_khoa.update(fetch_khoa_pred_hourly(tidebed_ref_code, ds))
            time.sleep(0.1)
        print(f"  tidebed_ref actual: {len(tidebed_ref_actual)}h")
    else:
        tidebed_ref_actual = ref_actual
        tidebed_ref_khoa = ref_khoa

    # 5. ConvLSTM 예측
    print(f"[5] ConvLSTM predictions...")
    # ref AI 예측
    ref_ai = {}
    for ds in dates:
        ref_ai.update(predict_convlstm(ref_code, ds))
    print(f"  ref AI: {len(ref_ai)}h")

    # target AI 예측 (직접 예측 - 비교용)
    target_ai = {}
    for ds in dates:
        target_ai.update(predict_convlstm(target_code, ds))
    print(f"  target AI (direct): {len(target_ai)}h")

    # TideBED 기준항 실측 → 변환 (best-case)
    grid_from_tidebed_ref_actual = transform_ref_to_grid(
        tidebed_ref_actual, time_shift, ratio, obs_mean, tide_mean)

    # ref AI → 변환 (핵심!)
    # 여기서 ref는 우리가 선택한 관측소이므로, TideBED 기준항과 다를 수 있음
    # ref의 AI 예측값을 TideBED 기준항의 스케일로 조정해야 함
    # 단, ref == tidebed_ref인 경우는 그대로 사용
    if ref_code == tidebed_ref_code or not tidebed_ref_code:
        # ref가 TideBED 기준항과 동일 → 바로 변환
        grid_from_ref_ai = transform_ref_to_grid(ref_ai, time_shift, ratio, obs_mean, tide_mean)
        grid_from_ref_actual = transform_ref_to_grid(ref_actual, time_shift, ratio, obs_mean, tide_mean)
        grid_from_ref_khoa = transform_ref_to_grid(ref_khoa, time_shift, ratio, obs_mean, tide_mean)
    else:
        # ref ≠ TideBED 기준항
        # TideBED는 기준항(tidebed_ref)의 값을 기대하는데, 다른 관측소(ref)의 값을 넣으면 안됨
        # 해결: ref의 잔차(실측-천문조)를 TideBED 기준항의 천문조에 더해서 "보정된 기준항 값" 생성
        print(f"  [!] ref({ref_code}) != TideBED ref({tidebed_ref_code}): using residual transfer")

        # ref 잔차 = ref 값 - ref 천문조
        ref_ai_residual = {dt: ref_ai[dt] - ref_khoa[dt] for dt in ref_ai if dt in ref_khoa}
        ref_actual_residual = {dt: ref_actual[dt] - ref_khoa[dt] for dt in ref_actual if dt in ref_khoa}

        # TideBED 기준항의 천문조에 ref 잔차를 더함 (기상조 전달)
        synthetic_ai = {dt: tidebed_ref_khoa[dt] + ref_ai_residual.get(dt, 0)
                       for dt in tidebed_ref_khoa if dt in ref_ai_residual}
        synthetic_actual = {dt: tidebed_ref_khoa[dt] + ref_actual_residual.get(dt, 0)
                          for dt in tidebed_ref_khoa if dt in ref_actual_residual}

        grid_from_ref_ai = transform_ref_to_grid(synthetic_ai, time_shift, ratio, obs_mean, tide_mean)
        grid_from_ref_actual = transform_ref_to_grid(synthetic_actual, time_shift, ratio, obs_mean, tide_mean)
        grid_from_ref_khoa = transform_ref_to_grid(tidebed_ref_khoa, time_shift, ratio, obs_mean, tide_mean)

    print(f"  grid_ai: {len(grid_from_ref_ai)}h, grid_actual: {len(grid_from_ref_actual)}h")

    # 6. 비교
    print("[6] comparison...")
    common = sorted(
        set(all_tide.keys()) & set(target_actual.keys()) & set(target_khoa.keys())
        & set(grid_from_ref_ai.keys()) & set(grid_from_ref_actual.keys())
        & set(grid_from_tidebed_ref_actual.keys())
    )

    # target AI도 common에 포함된 시간만
    common_with_target_ai = sorted(set(common) & set(target_ai.keys()))

    if len(common) < 10:
        print(f"  [!] insufficient: {len(common)}")
        return None

    print(f"  common: {len(common)}h, with_target_ai: {len(common_with_target_ai)}h")

    actuals = np.array([target_actual[t] for t in common])

    def calc_m(pred_dict, times=common):
        pred = np.array([pred_dict[t] for t in times])
        act = np.array([target_actual[t] for t in times])
        e = np.abs(pred - act)
        return {"mae": round(float(e.mean()),2), "rmse": round(float(np.sqrt((e**2).mean())),2),
                "bias": round(float((pred-act).mean()),2)}

    m_A = calc_m(all_tide)
    m_B = calc_m(target_khoa)
    m_C = calc_m(grid_from_ref_khoa)
    m_D_tidebed = calc_m(grid_from_tidebed_ref_actual)
    m_D_ref = calc_m(grid_from_ref_actual)
    m_F = calc_m(grid_from_ref_ai)

    # G: target AI 직접 예측 (common_with_target_ai 기준)
    m_G = None
    if len(common_with_target_ai) >= 10:
        m_G = calc_m(target_ai, common_with_target_ai)

    # ref AI 자체 정확도
    ref_ai_errors = [abs(ref_ai[dt]-ref_actual[dt]) for dt in ref_ai if dt in ref_actual]
    ref_ai_mae = round(np.mean(ref_ai_errors), 2) if ref_ai_errors else None

    print(f"\n  {'Method':<55s} {'MAE':>7s} {'RMSE':>7s} {'Bias':>7s}")
    print(f"  {'-'*76}")
    print(f"  {'A. TideBED astro':<55s} {m_A['mae']:>7.2f} {m_A['rmse']:>7.2f} {m_A['bias']:>7.2f}")
    print(f"  {'B. KHOA target tideObsPre':<55s} {m_B['mae']:>7.2f} {m_B['rmse']:>7.2f} {m_B['bias']:>7.2f}")
    print(f"  {'C. ref KHOA pred -> transform':<55s} {m_C['mae']:>7.2f} {m_C['rmse']:>7.2f} {m_C['bias']:>7.2f}")
    print(f"  {'D1. TideBED ref actual -> transform (best)':<55s} {m_D_tidebed['mae']:>7.2f} {m_D_tidebed['rmse']:>7.2f} {m_D_tidebed['bias']:>7.2f}")
    print(f"  {'D2. our ref actual -> transform':<55s} {m_D_ref['mae']:>7.2f} {m_D_ref['rmse']:>7.2f} {m_D_ref['bias']:>7.2f}")
    print(f"  {'F. ref AI -> transform *** GRID AI ***':<55s} {m_F['mae']:>7.2f} {m_F['rmse']:>7.2f} {m_F['bias']:>7.2f}")
    if m_G:
        print(f"  {'G. target AI direct (n={})'.format(len(common_with_target_ai)):<55s} {m_G['mae']:>7.2f} {m_G['rmse']:>7.2f} {m_G['bias']:>7.2f}")

    print(f"\n  dist={dist:.1f}km, ratio={ratio:.4f}, shift={time_shift}min")
    print(f"  ref AI MAE (at ref station): {ref_ai_mae}cm")

    return {
        "target": target_code, "target_name": target_info["name_kr"],
        "ref": ref_code, "ref_name": ref_info["name_kr"],
        "dist_km": round(dist, 1),
        "tidebed_ref": tidebed_ref, "tidebed_ref_code": tidebed_ref_code,
        "ratio": ratio, "time_shift": time_shift,
        "common_hours": len(common),
        "A": m_A, "B": m_B, "C": m_C,
        "D1_tidebed_ref": m_D_tidebed, "D2_our_ref": m_D_ref,
        "F_ai_grid": m_F, "G_ai_direct": m_G,
        "ref_ai_mae": ref_ai_mae,
    }


# ========================================================================
# 메인
# ========================================================================

def main():
    print("TideBED v5: Cross-station AI grid prediction")
    print(f"time: {datetime.now()}\n")

    # TideBED 지원 + ConvLSTM 예측 가능한 관측소 목록
    # (소무의도 DT_0093, 서거차도 DT_0094는 KHOA API 데이터 없어서 제외)
    stations = [
        "DT_0007",  # 목포 (남해서부)
        "DT_0017",  # 대산 (서해중부)
        "DT_0020",  # 울산 (동해)
        "DT_0021",  # 추자도 (남해서부)
        "DT_0024",  # 장항 (서해중부)
        "DT_0031",  # 거문도 (남해서부)
        "DT_0037",  # 어청도 (서해중부)
        "DT_0043",  # 영흥도 (서해북부)
        "DT_0044",  # 영종대교 (서해북부)
        "DT_0049",  # 광양 (남해서부)
        "DT_0050",  # 태안 (서해중부)
        "DT_0051",  # 서천마량 (서해중부)
        "DT_0056",  # 부산항신항 (남해동부)
        "DT_0061",  # 삼천포 (남해동부)
        "DT_0065",  # 덕적도 (서해북부)
    ]

    # 거리별 다양한 쌍 생성
    pairs = []
    for i, t in enumerate(stations):
        for j, r in enumerate(stations):
            if t == r: continue
            d = haversine_km(
                TIDE_STATION_INFO[t]["lat"], TIDE_STATION_INFO[t]["lon"],
                TIDE_STATION_INFO[r]["lat"], TIDE_STATION_INFO[r]["lon"])
            pairs.append((t, r, d))

    pairs.sort(key=lambda x: x[2])

    # 거리 구간별 대표 선택
    selected = []
    for lo, hi in [(10, 30), (30, 60), (60, 100), (100, 150), (150, 250)]:
        bin_p = [(t, r, d) for t, r, d in pairs if lo <= d < hi]
        selected.extend(bin_p[:3])

    print(f"Test pairs: {len(selected)}")
    for t, r, d in selected:
        tn = TIDE_STATION_INFO[t]["name_kr"]
        rn = TIDE_STATION_INFO[r]["name_kr"]
        print(f"  {tn:>6s} <- {rn:>6s}  {d:.1f}km")

    # 검증
    results = []
    for t, r, d in selected:
        try:
            res = validate_cross(t, r, days=3)
            if res:
                results.append(res)
        except Exception as e:
            print(f"  [FAIL] {e}")
            import traceback; traceback.print_exc()
        time.sleep(0.5)

    # 종합
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)

    if not results:
        print("No results"); return

    print(f"\n{'target':>6s} {'<-ref':>6s} {'dist':>6s} "
          f"{'A.TBed':>8s} {'B.KHOA':>8s} {'D2.ObTf':>8s} {'F.AITf':>8s} {'G.AIDr':>8s} {'F-A':>7s} {'F-G':>7s}")
    print("-" * 95)

    for r in sorted(results, key=lambda x: x["dist_km"]):
        g_str = f"{r['G_ai_direct']['mae']:.1f}cm" if r['G_ai_direct'] else "N/A"
        fg = r['F_ai_grid']['mae'] - r['G_ai_direct']['mae'] if r['G_ai_direct'] else float('nan')
        fg_str = f"{fg:+.1f}cm" if not math.isnan(fg) else "N/A"
        fa = r['A']['mae'] - r['F_ai_grid']['mae']
        print(f"{r['target_name']:>6s} {r['ref_name']:>6s} {r['dist_km']:>5.1f}km "
              f"{r['A']['mae']:>6.1f}cm {r['B']['mae']:>6.1f}cm "
              f"{r['D2_our_ref']['mae']:>6.1f}cm {r['F_ai_grid']['mae']:>6.1f}cm "
              f"{g_str:>8s} {fa:>+6.1f}cm {fg_str:>7s}")

    # 거리별 평균
    print(f"\n--- Distance analysis ---")
    for lo, hi in [(10, 30), (30, 60), (60, 100), (100, 150), (150, 250)]:
        br = [r for r in results if lo <= r["dist_km"] < hi]
        if br:
            a = np.mean([r["A"]["mae"] for r in br])
            b = np.mean([r["B"]["mae"] for r in br])
            d2 = np.mean([r["D2_our_ref"]["mae"] for r in br])
            f = np.mean([r["F_ai_grid"]["mae"] for r in br])
            g_vals = [r["G_ai_direct"]["mae"] for r in br if r["G_ai_direct"]]
            g = np.mean(g_vals) if g_vals else float('nan')
            g_str = f"{g:.1f}cm" if not math.isnan(g) else "N/A"
            print(f"  {lo:>3d}~{hi:>3d}km (n={len(br):>2d}): "
                  f"A.TBed={a:.1f}cm, D2.ObTf={d2:.1f}cm, F.AITf={f:.1f}cm, G.AIDr={g_str}")

    # 전체 평균
    print(f"\n--- Overall (n={len(results)}) ---")
    for key, label in [("A","TideBED"), ("B","KHOA"), ("D2_our_ref","실측전달"),
                       ("F_ai_grid","AI격자전달")]:
        avg = np.mean([r[key]["mae"] for r in results])
        print(f"  {label:>12s}: {avg:.2f}cm")
    g_all = [r["G_ai_direct"]["mae"] for r in results if r["G_ai_direct"]]
    if g_all:
        print(f"  {'AI직접예측':>12s}: {np.mean(g_all):.2f}cm (n={len(g_all)})")

    # JSON 저장
    out = os.path.join(os.path.dirname(__file__), "tidebed_validation_v5_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()
