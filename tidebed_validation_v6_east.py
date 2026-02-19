"""
TideBED 격자 예측 v6: 동해 지역 전용 검증
==========================================
동해 특성: 저진폭 (~100cm), Group 1 (input_size=1)

관측소: 속초, 묵호, 후포, 포항, 울산, 울릉도, 왕돌초
- 해안선 따라 남북으로 길게 분포
- 관측소 간 거리가 넓음 (50~300km)
- 동해는 조차가 작아서 기상조(잔차)의 비중이 상대적으로 큼

검증:
  1. 동해 전체 TideBED 커버리지 확인
  2. 동해 관측소끼리 교차 검증 (모든 쌍)
  3. 남해동부(부산, 울산) 관측소와의 교차도 포함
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
# ConvLSTM
# ========================================================================
def predict_convlstm(obs_code, pred_date_str):
    station_info = TIDE_STATION_INFO[obs_code]
    group = station_info["group"]
    try: cache = _get_tide_model(group)
    except FileNotFoundError: return {}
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
        feat = df[["실측조위"]].values; scaled = scaler.transform(feat); cols = ["s0"]
    else:
        feat = df[["실측조위","sin_hour","cos_hour"]].values; scaled = scaler.transform(feat); cols = ["s0","s1","s2"]
    for i, c in enumerate(cols): df[c] = scaled[:, i]

    pred_idx = df[df["일시"].dt.strftime("%Y-%m-%d") == pred_date.strftime("%Y-%m-%d")].index
    if len(pred_idx) == 0 or pred_idx[0] < 24: return {}
    ps = pred_idx[0]

    seq = df.iloc[ps-24:ps][cols].values
    X = torch.tensor(seq, dtype=torch.float32).unsqueeze(0).to(device)
    with torch.no_grad(): yp = model(X).cpu().numpy().flatten()

    if input_size == 1: pred = scaler.inverse_transform(yp.reshape(-1,1)).flatten()
    else: pred = scaler.inverse_transform(np.column_stack([yp, np.zeros(24), np.zeros(24)]))[:, 0]

    times = df.iloc[ps:ps+24]["일시"].values
    return {str(pd.Timestamp(times[i])): round(float(pred[i]),2) for i in range(min(24,len(times)))}


# ========================================================================
# 검증
# ========================================================================
def validate_cross(target_code, ref_code, days=3):
    target_info = TIDE_STATION_INFO[target_code]
    ref_info = TIDE_STATION_INFO[ref_code]
    dist = haversine_km(target_info["lat"], target_info["lon"], ref_info["lat"], ref_info["lon"])

    print(f"\n{'='*70}")
    print(f"target={target_code}({target_info['name_kr']}) <- ref={ref_code}({ref_info['name_kr']}) dist={dist:.1f}km")
    print(f"{'='*70}")

    end_date = datetime.now() - timedelta(days=1)
    start_date = end_date - timedelta(days=days-1)
    dates = [(start_date + timedelta(days=d)).strftime("%Y%m%d") for d in range(days)]

    # 1. TideBED (타겟 좌표)
    print("[1] TideBED...")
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

    tidebed_ref = tf["reference_station"]
    tidebed_ref_code = NAME_TO_CODE.get(tidebed_ref)
    ratio = tf["tide_range_ratio"]; time_shift = tf["time_shift_min"]
    obs_mean = tf["obs_mean"]; tide_mean = tf["tide_mean"]
    print(f"  TideBED ref='{tidebed_ref}'->{tidebed_ref_code}, shift={time_shift}min, ratio={ratio:.4f}")
    print(f"  obs_range={tf['obs_range']}cm, tide_range={tf['tide_range']}cm")

    # 2. 타겟 실측 + KHOA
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

    # 4. TideBED 기준항 데이터
    tidebed_ref_actual, tidebed_ref_khoa = {}, {}
    if tidebed_ref_code and tidebed_ref_code != ref_code:
        print(f"[4] TideBED ref ({tidebed_ref_code}) data...")
        for ds in dates:
            tidebed_ref_actual.update(fetch_khoa_obs_hourly(tidebed_ref_code, ds))
            tidebed_ref_khoa.update(fetch_khoa_pred_hourly(tidebed_ref_code, ds))
            time.sleep(0.1)
    else:
        tidebed_ref_actual = ref_actual
        tidebed_ref_khoa = ref_khoa

    # 5. ConvLSTM
    print(f"[5] ConvLSTM...")
    ref_ai, target_ai = {}, {}
    for ds in dates:
        ref_ai.update(predict_convlstm(ref_code, ds))
        target_ai.update(predict_convlstm(target_code, ds))
    print(f"  ref AI: {len(ref_ai)}h, target AI: {len(target_ai)}h")

    if not ref_ai:
        print("  [!] ref AI failed"); return None

    # 6. 변환
    print("[6] transform...")
    # D1: TideBED 기준항 실측 → 변환
    grid_D1 = transform_ref_to_grid(tidebed_ref_actual, time_shift, ratio, obs_mean, tide_mean)

    if ref_code == tidebed_ref_code or not tidebed_ref_code:
        grid_D2 = transform_ref_to_grid(ref_actual, time_shift, ratio, obs_mean, tide_mean)
        grid_C = transform_ref_to_grid(ref_khoa, time_shift, ratio, obs_mean, tide_mean)
        grid_F = transform_ref_to_grid(ref_ai, time_shift, ratio, obs_mean, tide_mean)
    else:
        # ref ≠ TideBED ref → 잔차 전달
        ref_ai_res = {dt: ref_ai[dt]-ref_khoa[dt] for dt in ref_ai if dt in ref_khoa}
        ref_actual_res = {dt: ref_actual[dt]-ref_khoa[dt] for dt in ref_actual if dt in ref_khoa}

        syn_ai = {dt: tidebed_ref_khoa[dt]+ref_ai_res.get(dt,0) for dt in tidebed_ref_khoa if dt in ref_ai_res}
        syn_actual = {dt: tidebed_ref_khoa[dt]+ref_actual_res.get(dt,0) for dt in tidebed_ref_khoa if dt in ref_actual_res}

        grid_D2 = transform_ref_to_grid(syn_actual, time_shift, ratio, obs_mean, tide_mean)
        grid_C = transform_ref_to_grid(tidebed_ref_khoa, time_shift, ratio, obs_mean, tide_mean)
        grid_F = transform_ref_to_grid(syn_ai, time_shift, ratio, obs_mean, tide_mean)

    # 7. 비교
    common = sorted(
        set(all_tide.keys()) & set(target_actual.keys()) & set(target_khoa.keys())
        & set(grid_D1.keys()) & set(grid_D2.keys()) & set(grid_F.keys()) & set(grid_C.keys())
    )
    common_ai = sorted(set(common) & set(target_ai.keys()))

    if len(common) < 10:
        print(f"  [!] insufficient: {len(common)}"); return None

    print(f"  common: {len(common)}h, with_target_ai: {len(common_ai)}h")

    actuals_arr = np.array([target_actual[t] for t in common])
    actual_range = float(actuals_arr.max() - actuals_arr.min())

    def calc_m(pred_dict, times=common):
        p = np.array([pred_dict[t] for t in times])
        a = np.array([target_actual[t] for t in times])
        e = np.abs(p-a)
        return {"mae": round(float(e.mean()),2), "rmse": round(float(np.sqrt((e**2).mean())),2),
                "bias": round(float((p-a).mean()),2), "nmae": round(float(e.mean()/(a.max()-a.min())*100),2) if (a.max()-a.min())>0 else 0}

    m_A = calc_m(all_tide)
    m_B = calc_m(target_khoa)
    m_C = calc_m(grid_C)
    m_D1 = calc_m(grid_D1)
    m_D2 = calc_m(grid_D2)
    m_F = calc_m(grid_F)
    m_G = calc_m(target_ai, common_ai) if len(common_ai) >= 10 else None

    # ref AI 자체 정확도
    ref_ai_err = [abs(ref_ai[dt]-ref_actual[dt]) for dt in ref_ai if dt in ref_actual]
    ref_ai_mae = round(np.mean(ref_ai_err), 2) if ref_ai_err else None

    print(f"\n  {'Method':<55s} {'MAE':>7s} {'RMSE':>7s} {'Bias':>7s} {'nMAE%':>7s}")
    print(f"  {'-'*83}")
    print(f"  {'A. TideBED astro':<55s} {m_A['mae']:>7.2f} {m_A['rmse']:>7.2f} {m_A['bias']:>7.2f} {m_A['nmae']:>7.2f}")
    print(f"  {'B. KHOA tideObsPre (target)':<55s} {m_B['mae']:>7.2f} {m_B['rmse']:>7.2f} {m_B['bias']:>7.2f} {m_B['nmae']:>7.2f}")
    print(f"  {'C. ref KHOA -> transform':<55s} {m_C['mae']:>7.2f} {m_C['rmse']:>7.2f} {m_C['bias']:>7.2f} {m_C['nmae']:>7.2f}")
    print(f"  {'D1. TideBED ref actual -> transform (best)':<55s} {m_D1['mae']:>7.2f} {m_D1['rmse']:>7.2f} {m_D1['bias']:>7.2f} {m_D1['nmae']:>7.2f}")
    print(f"  {'D2. our ref actual -> transform':<55s} {m_D2['mae']:>7.2f} {m_D2['rmse']:>7.2f} {m_D2['bias']:>7.2f} {m_D2['nmae']:>7.2f}")
    print(f"  {'F. ref AI -> transform *** GRID AI ***':<55s} {m_F['mae']:>7.2f} {m_F['rmse']:>7.2f} {m_F['bias']:>7.2f} {m_F['nmae']:>7.2f}")
    if m_G:
        print(f"  {'G. target AI direct':<55s} {m_G['mae']:>7.2f} {m_G['rmse']:>7.2f} {m_G['bias']:>7.2f} {m_G['nmae']:>7.2f}")

    print(f"\n  dist={dist:.1f}km, actual_range={actual_range:.1f}cm, ref_AI_MAE={ref_ai_mae}cm")

    fa = m_A["mae"] - m_F["mae"]
    fg = m_F["mae"] - m_G["mae"] if m_G else None
    print(f"  F vs A: {fa:+.2f}cm, F vs G: {fg:+.2f}cm" if fg is not None else f"  F vs A: {fa:+.2f}cm")

    return {
        "target": target_code, "target_name": target_info["name_kr"],
        "ref": ref_code, "ref_name": ref_info["name_kr"],
        "dist_km": round(dist, 1),
        "actual_range": actual_range,
        "tidebed_ref": tidebed_ref, "tidebed_ref_code": tidebed_ref_code,
        "ratio": ratio, "time_shift": time_shift,
        "common_hours": len(common),
        "A": m_A, "B": m_B, "C": m_C,
        "D1": m_D1, "D2": m_D2,
        "F": m_F, "G": m_G,
        "ref_ai_mae": ref_ai_mae,
    }


# ========================================================================
# 메인
# ========================================================================
def main():
    print("TideBED v6: 동해(East Sea) 지역 검증")
    print(f"time: {datetime.now()}\n")

    # 동해 관측소 (Group 1)
    east_stations = {
        "DT_0012": "속초",
        "DT_0006": "묵호",
        "DT_0011": "후포",
        "DT_0091": "포항",
        "DT_0020": "울산",
        "DT_0013": "울릉도",
        "DT_0039": "왕돌초",
    }
    # 남해동부도 포함 (울산 인접)
    extra_stations = {
        "DT_0005": "부산",
        "DT_0056": "부산항신항",
    }
    all_test = {**east_stations, **extra_stations}

    # 1. TideBED 커버리지 확인
    print("=" * 70)
    print("Step 1: TideBED coverage (동해 + 남해동부)")
    print("=" * 70)

    date_str = datetime.now().strftime("%Y%m%d")
    tidebed_ok = {}
    for code, name in all_test.items():
        info = TIDE_STATION_INFO[code]
        result = fetch_tidebed(info["lat"], info["lon"], date_str)
        time.sleep(0.1)
        if result:
            meta = result.get("meta", {})
            ref = meta.get("reference_station", "?")
            ref_code = NAME_TO_CODE.get(ref, "?")
            tidebed_ok[code] = {"name": name, "ref": ref, "ref_code": ref_code}
            t = extract_tidebed_transform(result)
            rng = f"obs_range={t['obs_range']}cm, tide_range={t['tide_range']}cm" if t else ""
            print(f"  [O] {code} {name:6s} ref='{ref}'->{ref_code} {rng}")
        else:
            print(f"  [X] {code} {name:6s}")

    print(f"\nTideBED OK: {len(tidebed_ok)}/{len(all_test)}")

    # 2. 교차 쌍 생성 - 모든 TideBED 지원 관측소 쌍
    print("\n" + "=" * 70)
    print("Step 2: build test pairs")
    print("=" * 70)

    codes = list(tidebed_ok.keys())
    # 동해 내 모든 쌍 + 거리 제한 없음 (동해는 어차피 관측소가 적으니)
    pairs = []
    for t in codes:
        for r in codes:
            if t == r: continue
            d = haversine_km(
                TIDE_STATION_INFO[t]["lat"], TIDE_STATION_INFO[t]["lon"],
                TIDE_STATION_INFO[r]["lat"], TIDE_STATION_INFO[r]["lon"])
            pairs.append((t, r, d))

    pairs.sort(key=lambda x: x[2])

    # 너무 많으면 거리별 선택
    if len(pairs) > 20:
        selected = []
        for lo, hi in [(0, 50), (50, 100), (100, 200), (200, 400)]:
            bp = [(t,r,d) for t,r,d in pairs if lo <= d < hi]
            selected.extend(bp[:4])
        pairs = selected

    print(f"Test pairs: {len(pairs)}")
    for t, r, d in pairs:
        print(f"  {all_test.get(t, TIDE_STATION_INFO[t]['name_kr']):>6s} <- "
              f"{all_test.get(r, TIDE_STATION_INFO[r]['name_kr']):>6s}  {d:.1f}km")

    # 3. 검증
    print("\n" + "=" * 70)
    print("Step 3: validation")
    print("=" * 70)

    results = []
    for t, r, d in pairs:
        try:
            res = validate_cross(t, r, days=3)
            if res: results.append(res)
        except Exception as e:
            print(f"  [FAIL] {e}")
            import traceback; traceback.print_exc()
        time.sleep(0.5)

    # 4. 종합
    print("\n" + "=" * 70)
    print("SUMMARY - 동해 지역")
    print("=" * 70)

    if not results:
        print("No results"); return

    print(f"\n{'target':>6s} {'<-ref':>6s} {'dist':>6s} {'range':>6s} "
          f"{'A.TBed':>8s} {'B.KHOA':>8s} {'D2.ObTf':>8s} {'F.AITf':>8s} {'G.AIDr':>8s} {'F-A':>7s} {'F-G':>7s}")
    print("-" * 105)

    for r in sorted(results, key=lambda x: x["dist_km"]):
        g_str = f"{r['G']['mae']:.1f}cm" if r['G'] else "N/A"
        fg = r['F']['mae'] - r['G']['mae'] if r['G'] else float('nan')
        fg_str = f"{fg:+.1f}cm" if not math.isnan(fg) else "N/A"
        fa = r['A']['mae'] - r['F']['mae']
        print(f"{r['target_name']:>6s} {r['ref_name']:>6s} {r['dist_km']:>5.1f}km {r['actual_range']:>5.0f}cm "
              f"{r['A']['mae']:>6.1f}cm {r['B']['mae']:>6.1f}cm "
              f"{r['D2']['mae']:>6.1f}cm {r['F']['mae']:>6.1f}cm "
              f"{g_str:>8s} {fa:>+6.1f}cm {fg_str:>7s}")

    # 거리별 분석
    print(f"\n--- Distance analysis ---")
    for lo, hi in [(0, 50), (50, 100), (100, 200), (200, 400)]:
        br = [r for r in results if lo <= r["dist_km"] < hi]
        if br:
            a = np.mean([r["A"]["mae"] for r in br])
            f_ = np.mean([r["F"]["mae"] for r in br])
            g_vals = [r["G"]["mae"] for r in br if r["G"]]
            g = np.mean(g_vals) if g_vals else float('nan')
            g_str = f"{g:.1f}cm" if not math.isnan(g) else "N/A"
            print(f"  {lo:>3d}~{hi:>3d}km (n={len(br):>2d}): "
                  f"A.TBed={a:.1f}cm, F.AITf={f_:.1f}cm, G.AIDr={g_str}")

    # 전체 평균
    print(f"\n--- Overall (n={len(results)}) ---")
    for key, label in [("A","TideBED"), ("B","KHOA tideObsPre"), ("D2","실측전달"),
                       ("F","AI격자전달")]:
        avg = np.mean([r[key]["mae"] for r in results])
        print(f"  {label:>14s}: {avg:.2f}cm")
    g_all = [r["G"]["mae"] for r in results if r["G"]]
    if g_all:
        print(f"  {'AI직접예측':>14s}: {np.mean(g_all):.2f}cm (n={len(g_all)})")

    # 동해 특성 분석
    print(f"\n--- 동해 특성 ---")
    ranges = [r["actual_range"] for r in results]
    print(f"  평균 조차: {np.mean(ranges):.1f}cm (저진폭)")
    print(f"  TideBED 대비 기상조 비중 큼 → AI 잔차 예측의 중요도 높음")

    # F가 G보다 나은 경우 (격자전달 > 직접예측)
    better = [(r["target_name"], r["ref_name"], r["dist_km"],
               r["F"]["mae"], r["G"]["mae"], r["G"]["mae"]-r["F"]["mae"])
              for r in results if r["G"] and r["F"]["mae"] < r["G"]["mae"]]
    if better:
        print(f"\n--- F(격자전달) > G(직접예측) 인 케이스 ---")
        for tn, rn, d, f, g, diff in better:
            print(f"  {tn}<-{rn} ({d:.0f}km): F={f:.1f}cm < G={g:.1f}cm ({diff:+.1f}cm)")

    # JSON
    out = os.path.join(os.path.dirname(__file__), "tidebed_validation_v6_east_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()
