"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import MetricCard, { type GradeLevel } from "./MetricCard";
import StationSelect from "./StationSelect";
import OceanChart from "./OceanChart";
import type { ErrorBand, VRect, Trace } from "./OceanChart";
import { TIDE_STATIONS, TIDE_REGIONS, MODEL_TIDE_STATIONS } from "@/lib/stations";
import { fillNearestNeighbor, movingAverage } from "@/lib/interpolate";
import type { TideDataPoint, TidePredictionResponse } from "@/lib/types";

// --- Accuracy helpers ---
/** MAPE: Mean Absolute Percentage Error (표준 MAPE: 각 실측값 대비 오차 비율) */
function calcMape(
  pairs: { actual: number; pred: number }[],
): number | null {
  if (pairs.length === 0) return null;
  // |actual| > 1인 값만 사용 (0 근처 값 제외하여 발산 방지)
  const valid = pairs.filter((p) => Math.abs(p.actual) > 1);
  if (valid.length === 0) return null;
  const sumPctErr = valid.reduce(
    (acc, p) => acc + Math.abs(p.pred - p.actual) / Math.abs(p.actual),
    0,
  );
  return (sumPctErr / valid.length) * 100;
}

/** Grade tide MAE (cm) based on region characteristics */
function tideMaeGrade(mae: number, group: number): GradeLevel {
  // Group 1(동해): range ~100cm, Group 5(서해북부): range ~1000cm
  const thresholds: Record<number, [number, number, number]> = {
    1: [3, 7, 15],      // excellent/good/fair
    2: [10, 25, 50],
    3: [15, 35, 70],
    4: [20, 50, 100],
    5: [25, 60, 120],
  };
  const [exc, good, fair] = thresholds[group] ?? [15, 35, 70];
  if (mae <= exc) return "excellent";
  if (mae <= good) return "good";
  if (mae <= fair) return "fair";
  return "poor";
}

/** Grade tide MAPE (%) */
function mapeGrade(mape: number): GradeLevel {
  if (mape <= 3) return "excellent";
  if (mape <= 7) return "good";
  if (mape <= 15) return "fair";
  return "poor";
}

// Date helpers
function todayKST(): string {
  const d = new Date();
  d.setHours(d.getHours() + 9);
  return d.toISOString().slice(0, 10);
}
function nowKSTString(): string {
  const d = new Date();
  d.setHours(d.getHours() + 9);
  // "YYYY-MM-DD HH:mm" 형식 (API 데이터와 비교용)
  return d.toISOString().slice(0, 16).replace("T", " ");
}
function daysAgoKST(n: number): string {
  const d = new Date();
  d.setHours(d.getHours() + 9);
  d.setDate(d.getDate() - n);
  return d.toISOString().slice(0, 10);
}

interface AiHistoryPoint {
  datetime: string;
  ai_prediction: number;
  actual?: number;
}

