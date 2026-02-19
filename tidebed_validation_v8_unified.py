"""
TideBED v8: 통합 비교 (API 값 그대로 활용)
=============================================
TideBED API의 tide_level을 직접 사용하여 5가지 방식을 한 테이블에서 비교

비교 대상:
  [A] TideBED tide_level (API 그대로, KHOA 격자점 천문조)
  [B] KHOA tideObsPre (관측소 전용 천문조)
  [C] 내 방식 변환 (TideBED 파라미터 + ref 천문조 → 단일 ratio 변환)
  [D] ConvLSTM AI 직접 예측
  [E] AI + 변환 파이프라인 (ConvLSTM → TideBED 파라미터로 격자 전달)

모든 결과를 실측값과 비교하여 MAE/RMSE/Bias 산출
"""

import os, sys, time, math, json, io
from datetime import datetime, timedelta
from typing import Optional, Dict, Tuple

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
# ref name → code mapping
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
# ConvLSTM 모델 지원 관측소
# ========================================================================
TIDE_MODEL_STATIONS = {
    1: ["DT_0012", "DT_0006", "DT_0011", "DT_0091", "DT_0020", "DT_0005"],
    2: ["DT_0014", "DT_0029", "DT_0016", "DT_0027", "DT_0049", "DT_0031"],
    3: ["DT_0004", "DT_0023", "DT_0010", "DT_0021", "DT_0007"],
    4: ["DT_0018", "DT_0025", "DT_0024", "DT_0051", "DT_0037"],
    5: ["DT_0001", "DT_0002", "DT_0050", "DT_0067", "DT_0043", "DT_0017",
        "DT_0044", "DT_0065"],
}
ALL_MODEL_STATIONS = set()
STATION_GROUP = {}
for g, codes in TIDE_MODEL_STATIONS.items():
    for c in codes:
        ALL_MODEL_STATIONS.add(c)
        STATION_GROUP[c] = g


# ========================================================================
# API 함수들
# ========================================================================
def fetch_tidebed(lat, lon, date_str):
    """TideBED API에서 격자점 천문조 + 기준항 천문조 데이터를 가져옴"""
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


def parse_tidebed_hourly(tidebed_result):
    """TideBED 응답에서 정시 데이터만 추출 + 메타"""
    meta = tidebed_result.get("meta", {})
    data = tidebed_result.get("data", [])
    ref_station = meta.get("reference_station", "?")

    tide_hourly = {}  # 격자점 천문조
    obs_hourly = {}   # 기준항 천문조

    for item in data:
        ot = item.get("obs_time", "")
        tt = item.get("tide_time", "")
        ol = item.get("obs_level", "")
        tl = item.get("tide_level", "")
        if not (ot and tt and ol and tl): continue
        try:
            obs_ts = pd.Timestamp(ot)
            tide_ts = pd.Timestamp(tt)
            # 정시만 추출
            if obs_ts.minute == 0 and obs_ts.second == 0:
                obs_hourly[str(obs_ts)] = float(ol)
            if tide_ts.minute == 0 and tide_ts.second == 0:
                tide_hourly[str(tide_ts)] = float(tl)
        except: pass

    # 변환 파라미터도 추출 (전체 1분 데이터로)
    all_obs = []
    all_tide = []
    time_shifts = []
    for item in data:
        ot = item.get("obs_time", "")
        tt = item.get("tide_time", "")
        ol = item.get("obs_level", "")
        tl = item.get("tide_level", "")
        if not (ot and tt and ol and tl): continue
        try:
            all_obs.append(float(ol))
            all_tide.append(float(tl))
            dt = (pd.Timestamp(tt) - pd.Timestamp(ot)).total_seconds() / 60
            time_shifts.append(dt)
        except: pass

    obs_arr = np.array(all_obs)
    tide_arr = np.array(all_tide)
    obs_range = obs_arr.max() - obs_arr.min() if len(obs_arr) > 0 else 1
    tide_range = tide_arr.max() - tide_arr.min() if len(tide_arr) > 0 else 1

    transform_params = {
        "ratio": tide_range / obs_range if obs_range > 0 else 1.0,
        "time_shift_min": float(np.median(time_shifts)) if time_shifts else 0.0,
        "obs_mean": float(obs_arr.mean()) if len(obs_arr) > 0 else 0.0,
        "tide_mean": float(tide_arr.mean()) if len(tide_arr) > 0 else 0.0,
    }

    return {
        "ref_station": ref_station,
        "meta": meta,
        "tide_hourly": tide_hourly,
        "obs_hourly": obs_hourly,
        "transform_params": transform_params,
    }


