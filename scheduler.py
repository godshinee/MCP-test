"""
APScheduler - 해양 데이터 자동 수집/예측 스케줄러
===================================================
BackgroundScheduler를 사용하여 파고/조위 관측 데이터를 주기적으로 수집하고
예측 모델을 자동 실행.

Job 목록:
  - wave_obs_collection (1시간): KMA API 파고 관측 수집
  - tide_obs_collection (1시간): KHOA API 조위 관측 수집
  - wave_prediction (3시간): LSTM-Transformer 파고 예측
  - tide_prediction (6시간): ConvLSTM 조위 예측
  - backfill_actuals (2시간): 예측 테이블 actual_value 갱신

사용법:
  MCP 서버의 __main__ 블록에서만 start_scheduler()를 호출.
  Streamlit import 시에는 시작하지 않음.
"""

import logging
import time as _time
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 전역 스케줄러 인스턴스
# ---------------------------------------------------------------------------
_scheduler: BackgroundScheduler | None = None


def get_scheduler() -> BackgroundScheduler | None:
    """현재 스케줄러 인스턴스 반환."""
    return _scheduler


# ---------------------------------------------------------------------------
# Job 함수들
# ---------------------------------------------------------------------------

def _job_wave_obs_collection():
    """파고 관측 데이터 수집 (3개 관측소)."""
    from mcp_server import STATION_INFO, _get_kma_client, KMA_API_KEY
    from db_manager import OceanDB

    if not KMA_API_KEY:
        logger.warning("[wave_obs] KMA_API_KEY 미설정, 건너뜀")
        return

    db = OceanDB()
    client = _get_kma_client()

    for station_id in STATION_INFO:
        t0 = _time.time()
        try:
            df = client.fetch_wave_data(station_id, hours=3)
            if df.empty:
                db.log_collection("wave_obs", station_id, "empty", 0, "", _time.time() - t0)
                continue
            inserted = db.insert_wave_observations(station_id, df)
            db.log_collection("wave_obs", station_id, "success", inserted, "", _time.time() - t0)
            logger.info("[wave_obs] %s: %d건 저장", station_id, inserted)
        except Exception as exc:
            db.log_collection("wave_obs", station_id, "error", 0, str(exc), _time.time() - t0)
            logger.error("[wave_obs] %s 실패: %s", station_id, exc)


def _job_tide_obs_collection():
    """조위 관측 데이터 수집 (전체 관측소)."""
    from mcp_server import TIDE_STATION_INFO, _get_khoa_client
    from db_manager import OceanDB

    db = OceanDB()
    client = _get_khoa_client()
    today = datetime.now().strftime("%Y%m%d")

    for obs_code in TIDE_STATION_INFO:
        t0 = _time.time()
        try:
            df = client.fetch_tide_data(obs_code, today, days=1)
            if df.empty:
                db.log_collection("tide_obs", obs_code, "empty", 0, "", _time.time() - t0)
                continue
            inserted = db.insert_tide_observations(obs_code, df)
            db.log_collection("tide_obs", obs_code, "success", inserted, "", _time.time() - t0)
            logger.info("[tide_obs] %s: %d건 저장", obs_code, inserted)
        except Exception as exc:
            db.log_collection("tide_obs", obs_code, "error", 0, str(exc), _time.time() - t0)
            logger.error("[tide_obs] %s 실패: %s", obs_code, exc)


