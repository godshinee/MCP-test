"""
OceanDB - SQLite Database Manager for Ocean Observation Data
=============================================================
파고/조위 관측 및 예측 데이터를 영구 저장하는 SQLite DB 매니저.

테이블:
  - wave_observations: 파고 관측 데이터
  - tide_observations: 조위 관측 데이터
  - wave_predictions: 파고 예측 결과
  - tide_predictions: 조위 예측 결과
  - collection_log: 자동 수집 이력
"""

import logging
import os
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "ocean_data.db"


class OceanDB:
    """SQLite 기반 해양 관측/예측 데이터 저장소."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = str(db_path or DB_PATH)
        self._write_lock = threading.Lock()
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        """스레드별 커넥션 생성 (WAL 모드)."""
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        """스키마 초기화."""
        conn = self._get_conn()
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS wave_observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    station_id TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    wave_height REAL,
                    wave_max REAL,
                    wind_speed REAL,
                    wind_dir REAL,
                    wave_period REAL,
                    water_temp REAL,
                    wind_u REAL,
                    wind_v REAL,
                    created_at TEXT DEFAULT (datetime('now', 'localtime')),
                    UNIQUE(station_id, observed_at)
                );

                CREATE TABLE IF NOT EXISTS tide_observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    obs_code TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    tide_level REAL,
                    khoa_pred REAL,
                    created_at TEXT DEFAULT (datetime('now', 'localtime')),
                    UNIQUE(obs_code, observed_at)
                );

                CREATE TABLE IF NOT EXISTS wave_predictions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    station_id TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    horizon TEXT NOT NULL,
                    predicted_at TEXT NOT NULL,
                    target_time TEXT NOT NULL,
                    predicted_value REAL,
                    actual_value REAL,
                    created_at TEXT DEFAULT (datetime('now', 'localtime'))
                );

                CREATE TABLE IF NOT EXISTS tide_predictions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    obs_code TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    predicted_at TEXT NOT NULL,
                    target_time TEXT NOT NULL,
                    predicted_value REAL,
                    actual_value REAL,
                    created_at TEXT DEFAULT (datetime('now', 'localtime'))
                );

                CREATE TABLE IF NOT EXISTS collection_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_type TEXT NOT NULL,
                    station_id TEXT,
                    status TEXT NOT NULL,
                    records_count INTEGER DEFAULT 0,
                    error_message TEXT,
                    duration_sec REAL,
                    created_at TEXT DEFAULT (datetime('now', 'localtime'))
                );

                CREATE INDEX IF NOT EXISTS idx_wave_obs_station_time
                    ON wave_observations(station_id, observed_at);
                CREATE INDEX IF NOT EXISTS idx_tide_obs_code_time
                    ON tide_observations(obs_code, observed_at);
                CREATE INDEX IF NOT EXISTS idx_wave_pred_station
                    ON wave_predictions(station_id, target_time);
                CREATE INDEX IF NOT EXISTS idx_tide_pred_code
                    ON tide_predictions(obs_code, target_time);
                CREATE INDEX IF NOT EXISTS idx_collection_log_type
                    ON collection_log(job_type, created_at);
            """)
            conn.commit()
            logger.info("DB 초기화 완료: %s", self.db_path)
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Wave Observations
    # ------------------------------------------------------------------

    def insert_wave_observations(self, station_id: str, df: pd.DataFrame) -> int:
        """파고 관측 데이터를 DB에 삽입. 중복은 무시.

        Args:
            station_id: 관측소 ID
            df: DataFrame with columns including 일시, 유의파고(m), etc.

        Returns:
            삽입된 행 수
        """
        if df.empty:
            return 0

        rows = []
        for _, row in df.iterrows():
            observed_at = str(row.get("일시", ""))
            rows.append((
                station_id,
                observed_at,
                _safe_float(row.get("유의파고(m)")),
                _safe_float(row.get("최대파고(m)")),
                _safe_float(row.get("풍속(m/s)")),
                _safe_float(row.get("풍향(deg)")),
                _safe_float(row.get("파주기(sec)")),
                _safe_float(row.get("수온(°C)")),
                _safe_float(row.get("wind_u")),
                _safe_float(row.get("wind_v")),
            ))

        inserted = 0
        with self._write_lock:
            conn = self._get_conn()
            try:
                cursor = conn.executemany(
                    """INSERT OR IGNORE INTO wave_observations
                       (station_id, observed_at, wave_height, wave_max,
                        wind_speed, wind_dir, wave_period, water_temp, wind_u, wind_v)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    rows,
                )
                inserted = cursor.rowcount
                conn.commit()
            finally:
                conn.close()
        return inserted

    def get_wave_observations(
        self, station_id: str, start: str, end: str
    ) -> pd.DataFrame:
        """DB에서 파고 관측 데이터 조회.

        Args:
            station_id: 관측소 ID
            start: 시작 시각 (ISO format)
            end: 종료 시각 (ISO format)

        Returns:
            DataFrame with standard column names
        """
        conn = self._get_conn()
        try:
            query = """
                SELECT observed_at as '일시',
                       wave_height as '유의파고(m)',
                       wave_max as '최대파고(m)',
                       wind_speed as '풍속(m/s)',
                       wind_dir as '풍향(deg)',
                       wave_period as '파주기(sec)',
                       water_temp as '수온(°C)',
                       wind_u, wind_v
                FROM wave_observations
                WHERE station_id = ? AND observed_at >= ? AND observed_at <= ?
                ORDER BY observed_at
            """
            df = pd.read_sql_query(query, conn, params=(station_id, start, end))
            if not df.empty:
                df["일시"] = pd.to_datetime(df["일시"])
            return df
        finally:
            conn.close()

    def get_wave_obs_coverage(
        self, station_id: str, start: str, end: str
    ) -> float:
        """DB에 저장된 파고 데이터의 시간 커버리지 비율 (0.0 ~ 1.0).

        Args:
            station_id: 관측소 ID
            start: 시작 시각 (ISO format)
            end: 종료 시각 (ISO format)

        Returns:
            커버리지 비율
        """
        conn = self._get_conn()
        try:
            row = conn.execute(
                """SELECT COUNT(*) as cnt FROM wave_observations
                   WHERE station_id = ? AND observed_at >= ? AND observed_at <= ?""",
                (station_id, start, end),
            ).fetchone()
            db_count = row["cnt"] if row else 0

            # 시간당 1개 기준 기대값 계산
            try:
                dt_start = pd.Timestamp(start)
                dt_end = pd.Timestamp(end)
                expected = max(1, int((dt_end - dt_start).total_seconds() / 3600))
            except Exception:
                expected = 1

            return min(1.0, db_count / expected)
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Tide Observations
    # ------------------------------------------------------------------

    def insert_tide_observations(self, obs_code: str, df: pd.DataFrame) -> int:
        """조위 관측 데이터를 DB에 삽입. 중복은 무시.

        Args:
            obs_code: 관측소 코드
            df: DataFrame with columns 일시, 실측조위, KHOA예측

        Returns:
            삽입된 행 수
        """
        if df.empty:
            return 0

        rows = []
        for _, row in df.iterrows():
            observed_at = str(row.get("일시", ""))
            rows.append((
                obs_code,
                observed_at,
                _safe_float(row.get("실측조위")),
                _safe_float(row.get("KHOA예측")),
            ))

        inserted = 0
        with self._write_lock:
            conn = self._get_conn()
            try:
                cursor = conn.executemany(
                    """INSERT OR IGNORE INTO tide_observations
                       (obs_code, observed_at, tide_level, khoa_pred)
                       VALUES (?, ?, ?, ?)""",
                    rows,
                )
                inserted = cursor.rowcount
                conn.commit()
            finally:
                conn.close()
        return inserted

    def get_tide_observations(
        self, obs_code: str, start: str, end: str
    ) -> pd.DataFrame:
        """DB에서 조위 관측 데이터 조회.

        Args:
            obs_code: 관측소 코드
            start: 시작 시각 (ISO format)
            end: 종료 시각 (ISO format)

        Returns:
            DataFrame with columns: 일시, 실측조위, KHOA예측
        """
        conn = self._get_conn()
        try:
            query = """
                SELECT observed_at as '일시',
                       tide_level as '실측조위',
                       khoa_pred as 'KHOA예측'
                FROM tide_observations
                WHERE obs_code = ? AND observed_at >= ? AND observed_at <= ?
                ORDER BY observed_at
            """
            df = pd.read_sql_query(query, conn, params=(obs_code, start, end))
            if not df.empty:
                df["일시"] = pd.to_datetime(df["일시"])
            return df
        finally:
            conn.close()

    def get_tide_obs_coverage(
        self, obs_code: str, start: str, end: str
    ) -> float:
        """DB에 저장된 조위 데이터의 시간 커버리지 비율."""
        conn = self._get_conn()
        try:
            row = conn.execute(
                """SELECT COUNT(*) as cnt FROM tide_observations
                   WHERE obs_code = ? AND observed_at >= ? AND observed_at <= ?""",
                (obs_code, start, end),
            ).fetchone()
            db_count = row["cnt"] if row else 0

            try:
                dt_start = pd.Timestamp(start)
                dt_end = pd.Timestamp(end)
                expected = max(1, int((dt_end - dt_start).total_seconds() / 3600))
            except Exception:
                expected = 1

            return min(1.0, db_count / expected)
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Wave Predictions
    # ------------------------------------------------------------------

    def insert_wave_predictions(self, records: list[dict]) -> int:
        """파고 예측 결과를 DB에 저장.

        Args:
            records: list of dict with keys:
                station_id, model_name, horizon, predicted_at, target_time, predicted_value

        Returns:
            삽입된 행 수
        """
        if not records:
            return 0

        rows = [(
            r["station_id"], r["model_name"], r["horizon"],
            r["predicted_at"], r["target_time"], r["predicted_value"],
            r.get("actual_value"),
        ) for r in records]

        with self._write_lock:
            conn = self._get_conn()
            try:
                cursor = conn.executemany(
                    """INSERT INTO wave_predictions
                       (station_id, model_name, horizon, predicted_at, target_time,
                        predicted_value, actual_value)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    rows,
                )
                conn.commit()
                return cursor.rowcount
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Tide Predictions
    # ------------------------------------------------------------------

    def insert_tide_predictions(self, records: list[dict]) -> int:
        """조위 예측 결과를 DB에 저장.

        Args:
            records: list of dict with keys:
                obs_code, model_name, predicted_at, target_time, predicted_value

        Returns:
            삽입된 행 수
        """
        if not records:
            return 0

        rows = [(
            r["obs_code"], r["model_name"],
            r["predicted_at"], r["target_time"], r["predicted_value"],
            r.get("actual_value"),
        ) for r in records]

        with self._write_lock:
            conn = self._get_conn()
            try:
                cursor = conn.executemany(
                    """INSERT INTO tide_predictions
                       (obs_code, model_name, predicted_at, target_time,
                        predicted_value, actual_value)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    rows,
                )
                conn.commit()
                return cursor.rowcount
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Collection Log
    # ------------------------------------------------------------------

    def log_collection(
        self,
        job_type: str,
        station_id: str,
        status: str,
        records_count: int = 0,
        error_message: str = "",
        duration_sec: float = 0.0,
    ):
        """수집 작업 이력을 기록."""
        with self._write_lock:
            conn = self._get_conn()
            try:
                conn.execute(
                    """INSERT INTO collection_log
                       (job_type, station_id, status, records_count, error_message, duration_sec)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (job_type, station_id, status, records_count, error_message, duration_sec),
                )
                conn.commit()
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Backfill: 예측 테이블의 actual_value 채우기
    # ------------------------------------------------------------------

    def backfill_wave_actuals(self) -> int:
        """wave_predictions에서 actual_value가 NULL인 행의 실측값을 채움."""
        with self._write_lock:
            conn = self._get_conn()
            try:
                cursor = conn.execute("""
                    UPDATE wave_predictions
                    SET actual_value = (
                        SELECT wo.wave_height
                        FROM wave_observations wo
                        WHERE wo.station_id = wave_predictions.station_id
                          AND wo.observed_at = wave_predictions.target_time
                    )
                    WHERE actual_value IS NULL
                      AND EXISTS (
                        SELECT 1 FROM wave_observations wo
                        WHERE wo.station_id = wave_predictions.station_id
                          AND wo.observed_at = wave_predictions.target_time
                      )
                """)
                conn.commit()
                return cursor.rowcount
            finally:
                conn.close()

    def backfill_tide_actuals(self) -> int:
        """tide_predictions에서 actual_value가 NULL인 행의 실측값을 채움."""
        with self._write_lock:
            conn = self._get_conn()
            try:
                cursor = conn.execute("""
                    UPDATE tide_predictions
                    SET actual_value = (
                        SELECT t.tide_level
                        FROM tide_observations t
                        WHERE t.obs_code = tide_predictions.obs_code
                          AND t.observed_at = tide_predictions.target_time
                    )
                    WHERE actual_value IS NULL
                      AND EXISTS (
                        SELECT 1 FROM tide_observations t
                        WHERE t.obs_code = tide_predictions.obs_code
                          AND t.observed_at = tide_predictions.target_time
                      )
                """)
                conn.commit()
                return cursor.rowcount
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Prediction History Query
    # ------------------------------------------------------------------

    def get_prediction_history(
        self,
        station_id: str,
        data_type: str = "wave",
        last_days: int = 7,
    ) -> list[dict]:
        """예측 vs 실측 비교 이력을 조회.

        Args:
            station_id: 관측소 ID 또는 obs_code
            data_type: "wave" 또는 "tide"
            last_days: 최근 N일

        Returns:
            list of dict with prediction details
        """
        conn = self._get_conn()
        try:
            cutoff = (datetime.now() - timedelta(days=last_days)).isoformat()

            if data_type == "wave":
                query = """
                    SELECT station_id, model_name, horizon, predicted_at,
                           target_time, predicted_value, actual_value
                    FROM wave_predictions
                    WHERE station_id = ? AND predicted_at >= ?
                    ORDER BY predicted_at, target_time
                """
                rows = conn.execute(query, (station_id, cutoff)).fetchall()
            else:
                query = """
                    SELECT obs_code, model_name, predicted_at,
                           target_time, predicted_value, actual_value
                    FROM tide_predictions
                    WHERE obs_code = ? AND predicted_at >= ?
                    ORDER BY predicted_at, target_time
                """
                rows = conn.execute(query, (station_id, cutoff)).fetchall()

            return [dict(r) for r in rows]
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Status & Stats
    # ------------------------------------------------------------------

    def get_db_status(self) -> dict:
        """DB 전반 상태 정보를 반환."""
        conn = self._get_conn()
        try:
            status = {}

            # 파일 크기
            try:
                status["file_size_mb"] = round(os.path.getsize(self.db_path) / (1024 * 1024), 2)
            except OSError:
                status["file_size_mb"] = 0

            # 테이블별 행 수
            for table in ["wave_observations", "tide_observations",
                          "wave_predictions", "tide_predictions", "collection_log"]:
                row = conn.execute(f"SELECT COUNT(*) as cnt FROM {table}").fetchone()
                status[f"{table}_count"] = row["cnt"] if row else 0

            # 최근 수집 이력
            row = conn.execute(
                """SELECT job_type, status, records_count, created_at
                   FROM collection_log ORDER BY id DESC LIMIT 1"""
            ).fetchone()
            if row:
                status["last_collection"] = {
                    "job_type": row["job_type"],
                    "status": row["status"],
                    "records": row["records_count"],
                    "time": row["created_at"],
                }

            # 파고 관측소별 최신 데이터 시각
            wave_latest = {}
            for r in conn.execute(
                "SELECT station_id, MAX(observed_at) as latest FROM wave_observations GROUP BY station_id"
            ).fetchall():
                wave_latest[r["station_id"]] = r["latest"]
            status["wave_latest"] = wave_latest

            # 조위 관측소별 최신 데이터 시각
            tide_latest = {}
            for r in conn.execute(
                "SELECT obs_code, MAX(observed_at) as latest FROM tide_observations GROUP BY obs_code"
            ).fetchall():
                tide_latest[r["obs_code"]] = r["latest"]
            status["tide_latest"] = tide_latest

            return status
        finally:
            conn.close()

    def get_summary_stats(self) -> dict:
        """데이터 요약 통계를 반환."""
        conn = self._get_conn()
        try:
            stats = {}

            # 파고 관측 통계
            row = conn.execute("""
                SELECT COUNT(*) as total,
                       COUNT(DISTINCT station_id) as stations,
                       MIN(observed_at) as earliest,
                       MAX(observed_at) as latest
                FROM wave_observations
            """).fetchone()
            stats["wave_observations"] = dict(row) if row else {}

            # 조위 관측 통계
            row = conn.execute("""
                SELECT COUNT(*) as total,
                       COUNT(DISTINCT obs_code) as stations,
                       MIN(observed_at) as earliest,
                       MAX(observed_at) as latest
                FROM tide_observations
            """).fetchone()
            stats["tide_observations"] = dict(row) if row else {}

            # 예측 통계
            row = conn.execute(
                "SELECT COUNT(*) as total FROM wave_predictions WHERE actual_value IS NOT NULL"
            ).fetchone()
            stats["wave_predictions_with_actual"] = row["total"] if row else 0

            row = conn.execute(
                "SELECT COUNT(*) as total FROM tide_predictions WHERE actual_value IS NOT NULL"
            ).fetchone()
            stats["tide_predictions_with_actual"] = row["total"] if row else 0

            return stats
        finally:
            conn.close()


    def list_wave_stations(self) -> list[dict]:
        """DB에 저장된 파고 관측소 목록과 데이터 범위를 반환."""
        conn = self._get_conn()
        try:
            rows = conn.execute("""
                SELECT station_id,
                       COUNT(*) as cnt,
                       MIN(observed_at) as earliest,
                       MAX(observed_at) as latest
                FROM wave_observations
                GROUP BY station_id
                ORDER BY station_id
            """).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def list_tide_stations(self) -> list[dict]:
        """DB에 저장된 조위 관측소 목록과 데이터 범위를 반환."""
        conn = self._get_conn()
        try:
            rows = conn.execute("""
                SELECT obs_code,
                       COUNT(*) as cnt,
                       MIN(observed_at) as earliest,
                       MAX(observed_at) as latest
                FROM tide_observations
                GROUP BY obs_code
                ORDER BY obs_code
            """).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def _safe_float(val) -> Optional[float]:
    """값을 안전하게 float로 변환. 실패 시 None."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None