def fetch_khoa_obs_hourly(obs_code, date_str):
    """KHOA 실측 조위 (정시)"""
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideObs/search.do",
            params={"ServiceKey": KHOA_KEY, "ObsCode": obs_code,
                    "Date": date_str, "ResultType": "json"},
            timeout=15)
        if not resp.ok: return {}
        items = resp.json().get("result", {}).get("data", [])
        hourly = {}
        for item in items:
            rt = item.get("record_time", "")
            tl = item.get("tide_level", "")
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
    """KHOA 관측소 전용 천문조 (tideObsPre)"""
    try:
        resp = requests.get(
            "http://www.khoa.go.kr/api/oceangrid/tideObsPre/search.do",
            params={"ServiceKey": KHOA_KEY, "ObsCode": obs_code,
                    "Date": date_str, "ResultType": "json"},
            timeout=15)
        if not resp.ok: return {}
        items = resp.json().get("result", {}).get("data", [])
        result = {}
        for item in items:
            rt = item.get("record_time", "")
            tl = item.get("tide_level", "")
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
# 변환 함수
# ========================================================================
def apply_transform(ref_values, params):
    """내 방식: 단일 ratio + median shift 변환"""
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
# ConvLSTM 예측
# ========================================================================
def predict_convlstm(obs_code, date_str):
    """ConvLSTM 모델로 24시간 조위 예측"""
    if obs_code not in ALL_MODEL_STATIONS:
        return None

    try:
        from mcp_server import _get_tide_model

        group = STATION_GROUP[obs_code]
        model_info = _get_tide_model(group)
        if not model_info: return None

        model = model_info["model"]
        scaler = model_info["scaler"]
        input_size = model_info.get("input_size", 3)
        device = model_info.get("device", "cpu")

        # 데이터 수집: date_str 전날 24시간 (직접 KHOA API 호출)
        target_date = datetime.strptime(date_str, "%Y%m%d")
        prev_date = target_date - timedelta(days=1)

        import torch

        # KHOA 실측 API 직접 호출 (DataFrame 문제 회피)
        hourly = fetch_khoa_obs_hourly(obs_code, prev_date.strftime("%Y%m%d"))

        # 24시간 정시 데이터 구성
        times_24 = []
        for h in range(24):
            t = prev_date.replace(hour=h, minute=0, second=0)
            times_24.append(str(t))

        vals = []
        for t in times_24:
            if t in hourly:
                vals.append(hourly[t])
            else:
                return None  # 데이터 부족

        vals = np.array(vals, dtype=np.float32)

        # 스케일링 + 예측 (mcp_server.py predict_tide와 동일한 shape)
        if input_size == 1:
            scaled = scaler.transform(vals.reshape(-1, 1))
            # shape: (1, 24, 1) - 3D tensor
            x = torch.FloatTensor(scaled).unsqueeze(0).to(device)
        else:
            # M2 period features
            period_M2 = 12.4206
            hours = np.arange(24, dtype=np.float32)
            sin_m2 = np.sin(2 * np.pi * hours / period_M2)
            cos_m2 = np.cos(2 * np.pi * hours / period_M2)
            features = np.column_stack([vals, sin_m2, cos_m2])
            scaled = scaler.transform(features)
            # shape: (1, 24, 3) - 3D tensor
            x = torch.FloatTensor(scaled).unsqueeze(0).to(device)

        model.eval()
        with torch.no_grad():
            pred = model(x)

        pred_np = pred.cpu().numpy().flatten()

        # 역스케일링
        if input_size == 1:
            pred_inv = scaler.inverse_transform(pred_np.reshape(-1, 1)).flatten()
        else:
            dummy = np.zeros(24)
            pred_features = np.column_stack([pred_np, dummy, dummy])
            pred_inv = scaler.inverse_transform(pred_features)[:, 0]

        # 결과 dict
        result = {}
        for h in range(24):
            t = target_date.replace(hour=h, minute=0, second=0)
            result[str(t)] = float(pred_inv[h])

        return result

    except Exception as e:
        print(f"    [!] ConvLSTM error: {e}")
        return None