def _job_wave_prediction():
    """LSTM-Transformer 파고 예측 실행 (3개 관측소)."""
    from mcp_server import STATION_INFO, _get_kma_client, _get_lstm_transformer, KMA_API_KEY
    from db_manager import OceanDB
    import torch
    import numpy as np

    if not KMA_API_KEY:
        logger.warning("[wave_pred] KMA_API_KEY 미설정, 건너뜀")
        return

    db = OceanDB()

    try:
        cache = _get_lstm_transformer()
    except Exception as exc:
        logger.error("[wave_pred] 모델 로드 실패: %s", exc)
        return

    model = cache["model"]
    scaler_X = cache["scaler_X"]
    scaler_y = cache["scaler_y"]
    device = cache["device"]
    client = _get_kma_client()

    for station_id in STATION_INFO:
        t0 = _time.time()
        try:
            df = client.fetch_wave_data(station_id, hours=48)
            if df.empty or len(df) < 48:
                db.log_collection("wave_pred", station_id, "insufficient_data", 0, "", _time.time() - t0)
                continue

            feature_cols = ["significant_wave_height", "wind_u", "wind_v"]
            df_feat = df[feature_cols].copy()
            df_feat = df_feat.interpolate(method="linear", limit_direction="both").dropna()

            if len(df_feat) < 48:
                continue

            seq = df_feat.tail(48).values
            seq_scaled = scaler_X.transform(seq.reshape(-1, 3)).reshape(1, 48, 3)

            with torch.no_grad():
                input_tensor = torch.FloatTensor(seq_scaled).to(device)
                outputs = model(input_tensor)

            last_obs_time = df["일시"].iloc[-1]
            predicted_at = str(last_obs_time)
            records = []

            for horizon_key in ["6h", "12h", "24h"]:
                raw = outputs[horizon_key].cpu().numpy().flatten()
                pred = scaler_y.inverse_transform(raw.reshape(-1, 1)).flatten()
                pred = np.clip(pred, 0, None)

                for i, val in enumerate(pred):
                    target_time = str(last_obs_time + timedelta(hours=i + 1))
                    records.append({
                        "station_id": station_id,
                        "model_name": "LSTM-Transformer",
                        "horizon": horizon_key,
                        "predicted_at": predicted_at,
                        "target_time": target_time,
                        "predicted_value": round(float(val), 3),
                    })

            inserted = db.insert_wave_predictions(records)
            db.log_collection("wave_pred", station_id, "success", inserted, "", _time.time() - t0)
            logger.info("[wave_pred] %s: %d건 저장", station_id, inserted)

        except Exception as exc:
            db.log_collection("wave_pred", station_id, "error", 0, str(exc), _time.time() - t0)
            logger.error("[wave_pred] %s 실패: %s", station_id, exc)


def _job_tide_prediction():
    """ConvLSTM 조위 예측 실행 (그룹별 대표 1개).

    그룹별 대표 관측소:
      1=속초(DT_0012), 2=부산(DT_0005), 3=제주(DT_0004),
      4=군산(DT_0018), 5=인천(DT_0001)
    """
    from mcp_server import TIDE_STATION_INFO, _get_khoa_client, _get_tide_model
    from db_manager import OceanDB
    import torch
    import numpy as np

    REPRESENTATIVE = {
        1: "DT_0012",  # 속초
        2: "DT_0005",  # 부산
        3: "DT_0004",  # 제주
        4: "DT_0018",  # 군산
        5: "DT_0001",  # 인천
    }

    db = OceanDB()
    client = _get_khoa_client()
    M2_PERIOD = 12.42

    for group, obs_code in REPRESENTATIVE.items():
        t0 = _time.time()
        try:
            cache = _get_tide_model(group)
            model_obj = cache["model"]
            scaler = cache["scaler"]
            device = cache["device"]

            # 최근 2일 데이터 수집
            fetch_start = (datetime.now() - timedelta(days=2)).strftime("%Y%m%d")
            df = client.fetch_tide_data(obs_code, fetch_start, days=3)

            if df.empty or len(df) < 24:
                db.log_collection("tide_pred", obs_code, "insufficient_data", 0, "", _time.time() - t0)
                continue

            input_size = cache.get("input_size", 3)

            if input_size == 1:
                # Group 1: 조위만 사용
                feature_data = df[["실측조위"]].values
            else:
                # Groups 2-5: 조위 + sin/cos M2 주기
                df["hour"] = df["일시"].dt.hour
                df["sin_hour"] = np.sin(2 * np.pi * df["hour"] / M2_PERIOD)
                df["cos_hour"] = np.cos(2 * np.pi * df["hour"] / M2_PERIOD)
                feature_data = df[["실측조위", "sin_hour", "cos_hour"]].values

            feature_scaled = scaler.transform(feature_data)

            # 마지막 24시간 입력
            input_seq = feature_scaled[-24:]
            X = torch.tensor(input_seq, dtype=torch.float32).unsqueeze(0).to(device)

            with torch.no_grad():
                y_scaled = model_obj(X).cpu().numpy().flatten()

            if input_size == 1:
                pred_values = scaler.inverse_transform(y_scaled.reshape(-1, 1)).flatten()
            else:
                dummy = np.zeros(24)
                pred_features = np.column_stack([y_scaled, dummy, dummy])
                pred_values = scaler.inverse_transform(pred_features)[:, 0]

            last_time = df["일시"].iloc[-1]
            predicted_at = str(last_time)
            records = []

            for i in range(24):
                target_time = str(last_time + timedelta(hours=i + 1))
                records.append({
                    "obs_code": obs_code,
                    "model_name": f"ConvLSTM-Group{group}",
                    "predicted_at": predicted_at,
                    "target_time": target_time,
                    "predicted_value": round(float(pred_values[i]), 1),
                })

            inserted = db.insert_tide_predictions(records)
            db.log_collection("tide_pred", obs_code, "success", inserted, "", _time.time() - t0)
            logger.info("[tide_pred] %s (group %d): %d건 저장", obs_code, group, inserted)

        except Exception as exc:
            db.log_collection("tide_pred", obs_code, "error", 0, str(exc), _time.time() - t0)
            logger.error("[tide_pred] %s 실패: %s", obs_code, exc)