export default function TideTab({ initialStationId }: { initialStationId?: string } = {}) {
  const [stationId, setStationId] = useState(initialStationId ?? "DT_0001");

  // Prediction (24h forecast - always current)
  const [prediction, setPrediction] = useState<TidePredictionResponse | null>(null);
  const [predLoading, setPredLoading] = useState(false);

  // Forecast 전용: 1분단위 실측 데이터 (하단 기간 설정과 무관)
  const [forecastObs, setForecastObs] = useState<TideDataPoint[]>([]);
  const [forecastDays, setForecastDays] = useState(2);

  // Historical comparison data
  const [data, setData] = useState<TideDataPoint[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dataSource, setDataSource] = useState<string | null>(null);

  // 결측 보간 정보
  const [missingCount, setMissingCount] = useState(0);

  // AI rolling retro predictions for comparison period
  const [aiHistory, setAiHistory] = useState<AiHistoryPoint[]>([]);
  const [aiHistLoading, setAiHistLoading] = useState(false);

  // Date range state
  const [dateMode, setDateMode] = useState<"recent" | "custom">("recent");
  const [recentDays, setRecentDays] = useState(3);
  const [customStart, setCustomStart] = useState("2025-01-01");
  const [customEnd, setCustomEnd] = useState(todayKST());

  const hasModel = MODEL_TIDE_STATIONS.has(stationId);
  const isCurrentPeriod = dateMode === "recent" || customEnd >= todayKST();

  // --- Data fetching ---

  const fetchData = useCallback(async (sid: string, startDate?: string, days?: number) => {
    setLoading(true);
    setError(null);
    try {
      let url = `/api/tide-data?station=${sid}`;
      if (startDate) {
        url += `&start_date=${startDate.replace(/-/g, "")}&days=${days ?? 3}`;
      } else {
        url += `&days=${days ?? 3}`;
      }
      const resp = await fetch(url);
      if (!resp.ok) {
        const err = await resp.json();
        throw new Error(err.error ?? `HTTP ${resp.status}`);
      }
      const json: TideDataPoint[] = await resp.json();
      // 결측값 선형보간
      const rawMissing = json.filter((d) => d.tide_level == null).length;
      if (rawMissing > 0) {
        const { filled, filledCount } = fillNearestNeighbor(json, "tide_level");
        setData(filled as TideDataPoint[]);
        setMissingCount(filledCount);
      } else {
        setData(json);
        setMissingCount(0);
      }
      setDataSource(resp.headers.get("X-Data-Source"));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unknown error");
      setData([]);
      setMissingCount(0);
      setDataSource(null);
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchPrediction = useCallback(async (sid: string) => {
    if (!MODEL_TIDE_STATIONS.has(sid)) {
      setPrediction(null);
      return;
    }
    setPredLoading(true);
    try {
      const resp = await fetch(`/api/tide-predict?station=${sid}`);
      const json: TidePredictionResponse = await resp.json();
      setPrediction(json);
    } catch {
      setPrediction({ available: false });
    } finally {
      setPredLoading(false);
    }
  }, []);

  const fetchAiHistory = useCallback(async (sid: string, start: string, end: string) => {
    if (!MODEL_TIDE_STATIONS.has(sid)) {
      setAiHistory([]);
      return;
    }
    setAiHistLoading(true);
    try {
      const resp = await fetch(
        `/api/tide-retro-predict?station=${sid}&start=${start}&end=${end}`
      );
      const json = await resp.json();
      if (json.predictions && Array.isArray(json.predictions)) {
        setAiHistory(json.predictions);
      } else {
        setAiHistory([]);
      }
    } catch {
      setAiHistory([]);
    } finally {
      setAiHistLoading(false);
    }
  }, []);

  // Forecast 전용 1분단위 관측 데이터 fetch
  const fetchForecastObs = useCallback(async (sid: string, days: number) => {
    if (!MODEL_TIDE_STATIONS.has(sid)) {
      setForecastObs([]);
      return;
    }
    try {
      const resp = await fetch(`/api/tide-data?station=${sid}&days=${days}`);
      if (resp.ok) {
        const json: TideDataPoint[] = await resp.json();
        const rawMissing = json.filter((d) => d.tide_level == null).length;
        if (rawMissing > 0) {
          const { filled } = fillNearestNeighbor(json, "tide_level");
          setForecastObs(filled as TideDataPoint[]);
        } else {
          setForecastObs(json);
        }
      }
    } catch {
      setForecastObs([]);
    }
  }, []);

  // Fetch prediction (station 변경 시만)
  useEffect(() => {
    fetchPrediction(stationId);
  }, [stationId, fetchPrediction]);

  // Fetch forecast obs (station 또는 forecastDays 변경 시)
  useEffect(() => {
    fetchForecastObs(stationId, forecastDays);
  }, [stationId, forecastDays, fetchForecastObs]);

  // Fetch observation data based on date range
  useEffect(() => {
    if (dateMode === "recent") {
      fetchData(stationId, undefined, recentDays);
    }
  }, [stationId, fetchData, dateMode, recentDays]);

  // Fetch AI history when data range changes
  useEffect(() => {
    if (data.length > 0) {
      const start = data[0].datetime.slice(0, 10);
      const end = data[data.length - 1].datetime.slice(0, 10);
      fetchAiHistory(stationId, start, end);
    }
  }, [stationId, data, fetchAiHistory]);

  const handleDateSearch = () => {
    if (dateMode === "custom" && customStart) {
      const start = new Date(customStart);
      const end = new Date(customEnd || todayKST());
      const days = Math.max(1, Math.min(30, Math.ceil((end.getTime() - start.getTime()) / (24 * 60 * 60 * 1000)) + 1));
      fetchData(stationId, customStart, days);
    } else {
      fetchData(stationId, undefined, recentDays);
    }
  };

  // --- Derived data ---

  const station = TIDE_STATIONS.find((s) => s.id === stationId);
  const stationName = station?.name ?? stationId;
  const region = station ? TIDE_REGIONS[station.group] : null;

  const latest = data.length > 0 ? data[data.length - 1] : null;
  const nowTime = latest?.datetime ?? null;
  // 현재 KST 시각 (차트 현재선 표시용)
  const currentKSTTime = nowKSTString();

  const periodLabel = useMemo(() => {
    if (data.length === 0) return "";
    const first = data[0].datetime.slice(0, 10);
    const last = data[data.length - 1].datetime.slice(0, 10);
    if (first === last) return first;
    return `${first} ~ ${last}`;
  }, [data]);

  const tideLevels = data.map((d) => d.tide_level).filter((v): v is number => v != null);
  const maxTide = tideLevels.length > 0 ? Math.max(...tideLevels) : null;
  const minTide = tideLevels.length > 0 ? Math.min(...tideLevels) : null;
  const tideRange = maxTide != null && minTide != null ? maxTide - minTide : null;
  const avgTide = tideLevels.length > 0 ? tideLevels.reduce((a, b) => a + b, 0) / tideLevels.length : null;

  // KHOA prediction data
  const khoaPredData = useMemo(() => data.filter((d) => d.khoa_prediction != null), [data]);
  const hasKhoaPred = khoaPredData.length > 0;

  const khoaMae = useMemo(() => {
    const pairs = data.filter((d) => d.tide_level != null && d.khoa_prediction != null);
    if (pairs.length === 0) return null;
    return pairs.reduce((acc, d) => acc + Math.abs(d.tide_level! - d.khoa_prediction!), 0) / pairs.length;
  }, [data]);

  // Prediction data
  const pred = prediction?.available ? prediction : null;
  const retroAll = pred?.retro ?? [];
  const futureData = pred?.future ?? [];
  const perStepErrors = pred?.per_step_errors ?? [];
  const retroMae = pred?.retro_mae;

  // Station group for grade calculation
  const stationGroup = useMemo(() => {
    const st = TIDE_STATIONS.find((s) => s.id === stationId);
    return st?.group ?? 3;
  }, [stationId]);

  // Retro 검증 지표 — 클라이언트에서 직접 계산 (서버값과 크로스체크)
  const retroStats = useMemo(() => {
    const pairs = retroAll.filter((r) => r.actual != null);
    if (pairs.length === 0) return null;
    // MAE
    const mae = pairs.reduce((acc, r) => acc + Math.abs(r.pred - r.actual!), 0) / pairs.length;
    // RMSE
    const rmse = Math.sqrt(pairs.reduce((acc, r) => acc + (r.pred - r.actual!) ** 2, 0) / pairs.length);
    // MAPE
    const mape = calcMape(pairs.map((r) => ({ actual: r.actual!, pred: r.pred })));
    return { mae, rmse, mape, count: pairs.length };
  }, [retroAll]);

  // Grades — 클라이언트 계산 MAE 사용
  const maeGradeVal = retroStats ? tideMaeGrade(retroStats.mae, stationGroup) : undefined;
  const mapeGradeVal = retroStats?.mape != null ? mapeGrade(retroStats.mape) : undefined;

  // Filter retro to the comparison data range
  const tideDataStart = data.length > 0 ? data[0].datetime : "";
  const tideDataEnd = data.length > 0 ? data[data.length - 1].datetime : "";
  const retroData = retroAll.filter((p) => p.datetime >= tideDataStart && p.datetime <= tideDataEnd);

  // Merge AI retro + DB history for comparison chart
  const aiPredMap = useMemo(() => {
    const m = new Map<string, number>();
    // DB history first (older data)
    for (const h of aiHistory) {
      if (h.ai_prediction != null) m.set(h.datetime, h.ai_prediction);
    }
    // Live retro overwrites DB (more recent/accurate)
    for (const r of retroData) {
      m.set(r.datetime, r.pred);
    }
    return m;
  }, [aiHistory, retroData]);

  const aiPredPoints = useMemo(() => {
    const entries = Array.from(aiPredMap.entries())
      .filter(([dt]) => dt >= tideDataStart && dt <= tideDataEnd)
      .sort(([a], [b]) => a.localeCompare(b));
    return entries.map(([dt, val]) => ({ datetime: dt, pred: val }));
  }, [aiPredMap, tideDataStart, tideDataEnd]);

  const futureVals = futureData.map((p) => p.pred);
  const futureMax = futureVals.length > 0 ? Math.max(...futureVals) : null;
  const futureMin = futureVals.length > 0 ? Math.min(...futureVals) : null;

  // KHOA prediction lookup for performance comparison
  const khoaPredMap = useMemo(() => {
    const m = new Map<string, number>();
    for (const d of data) {
      if (d.khoa_prediction != null) m.set(d.datetime, d.khoa_prediction);
    }
    return m;
  }, [data]);

  // Actual values lookup
  const actualMap = useMemo(() => {
    const m = new Map<string, number>();
    for (const d of data) {
      if (d.tide_level != null) m.set(d.datetime, d.tide_level);
    }
    return m;
  }, [data]);

  // AI MAE for comparison period
  const aiMae = useMemo(() => {
    let sum = 0, count = 0;
    for (const [dt, pred] of aiPredMap) {
      const actual = actualMap.get(dt);
      if (actual != null) {
        sum += Math.abs(pred - actual);
        count++;
      }
    }
    return count > 0 ? sum / count : null;
  }, [aiPredMap, actualMap]);

  // KHOA vs AI comparison (full period, independent)
  const comparison = useMemo(() => {
    // KHOA MAE: all (actual, KHOA) pairs
    let khoaErrSum = 0, khoaCount = 0;
    for (const d of data) {
      if (d.tide_level != null && d.khoa_prediction != null) {
        khoaErrSum += Math.abs(d.tide_level - d.khoa_prediction);
        khoaCount++;
      }
    }

    // AI MAE: all (actual, AI) pairs
    let aiErrSum = 0, aiCount = 0;
    for (const [dt, aiVal] of aiPredMap) {
      const actual = actualMap.get(dt);
      if (actual != null) {
        aiErrSum += Math.abs(aiVal - actual);
        aiCount++;
      }
    }

    if (khoaCount === 0 && aiCount === 0) return null;

    // Head-to-head on 3-way overlap
    let overlapAiErr = 0, overlapKhoaErr = 0, overlapCount = 0;
    for (const [dt, aiVal] of aiPredMap) {
      const actual = actualMap.get(dt);
      const khoaVal = khoaPredMap.get(dt);
      if (actual != null && khoaVal != null) {
        overlapAiErr += Math.abs(aiVal - actual);
        overlapKhoaErr += Math.abs(khoaVal - actual);
        overlapCount++;
      }
    }

    // MAPE calculations
    const khoaPairs: { actual: number; pred: number }[] = [];
    for (const d of data) {
      if (d.tide_level != null && d.khoa_prediction != null) {
        khoaPairs.push({ actual: d.tide_level, pred: d.khoa_prediction });
      }
    }
    const aiPairs: { actual: number; pred: number }[] = [];
    for (const [dt, aiVal] of aiPredMap) {
      const actual = actualMap.get(dt);
      if (actual != null) aiPairs.push({ actual, pred: aiVal });
    }

    return {
      khoaMae: khoaCount > 0 ? khoaErrSum / khoaCount : null,
      khoaMape: calcMape(khoaPairs),
      khoaCount,
      aiMae: aiCount > 0 ? aiErrSum / aiCount : null,
      aiMape: calcMape(aiPairs),
      aiCount,
      overlapAiMae: overlapCount > 0 ? overlapAiErr / overlapCount : null,
      overlapKhoaMae: overlapCount > 0 ? overlapKhoaErr / overlapCount : null,
      overlapCount,
    };
  }, [data, aiPredMap, khoaPredMap, actualMap]);

  // --- Chart builders ---

  /** 24h forecast chart — 최근 48시간 1분단위 실측 + AI 24시간 예보 (기간 설정과 무관하게 고정)
   *  useMemo: forecastObs 또는 pred가 변경될 때만 재계산 */
  const forecastChart = useMemo(() => {
    const traces: Trace[] = [];
    const errorBands: ErrorBand[] = [];
    const vrects: VRect[] = [];
    const currentKST = nowKSTString();

    if (!pred) return { traces, errorBands, vrects, xRange: undefined as [string, string] | undefined, nowLine: currentKST };

    // forecastObs: 1분단위 실측 데이터 (별도 API, 48시간, station 변경 시만 갱신)
    // 현재 시점까지만 표시
    const obsFiltered = forecastObs.filter(
      (d) => d.tide_level != null && d.datetime <= currentKST,
    );

    // 1분단위 데이터는 dense → 이동평균으로 노이즈 제거
    const obsSmoothed = obsFiltered.length > 500
      ? movingAverage(obsFiltered, "tide_level", 11)
      : obsFiltered;

    const obsX = obsSmoothed.map((d) => d.datetime);
    const obsY = obsSmoothed.map((d) => d.tide_level);

    if (obsX.length > 0) {
      traces.push({
        x: obsX,
        y: obsY,
        name: "실측 조위",
        color: "#2c3e50",
        width: 2,
      });
    }

    // AI 24시간 예보선 (마지막 관측점과 이어지도록)
    const fData = pred.future ?? [];
    const fVals = fData.map((p) => p.pred);
    const stepErrors = pred.per_step_errors ?? [];

    if (fData.length > 0) {
      const aiX = fData.map((p) => p.datetime);
      const aiY = [...fVals];

      // 마지막 관측점을 AI 라인 시작에 추가하여 연결
      if (obsX.length > 0) {
        const lastObsTime = obsX[obsX.length - 1];
        const lastObsVal = obsY[obsY.length - 1];
        if (lastObsVal != null && lastObsTime < aiX[0]) {
          aiX.unshift(lastObsTime);
          aiY.unshift(lastObsVal);
        }
      }

      traces.push({
        x: aiX,
        y: aiY,
        name: "AI 예보 (ConvLSTM)",
        color: "#3498db",
        width: 2.5,
        mode: "lines+markers",
        markerSize: 5,
        shape: "spline",
      });

      // 불확실성 밴드
      const nBand = Math.min(fVals.length, stepErrors.length);
      if (nBand > 0) {
        errorBands.push({
          x: fData.slice(0, nBand).map((p) => p.datetime),
          center: fVals.slice(0, nBand),
          errors: stepErrors.slice(0, nBand),
          color: "rgba(52,152,219,0.15)",
          name: "조위",
          showLegend: true,
        });
      }
    }

    // x축 범위: 실측 시작 ~ 예측 끝 (고정)
    const obsStart = obsX.length > 0 ? obsX[0] : null;
    const futureEnd = fData.length > 0 ? fData[fData.length - 1].datetime : null;
    const xRange: [string, string] | undefined = obsStart && futureEnd ? [obsStart, futureEnd] : undefined;

    // vrect 배경 (관측 구간 / 예측 구간 구분)
    if (obsStart && futureEnd) {
      vrects.push({
        x0: obsStart,
        x1: currentKST,
        fillcolor: "rgba(44,62,80,0.03)",
      });
      vrects.push({
        x0: currentKST,
        x1: futureEnd,
        fillcolor: "rgba(52,152,219,0.04)",
      });
    }

    return { traces, errorBands, vrects, xRange, nowLine: currentKST };
  }, [pred, forecastObs]);

  /** Comparison chart (obs + KHOA + AI history) */
  const buildComparisonChart = () => {
    const traces: Trace[] = [];
    const currentKST = nowKSTString();

    // 실측 데이터는 현재 시점까지만 표시
    const obsData = data.filter((d) => d.tide_level != null && d.datetime <= currentKST);
    const useSpline = obsData.length <= 500;
    const isDense = obsData.length > 500;

    // Observation - 현재시점까지만, 밀도 높은 데이터(1분 단위)에 이동평균 적용
    if (isDense) {
      const smoothed = movingAverage(obsData, "tide_level", 11);
      traces.push({
        x: smoothed.map((d) => d.datetime),
        y: smoothed.map((d) => d.tide_level),
        name: "실측 조위",
        color: "#2c3e50",
        width: 2,
      });
    } else {
      traces.push({
        x: obsData.map((d) => d.datetime),
        y: obsData.map((d) => d.tide_level),
        name: "실측 조위",
        color: "#2c3e50",
        width: 2,
        shape: useSpline ? "spline" : undefined,
      });
    }

    // KHOA prediction (과거 + 미래 24h 제한)
    if (hasKhoaPred) {
      // 현재 + 24시간 상한
      const now = new Date();
      now.setHours(now.getHours() + 9); // KST
      const limit24h = new Date(now.getTime() + 24 * 60 * 60 * 1000);
      const limit24hStr = limit24h.toISOString().slice(0, 16).replace("T", " ");

      const khoaPast = khoaPredData.filter((d) => d.datetime <= currentKST);
      const khoaFuture = khoaPredData.filter((d) => d.datetime > currentKST && d.datetime <= limit24hStr);

      const allKhoaX: string[] = [];
      const allKhoaY: (number | null)[] = [];

      for (const d of khoaPast) {
        allKhoaX.push(d.datetime);
        allKhoaY.push(d.khoa_prediction);
      }
      for (const d of khoaFuture) {
        allKhoaX.push(d.datetime);
        allKhoaY.push(d.khoa_prediction);
      }

      traces.push({
        x: allKhoaX,
        y: allKhoaY,
        name: "KHOA 천문조 예측",
        color: "#27ae60",
        dash: "dot",
        width: 1.5,
        shape: "spline",
      });
    }

    // AI predictions (merged retro + DB history + future 24h)
    if (aiPredPoints.length > 0 || futureData.length > 0) {
      // 과거 AI 예측 + 미래 24h 예측 합치기
      const allAiX: string[] = [];
      const allAiY: number[] = [];

      for (const p of aiPredPoints) {
        allAiX.push(p.datetime);
        allAiY.push(p.pred);
      }
      // 미래 24h 추가
      for (const p of futureData) {
        if (!allAiX.includes(p.datetime)) {
          allAiX.push(p.datetime);
          allAiY.push(p.pred);
        }
      }

      traces.push({
        x: allAiX,
        y: allAiY,
        name: "AI 예측 (ConvLSTM)",
        color: "#e67e22",
        dash: "dot",
        width: 1.5,
        mode: "lines+markers",
        markerSymbol: "circle-open",
        markerSize: 4,
        shape: "spline",
      });
    }

    return traces;
  };

  // --- Render ---

  return (
    <div className="space-y-8">
      {/* Station selector */}
      <div className="flex flex-wrap items-end gap-4">
        <div className="w-64">
          <StationSelect
            label="조위 관측소"
            stations={TIDE_STATIONS}
            value={stationId}
            onChange={setStationId}
          />
        </div>
        {region && (
          <div className="rounded-lg bg-blue-50 px-3 py-2 text-sm text-blue-700">
            {region.name} | {region.characteristic} | 조차 {region.tideRange}
          </div>
        )}
      </div>

      {/* ===== SECTION 1: 실시간 24시간 AI 예보 ===== */}
      {hasModel && (
        <section className="space-y-4 rounded-xl border-2 border-blue-200 bg-gradient-to-r from-blue-50/50 to-white p-5">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-lg font-bold text-gray-900">
              실시간 AI 예보
            </h2>
            <span className="rounded bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-700">
              ConvLSTM
            </span>
            <span className="text-xs text-gray-400">
              {stationName}
            </span>
            <div className="ml-auto flex items-center gap-1.5">
              <span className="text-xs text-gray-500">관측:</span>
              {[1, 2, 3, 5, 7].map((d) => (
                <button
                  key={d}
                  onClick={() => setForecastDays(d)}
                  className={`rounded px-2 py-0.5 text-xs ${
                    forecastDays === d
                      ? "bg-blue-600 text-white"
                      : "bg-gray-100 text-gray-500 hover:bg-gray-200"
                  }`}
                >
                  {d}일
                </button>
              ))}
            </div>
          </div>

          {predLoading && (
            <div className="flex items-center gap-2 text-gray-500">
              <svg className="h-5 w-5 animate-spin" viewBox="0 0 24 24">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" fill="none" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
              </svg>
              AI 예측 모델 추론 중... (최초 로딩 시 30초 이상 소요)
            </div>
          )}

          {pred && !pred.error && (
            <>
              {/* Forecast metrics */}
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                <MetricCard
                  label="예보 최고"
                  value={futureMax != null ? futureMax.toFixed(1) : "N/A"}
                  unit="cm"
                  description="향후 24시간 내 AI가 예측한 최고 조위"
                />
                <MetricCard
                  label="예보 최저"
                  value={futureMin != null ? futureMin.toFixed(1) : "N/A"}
                  unit="cm"
                  description="향후 24시간 내 AI가 예측한 최저 조위"
                />
                <MetricCard
                  label="예보 조차"
                  value={futureMax != null && futureMin != null ? (futureMax - futureMin).toFixed(1) : "N/A"}
                  unit="cm"
                  description="예보 최고와 최저 조위의 차이"
                />
                <MetricCard
                  label="MAE"
                  value={retroStats ? retroStats.mae.toFixed(1) : "N/A"}
                  unit="cm"
                  grade={maeGradeVal}
                  subValue={retroStats ? `RMSE ${retroStats.rmse.toFixed(1)}cm` : undefined}
                  description={`평균 절대 오차 (${retroStats?.count ?? 0}건 회고 검증). MAE = mean(|예측-실측|)`}
                />
                <MetricCard
                  label="MAPE"
                  value={retroStats?.mape != null ? retroStats.mape.toFixed(2) : "N/A"}
                  unit="%"
                  grade={mapeGradeVal}
                  subValue={retroStats ? `${retroStats.count}건 검증` : undefined}
                  description="실측값 대비 평균 오차 비율. MAPE = mean(|예측-실측|/|실측|). 3% 이하 매우 정확, 7% 이하 정확"
                />
              </div>

              {/* 24h forecast chart (memoized - 기간 변경에 영향 안받음) */}
              <div className="rounded-lg border border-gray-200 bg-white p-2">
                <div className="mb-2 flex flex-wrap gap-3 px-2 text-xs text-gray-500">
                  <span>검정 = 실측</span>
                  <span className="text-blue-500">파란선 = AI 24시간 예보</span>
                  <span>음영 = 불확실성 범위</span>
                </div>
                <OceanChart
                  traces={forecastChart.traces}
                  yTitle="조위 (cm)"
                  height={350}
                  errorBands={forecastChart.errorBands}
                  vrects={forecastChart.vrects}
                  xRange={forecastChart.xRange}
                  nowLine={forecastChart.nowLine}
                />
              </div>

              {/* Forecast details */}
              <details className="rounded-lg border border-gray-200 bg-white">
                <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-gray-700 hover:bg-gray-50">
                  AI 예보 데이터 상세 (24h)
                </summary>
                <div className="max-h-60 overflow-auto border-t border-gray-100 p-4">
                  <table className="w-full text-left text-sm">
                    <thead className="sticky top-0 bg-gray-50 text-gray-600">
                      <tr>
                        <th className="px-3 py-2">시간</th>
                        <th className="px-3 py-2">AI 예보 (cm)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100">
                      {futureData.map((p, i) => (
                        <tr key={i} className="hover:bg-gray-50">
                          <td className="whitespace-nowrap px-3 py-1.5">{p.datetime}</td>
                          <td className="px-3 py-1.5">{p.pred.toFixed(1)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            </>
          )}

          {pred && pred.error && (
            <div className="rounded-lg border border-yellow-200 bg-yellow-50 p-3 text-sm text-yellow-700">
              AI 예측 오류: {pred.error}
            </div>
          )}

          {!pred && !predLoading && prediction && !prediction.available && (
            <div className="rounded-lg border border-yellow-200 bg-yellow-50 p-3 text-sm text-yellow-700">
              AI 예측 서버에 연결할 수 없습니다.{prediction.error ? ` (${prediction.error})` : ""}
            </div>
          )}
        </section>
      )}

      {/* ===== SECTION 2: 기간별 조위 비교 ===== */}
      <section className="space-y-4">
        <h2 className="text-lg font-bold text-gray-900">
          기간별 조위 비교 - {stationName}
        </h2>

        {/* Date range picker */}
        <div className="flex flex-wrap items-end gap-3 rounded-lg border border-gray-200 bg-white p-3">
          <div className="flex items-center gap-2">
            <label className="text-sm font-medium text-gray-700">조회 기간:</label>
            <select
              className="rounded border border-gray-300 px-2 py-1 text-sm"
              value={dateMode}
              onChange={(e) => {
                setDateMode(e.target.value as "recent" | "custom");
                if (e.target.value === "recent") {
                  fetchData(stationId, undefined, recentDays);
                }
              }}
            >
              <option value="recent">최근</option>
              <option value="custom">날짜 지정</option>
            </select>
          </div>

          {dateMode === "recent" ? (
            <div className="flex items-center gap-2">
              {[3, 7, 14, 30].map((d) => (
                <button
                  key={d}
                  onClick={() => {
                    setRecentDays(d);
                    fetchData(stationId, undefined, d);
                  }}
                  className={`rounded px-2.5 py-1 text-sm ${
                    recentDays === d
                      ? "bg-blue-600 text-white"
                      : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                  }`}
                >
                  {d}일
                </button>
              ))}
            </div>
          ) : (
            <div className="flex items-center gap-2">
              <input
                type="date"
                className="rounded border border-gray-300 px-2 py-1 text-sm"
                value={customStart}
                min="2025-01-01"
                onChange={(e) => setCustomStart(e.target.value)}
              />
              <span className="text-gray-400">~</span>
              <input
                type="date"
                className="rounded border border-gray-300 px-2 py-1 text-sm"
                value={customEnd}
                min="2025-01-01"
                max={todayKST()}
                onChange={(e) => setCustomEnd(e.target.value)}
              />
              <button
                onClick={handleDateSearch}
                className="rounded bg-blue-600 px-3 py-1 text-sm text-white hover:bg-blue-700"
              >
                조회
              </button>
            </div>
          )}
        </div>

        {(loading || aiHistLoading) && (
          <div className="flex items-center gap-2 text-gray-500">
            <svg className="h-5 w-5 animate-spin" viewBox="0 0 24 24">
              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" fill="none" />
              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
            </svg>
            {aiHistLoading ? "AI 롤링 예측 수행 중..." : "관측 데이터 불러오는 중..."}
          </div>
        )}

        {error && (
          <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            데이터를 불러오지 못했습니다: {error}
          </div>
        )}

        {!loading && !error && data.length > 0 && (
          <>
            {/* Observation metrics */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
              <MetricCard
                label={isCurrentPeriod ? "현재 조위" : "마지막 관측 조위"}
                value={latest?.tide_level != null ? latest.tide_level.toFixed(1) : "N/A"}
                unit="cm"
                description={`${latest?.datetime ?? ""} 기본수준면 기준 해수면 높이`}
              />
              <MetricCard
                label="최고 조위"
                value={maxTide != null ? maxTide.toFixed(1) : "N/A"}
                unit="cm"
                description={`조회기간 (${periodLabel}) 내 최고 해수면 높이`}
              />
              <MetricCard
                label="최저 조위"
                value={minTide != null ? minTide.toFixed(1) : "N/A"}
                unit="cm"
                description={`조회기간 (${periodLabel}) 내 최저 해수면 높이`}
              />
              <MetricCard
                label="조차"
                value={tideRange != null ? tideRange.toFixed(1) : "N/A"}
                unit="cm"
                description={`조회기간 최고-최저 조위 차이 (${periodLabel})`}
              />
              <MetricCard
                label="평균 조위"
                value={avgTide != null ? avgTide.toFixed(1) : "N/A"}
                unit="cm"
                description={`조회기간 (${periodLabel}) 내 평균 해수면 높이`}
              />
            </div>

            {/* Period info + data source */}
            <div className="flex flex-wrap items-center gap-3">
              <p className="text-xs text-gray-400">
                조회기간: {periodLabel} | {data.length}건
                {nowTime && ` | 마지막 관측: ${nowTime}`}
              </p>
              {dataSource && (
                <span className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-medium ${
                  dataSource === "db"
                    ? "bg-emerald-100 text-emerald-700"
                    : "bg-sky-100 text-sky-700"
                }`}>
                  {dataSource === "db" ? "DB" : "실시간"}
                </span>
              )}
              {missingCount > 0 && (
                <span className="inline-flex items-center gap-1 rounded bg-yellow-100 px-2 py-0.5 text-xs font-medium text-yellow-700">
                  결측 {missingCount}건 (선형보간 적용)
                </span>
              )}
              {!isCurrentPeriod && (
                <span className="inline-flex items-center gap-1 rounded bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-500">
                  과거 데이터 조회
                </span>
              )}
            </div>

            {/* Comparison chart */}
            <div className="rounded-lg border border-gray-200 bg-white p-2">
              <div className="mb-2 flex flex-wrap gap-3 px-2 text-xs text-gray-500">
                <span>실선 = 실측</span>
                {hasKhoaPred && <span className="text-green-600">녹색 = KHOA 예측</span>}
                {(aiPredPoints.length > 0 || futureData.length > 0) && <span className="text-orange-500">주황 = AI 예측</span>}
              </div>
              <OceanChart
                traces={buildComparisonChart()}
                yTitle="조위 (cm)"
                nowLine={isCurrentPeriod ? currentKSTTime : undefined}
              />
            </div>

            {/* KHOA vs AI performance comparison */}
            {comparison && (comparison.khoaCount > 0 || comparison.aiCount > 0) && (
              <div className="rounded-lg border border-gray-200 bg-white p-4">
                <h3 className="mb-3 text-sm font-semibold text-gray-800">
                  KHOA 천문조 vs AI 예측 성능 비교
                </h3>
                <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                  <div className="rounded-lg bg-green-50 p-3 text-center">
                    <div className="text-xs text-green-600">KHOA 천문조</div>
                    <div className="mt-1 text-lg font-bold text-green-700">
                      {comparison.khoaMape != null ? `${comparison.khoaMape.toFixed(2)}%` : "N/A"}
                    </div>
                    <div className="mt-0.5 text-[10px] text-green-500">
                      MAE {comparison.khoaMae != null ? comparison.khoaMae.toFixed(1) : "?"}cm | {comparison.khoaCount}건
                    </div>
                  </div>
                  <div className="rounded-lg bg-orange-50 p-3 text-center">
                    <div className="text-xs text-orange-600">AI (ConvLSTM)</div>
                    <div className="mt-1 text-lg font-bold text-orange-700">
                      {comparison.aiMape != null ? `${comparison.aiMape.toFixed(2)}%` : "N/A"}
                    </div>
                    <div className="mt-0.5 text-[10px] text-orange-500">
                      MAE {comparison.aiMae != null ? comparison.aiMae.toFixed(1) : "?"}cm | {comparison.aiCount}건
                    </div>
                  </div>
                  {comparison.overlapCount > 0 && comparison.overlapKhoaMae != null && comparison.overlapAiMae != null && (
                    <>
                      <div className="rounded-lg bg-gray-50 p-3 text-center">
                        <div className="text-xs text-gray-600">차이 (KHOA - AI)</div>
                        <div className={`mt-1 text-lg font-bold ${comparison.overlapKhoaMae > comparison.overlapAiMae ? "text-orange-600" : "text-green-600"}`}>
                          {(comparison.overlapKhoaMae - comparison.overlapAiMae) > 0 ? "+" : ""}
                          {(comparison.overlapKhoaMae - comparison.overlapAiMae).toFixed(1)} <span className="text-xs font-normal">cm</span>
                        </div>
                        <div className="mt-0.5 text-[10px] text-gray-400">겹치는 {comparison.overlapCount}시간 기준</div>
                      </div>
                      <div className="rounded-lg bg-gray-50 p-3 text-center">
                        <div className="text-xs text-gray-600">우수 모델</div>
                        <div className={`mt-1 text-lg font-bold ${comparison.overlapAiMae <= comparison.overlapKhoaMae ? "text-orange-600" : "text-green-600"}`}>
                          {comparison.overlapAiMae <= comparison.overlapKhoaMae ? "AI" : "KHOA"}
                        </div>
                        <div className="mt-0.5 text-[10px] text-gray-400">동일 구간 비교</div>
                      </div>
                    </>
                  )}
                </div>
              </div>
            )}

            {/* Data details */}
            <details className="rounded-lg border border-gray-200 bg-white">
              <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-gray-700 hover:bg-gray-50">
                관측 데이터 상세 ({data.length}건)
              </summary>
              <div className="max-h-80 overflow-auto border-t border-gray-100">
                <table className="w-full text-left text-sm">
                  <thead className="sticky top-0 bg-gray-50 text-gray-600">
                    <tr>
                      <th className="px-3 py-2">시간</th>
                      <th className="px-3 py-2">실측 (cm)</th>
                      {hasKhoaPred && <th className="px-3 py-2">KHOA 예측 (cm)</th>}
                      {aiPredPoints.length > 0 && <th className="px-3 py-2">AI 예측 (cm)</th>}
                      {hasKhoaPred && <th className="px-3 py-2">KHOA 오차</th>}
                      {aiPredPoints.length > 0 && <th className="px-3 py-2">AI 오차</th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100">
                    {[...data].reverse().slice(0, 168).map((d, i) => {
                      const aiVal = aiPredMap.get(d.datetime);
                      return (
                        <tr key={i} className="hover:bg-gray-50">
                          <td className="whitespace-nowrap px-3 py-1.5">{d.datetime}</td>
                          <td className="px-3 py-1.5">{d.tide_level?.toFixed(1) ?? "-"}</td>
                          {hasKhoaPred && (
                            <td className="px-3 py-1.5 text-green-700">{d.khoa_prediction?.toFixed(1) ?? "-"}</td>
                          )}
                          {aiPredPoints.length > 0 && (
                            <td className="px-3 py-1.5 text-orange-700">{aiVal?.toFixed(1) ?? "-"}</td>
                          )}
                          {hasKhoaPred && (
                            <td className="px-3 py-1.5">
                              {d.tide_level != null && d.khoa_prediction != null
                                ? (d.tide_level - d.khoa_prediction).toFixed(1)
                                : "-"}
                            </td>
                          )}
                          {aiPredPoints.length > 0 && (
                            <td className="px-3 py-1.5">
                              {d.tide_level != null && aiVal != null
                                ? (d.tide_level - aiVal).toFixed(1)
                                : "-"}
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </details>
          </>
        )}

        {!loading && !error && data.length === 0 && (
          <p className="text-gray-500">선택한 관측소의 데이터가 없습니다. 다른 관측소를 선택해 주세요.</p>
        )}
      </section>
    </div>
  );
}