# ========================================================================
# 메인 검증
# ========================================================================
def validate_station(target_code, days=3):
    """한 관측소에서 5가지 방식 비교"""
    target_info = TIDE_STATION_INFO[target_code]

    print(f"\n{'='*70}")
    print(f"target={target_code}({target_info['name_kr']})")
    print(f"{'='*70}")

    end_date = datetime.now() - timedelta(days=1)
    start_date = end_date - timedelta(days=days-1)
    dates = [(start_date + timedelta(days=d)).strftime("%Y%m%d") for d in range(days)]

    # ──────────── 1. TideBED API ────────────
    print("[1] TideBED API...")
    all_tide_hourly = {}   # A: 격자점 천문조 (API 그대로)
    all_obs_hourly_tb = {} # 기준항 천문조 (from TideBED)
    transform_params = None
    ref_station_name = None

    for ds in dates:
        r = fetch_tidebed(target_info["lat"], target_info["lon"], ds)
        if r:
            parsed = parse_tidebed_hourly(r)
            if parsed:
                all_tide_hourly.update(parsed["tide_hourly"])
                all_obs_hourly_tb.update(parsed["obs_hourly"])
                transform_params = parsed["transform_params"]
                ref_station_name = parsed["ref_station"]
        time.sleep(0.15)

    if not all_tide_hourly:
        print("  [!] TideBED not available"); return None

    ref_code = NAME_TO_CODE.get(ref_station_name)
    print(f"  ref_station={ref_station_name}({ref_code})")
    print(f"  TideBED hourly: {len(all_tide_hourly)}h")
    if transform_params:
        print(f"  ratio={transform_params['ratio']:.4f}, shift={transform_params['time_shift_min']:.1f}min")

    # ──────────── 2. 실측값 + KHOA 천문조 ────────────
    print("[2] 실측/천문조 수집...")
    target_actual = {}   # 실측 (정답)
    target_khoa_pred = {}  # B: KHOA tideObsPre

    for ds in dates:
        target_actual.update(fetch_khoa_obs_hourly(target_code, ds))
        target_khoa_pred.update(fetch_khoa_pred_hourly(target_code, ds))
        time.sleep(0.15)

    print(f"  실측: {len(target_actual)}h, KHOA천문조: {len(target_khoa_pred)}h")

    # ──────────── 3. ref 관측소 천문조 (변환 입력용) ────────────
    ref_khoa_pred = {}
    if ref_code and ref_code != target_code:
        print(f"[3] ref={ref_code} 천문조 수집...")
        for ds in dates:
            ref_khoa_pred.update(fetch_khoa_pred_hourly(ref_code, ds))
            time.sleep(0.15)
    elif ref_code == target_code:
        # self-ref: target의 KHOA천문조를 사용하되, TideBED obs_level도 가능
        ref_khoa_pred = dict(target_khoa_pred)
        print(f"[3] self-ref → target KHOA천문조 사용")
    else:
        print(f"[3] ref={ref_station_name} → 코드 매핑 실패")

    # ──────────── 4. 변환 (C: 내 방식) ────────────
    grid_my_transform = {}
    if transform_params and ref_khoa_pred:
        grid_my_transform = apply_transform(ref_khoa_pred, transform_params)
        print(f"[4] 내방식 변환: {len(grid_my_transform)}h")
    else:
        print("[4] 내방식 변환: 불가 (ref 데이터 없음)")

    # ──────────── 5. ConvLSTM AI 예측 (D, E) ────────────
    ai_direct = {}  # D: AI 직접 예측
    ai_transfer = {}  # E: AI + 변환

    if target_code in ALL_MODEL_STATIONS:
        print(f"[5] ConvLSTM 예측...")
        for ds in dates:
            pred = predict_convlstm(target_code, ds)
            if pred:
                ai_direct.update(pred)
        print(f"  D.직접예측: {len(ai_direct)}h")

        # E: AI로 ref 관측소 예측 → 변환
        if ref_code and ref_code in ALL_MODEL_STATIONS and transform_params:
            if ref_code == target_code:
                # self-ref: AI 예측을 변환하면 거의 동일
                ai_transfer = apply_transform(ai_direct, transform_params)
            else:
                ref_ai = {}
                for ds in dates:
                    pred = predict_convlstm(ref_code, ds)
                    if pred:
                        ref_ai.update(pred)
                if ref_ai:
                    ai_transfer = apply_transform(ref_ai, transform_params)
            print(f"  E.AI전달: {len(ai_transfer)}h")
        else:
            print(f"  E.AI전달: 불가 (ref 모델 없음)")
    else:
        print(f"[5] ConvLSTM: 미지원 ({target_code})")

    # ──────────── 6. 비교 ────────────
    print("[6] 비교...")

    # 공통 시간 찾기 (최소: A, B, 실측)
    base_times = set(all_tide_hourly.keys()) & set(target_actual.keys()) & set(target_khoa_pred.keys())
    if len(base_times) < 10:
        print(f"  [!] 공통 시간 부족: {len(base_times)}"); return None

    common = sorted(base_times)
    print(f"  공통 시간: {len(common)}h")

    actuals = np.array([target_actual[t] for t in common])
    actual_range = float(actuals.max() - actuals.min())

    def calc_metrics(pred_dict, times):
        valid = [t for t in times if t in pred_dict]
        if len(valid) < 10: return None
        p = np.array([pred_dict[t] for t in valid])
        a = np.array([target_actual[t] for t in valid])
        e = np.abs(p - a)
        ar = float(a.max() - a.min())
        return {
            "mae": round(float(e.mean()), 2),
            "rmse": round(float(np.sqrt((e**2).mean())), 2),
            "bias": round(float((p - a).mean()), 2),
            "nmae": round(float(e.mean() / ar * 100), 2) if ar > 0 else 0,
            "n": len(valid),
        }

    m_A = calc_metrics(all_tide_hourly, common)
    m_B = calc_metrics(target_khoa_pred, common)
    m_C = calc_metrics(grid_my_transform, common) if grid_my_transform else None
    m_D = calc_metrics(ai_direct, common) if ai_direct else None
    m_E = calc_metrics(ai_transfer, common) if ai_transfer else None

    # 출력
    print(f"\n  {'Method':<50s} {'MAE':>7s} {'RMSE':>7s} {'Bias':>7s} {'nMAE%':>7s} {'N':>4s}")
    print(f"  {'-'*80}")

    methods = [
        ("A. TideBED tide_level (KHOA 격자 천문조)", m_A),
        ("B. KHOA tideObsPre (관측소 천문조)", m_B),
        ("C. 내방식 변환 (ref천문조 → ratio변환)", m_C),
        ("D. ConvLSTM AI 직접 예측", m_D),
        ("E. AI + 변환 파이프라인", m_E),
    ]

    for name, m in methods:
        if m:
            print(f"  {name:<50s} {m['mae']:>7.2f} {m['rmse']:>7.2f} {m['bias']:>7.2f} {m['nmae']:>7.2f} {m['n']:>4d}")
        else:
            print(f"  {name:<50s} {'N/A':>7s} {'N/A':>7s} {'N/A':>7s} {'N/A':>7s} {'N/A':>4s}")

    print(f"\n  actual_range={actual_range:.0f}cm, ref={ref_station_name}({ref_code})")

    return {
        "target": target_code,
        "name": target_info["name_kr"],
        "range": actual_range,
        "ref": ref_station_name,
        "ref_code": ref_code,
        "self_ref": ref_code == target_code,
        "A": m_A, "B": m_B, "C": m_C, "D": m_D, "E": m_E,
    }