def _job_backfill_actuals():
    """예측 테이블의 actual_value를 관측 데이터로 채움."""
    from db_manager import OceanDB

    db = OceanDB()
    try:
        wave_count = db.backfill_wave_actuals()
        tide_count = db.backfill_tide_actuals()
        logger.info("[backfill] wave: %d건, tide: %d건 갱신", wave_count, tide_count)
        db.log_collection("backfill", "all", "success", wave_count + tide_count)
    except Exception as exc:
        logger.error("[backfill] 실패: %s", exc)
        db.log_collection("backfill", "all", "error", 0, str(exc))


# ---------------------------------------------------------------------------
# 스케줄러 시작/중지
# ---------------------------------------------------------------------------

def start_scheduler() -> BackgroundScheduler:
    """APScheduler를 시작하고 모든 Job을 등록."""
    global _scheduler

    if _scheduler is not None and _scheduler.running:
        logger.info("스케줄러가 이미 실행 중입니다.")
        return _scheduler

    _scheduler = BackgroundScheduler(
        job_defaults={
            "coalesce": True,
            "max_instances": 1,
            "misfire_grace_time": 300,
        }
    )

    # 파고 관측 수집: 1시간마다
    _scheduler.add_job(
        _job_wave_obs_collection,
        "interval", hours=1,
        id="wave_obs_collection",
        name="파고 관측 수집",
    )

    # 조위 관측 수집: 1시간마다
    _scheduler.add_job(
        _job_tide_obs_collection,
        "interval", hours=1,
        id="tide_obs_collection",
        name="조위 관측 수집",
    )

    # 파고 예측: 3시간마다
    _scheduler.add_job(
        _job_wave_prediction,
        "interval", hours=3,
        id="wave_prediction",
        name="파고 예측",
    )

    # 조위 예측: 6시간마다
    _scheduler.add_job(
        _job_tide_prediction,
        "interval", hours=6,
        id="tide_prediction",
        name="조위 예측",
    )

    # 실측값 갱신: 2시간마다
    _scheduler.add_job(
        _job_backfill_actuals,
        "interval", hours=2,
        id="backfill_actuals",
        name="실측값 갱신",
    )

    _scheduler.start()
    logger.info("스케줄러 시작됨 (5개 Job 등록)")

    # 시작 직후 관측 수집을 1회 트리거 (초기 데이터 확보)
    _scheduler.get_job("wave_obs_collection").modify(next_run_time=datetime.now())
    _scheduler.get_job("tide_obs_collection").modify(next_run_time=datetime.now())

    return _scheduler


def stop_scheduler():
    """스케줄러 중지."""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("스케줄러 중지됨")
    _scheduler = None


def get_scheduler_status() -> dict:
    """스케줄러 상태를 dict로 반환."""
    if _scheduler is None:
        return {"running": False, "jobs": []}

    jobs = []
    for job in _scheduler.get_jobs():
        jobs.append({
            "id": job.id,
            "name": job.name,
            "next_run": str(job.next_run_time) if job.next_run_time else None,
            "trigger": str(job.trigger),
        })

    return {
        "running": _scheduler.running,
        "jobs": jobs,
    }