# ========================================================================
# 실행
# ========================================================================
def main():
    print("TideBED v8: 통합 비교 (API 값 그대로)")
    print(f"time: {datetime.now()}\n")

    # AI 모델 지원 + TideBED 가능한 관측소 위주
    # (다양한 해역: 서해, 남해, 동해)
    test_stations = [
        # 서해
        "DT_0001",  # 인천
        "DT_0002",  # 평택
        "DT_0017",  # 대산
        "DT_0043",  # 영흥도
        "DT_0044",  # 영종대교
        "DT_0065",  # 덕적도
        "DT_0050",  # 태안
        "DT_0018",  # 군산
        "DT_0024",  # 장항
        "DT_0037",  # 어청도
        # 남해
        "DT_0007",  # 목포
        "DT_0016",  # 여수
        "DT_0049",  # 광양
        "DT_0031",  # 거문도
        "DT_0021",  # 추자도
        "DT_0004",  # 제주
        "DT_0005",  # 부산
        # 동해
        "DT_0020",  # 울산
        "DT_0012",  # 속초
        "DT_0091",  # 포항
    ]

    results = []
    for code in test_stations:
        if code not in TIDE_STATION_INFO:
            print(f"\n[SKIP] {code} not in TIDE_STATION_INFO")
            continue
        try:
            r = validate_station(code, days=3)
            if r:
                results.append(r)
        except Exception as e:
            print(f"\n[ERROR] {code}: {e}")
        time.sleep(0.3)

    # ──────────── SUMMARY ────────────
    print(f"\n\n{'='*70}")
    print("SUMMARY: 통합 비교")
    print(f"{'='*70}\n")

    header = f"  {'target':>8s} {'range':>6s}  {'A.TBed':>7s} {'B.KHOA':>7s} {'C.내변환':>7s} {'D.AI직접':>7s} {'E.AI전달':>7s}  {'best':>8s}"
    print(header)
    print(f"  {'-'*85}")

    totals = {"A": [], "B": [], "C": [], "D": [], "E": []}

    for r in results:
        vals = {}
        for key in ["A", "B", "C", "D", "E"]:
            if r[key]:
                vals[key] = r[key]["mae"]
                totals[key].append(r[key]["mae"])

        # best 찾기
        if vals:
            best_key = min(vals, key=vals.get)
            best_label = {"A": "TideBED", "B": "KHOA", "C": "내변환", "D": "AI직접", "E": "AI전달"}[best_key]
        else:
            best_label = "?"

        def fmt(key):
            return f"{vals[key]:>7.1f}" if key in vals else f"{'N/A':>7s}"

        ref_mark = "★" if r["self_ref"] else ""
        print(f"  {r['name']:>8s} {r['range']:>5.0f}cm  {fmt('A')} {fmt('B')} {fmt('C')} {fmt('D')} {fmt('E')}  {best_label:>8s} {ref_mark}")

    print(f"  {'-'*85}")

    avg_line = f"  {'AVG':>8s} {'':>6s} "
    for key in ["A", "B", "C", "D", "E"]:
        if totals[key]:
            avg_line += f" {np.mean(totals[key]):>7.1f}"
        else:
            avg_line += f" {'N/A':>7s}"
    print(avg_line)

    # 통계
    print(f"\n  관측소 수: {len(results)}")
    for key, label in [("A","TideBED"), ("B","KHOA"), ("C","내변환"), ("D","AI직접"), ("E","AI전달")]:
        if totals[key]:
            print(f"  {label}: avg={np.mean(totals[key]):.1f}cm, min={min(totals[key]):.1f}cm, max={max(totals[key]):.1f}cm ({len(totals[key])}개)")

    # best 카운트
    print(f"\n  최적 방식 카운트:")
    best_counts = {"A": 0, "B": 0, "C": 0, "D": 0, "E": 0}
    for r in results:
        vals = {}
        for key in ["A", "B", "C", "D", "E"]:
            if r[key]: vals[key] = r[key]["mae"]
        if vals:
            best = min(vals, key=vals.get)
            best_counts[best] += 1
    for key, label in [("A","TideBED"), ("B","KHOA"), ("C","내변환"), ("D","AI직접"), ("E","AI전달")]:
        print(f"    {label}: {best_counts[key]}회")

    # 저장
    save_path = os.path.join(os.path.dirname(__file__), "tidebed_validation_v8_results.json")
    with open(save_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2, default=str)
    print(f"\nSaved: {save_path}")


if __name__ == "__main__":
    main()
