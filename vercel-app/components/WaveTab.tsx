"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import MetricCard, { type GradeLevel } from "./MetricCard";
import StationSelect from "./StationSelect";
import OceanChart from "./OceanChart";
import type { ErrorBand, VRect, Trace } from "./OceanChart";
import { WAVE_STATIONS, MODEL_WAVE_STATIONS } from "@/lib/stations";
import { fillNearestNeighbor } from "@/lib/interpolate";
import type { WaveDataPoint, WavePredictionResponse, PredictionPoint } from "@/lib/types";

const HORIZON_COLORS: Record<string, string> = {
  "6h": "#e74c3c",
  "12h": "#2ecc71",
  "24h": "#9b59b6",
};
const BAND_COLORS: Record<string, string> = {
  "6h": "rgba(231,76,60,0.15)",
  "12h": "rgba(46,204,113,0.15)",
  "24h": "rgba(155,89,182,0.15)",
};

// --- Accuracy helpers ---
function calcWaveMape(
  pairs: { actual: number; pred: number }[],
): number | null {
  if (pairs.length === 0) return null;
  const actuals = pairs.map((p) => p.actual);
  const dataRange = Math.max(...actuals) - Math.min(...actuals);
  if (dataRange === 0) return null;
  return (pairs.reduce((acc, p) => acc + Math.abs(p.pred - p.actual) / dataRange, 0) / pairs.length) * 100;
}

function waveMaeGrade(mae: number): GradeLevel {
  if (mae <= 0.1) return "excellent";
  if (mae <= 0.2) return "good";
  if (mae <= 0.4) return "fair";
  return "poor";
}

function waveMapeGrade(mape: number): GradeLevel {
  if (mape <= 5) return "excellent";
  if (mape <= 10) return "good";
  if (mape <= 20) return "fair";
  return "poor";
}

function windDirLabel(deg: number): string {
  const dirs = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
  ];
  const idx = Math.floor((deg + 11.25) / 22.5) % 16;
  return dirs[idx];
}

/** Wave height safety level */
function waveLevel(h: number): { label: string; color: string; bg: string } {
  if (h < 0.5) return { label: "잔잔", color: "text-green-700", bg: "bg-green-100" };
  if (h < 1.5) return { label: "보통", color: "text-blue-700", bg: "bg-blue-100" };
  if (h < 2.5) return { label: "약간 높음", color: "text-yellow-700", bg: "bg-yellow-100" };
  if (h < 4.0) return { label: "높음", color: "text-orange-700", bg: "bg-orange-100" };
  return { label: "매우 높음", color: "text-red-700", bg: "bg-red-100" };
}

type Horizon = "6h" | "12h" | "24h";

function todayKST(): string {
  const d = new Date();
  d.setHours(d.getHours() + 9);
  return d.toISOString().slice(0, 10);
}
function daysAgoKST(n: number): string {
  const d = new Date();
  d.setHours(d.getHours() + 9);
  d.setDate(d.getDate() - n);
  return d.toISOString().slice(0, 10);
}

export default function WaveTab({ initialStationId }: { initialStationId?: string } = {}) {
  const [stationId, setStationId] = useState(initialStationId ?? "22108");
  const [data, setData] = useState<WaveDataPoint[]>([]);
  const [prediction, setPrediction] = useState<WavePredictionResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [predLoading, setPredLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [horizon, setHorizon] = useState<Horizon>("6h");
  const [dataSource, setDataSource] = useState<string | null>(null);
  const [interpolatedCount, setInterpolatedCount] = useState(0);

  // Date range
  const [dateMode, setDateMode] = useState<"recent" | "custom">("recent");
  const [recentHours, setRecentHours] = useState(120);
  const [customStart, setCustomStart] = useState(daysAgoKST(5));
  const [customEnd, setCustomEnd] = useState(todayKST());

  const hasModel = MODEL_WAVE_STATIONS.has(stationId);

  const fetchData = useCallback(async (sid: string, startDate?: string, endDate?: string, hours?: number) => {
    setLoading(true);
    setError(null);
    try {
      let url = `/api/wave-data?station=${sid}`;
      if (startDate) {
        url += `&start_date=${startDate.replace(/-/g, "")}`;
        if (endDate) url += `&end_date=${endDate.replace(/-/g, "")}`;
      } else {
        url += `&hours=${hours ?? 120}`;
      }
      const resp = await fetch(url);
      if (!resp.ok) {
        const err = await resp.json();
        throw new Error(err.error ?? `HTTP ${resp.status}`);
      }
      const json: WaveDataPoint[] = await resp.json();
      // 결측값 선형보간
      const rawMissing = json.filter((d) => d.wave_height == null).length;
      if (rawMissing > 0) {
        const { filled, filledCount } = fillNearestNeighbor(json, "wave_height");
        setData(filled as WaveDataPoint[]);
        setInterpolatedCount(filledCount);
      } else {
        setData(json);
        setInterpolatedCount(0);
      }
      setDataSource(resp.headers.get("X-Data-Source"));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unknown error");
      setData([]);
      setInterpolatedCount(0);
      setDataSource(null);
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchPrediction = useCallback(async (sid: string) => {
    if (!MODEL_WAVE_STATIONS.has(sid)) {
      setPrediction(null);
      return;
    }
    setPredLoading(true);
    try {
      const resp = await fetch(`/api/wave-predict?station=${sid}`);
      const json: WavePredictionResponse = await resp.json();
      setPrediction(json);
    } catch {
      setPrediction({ available: false });
    } finally {
      setPredLoading(false);
    }
  }, []);

  // Whether the selected date range includes the present (predictions only shown for current period)
  const isCurrentPeriod = dateMode === "recent" || customEnd >= todayKST();

  useEffect(() => {
    if (dateMode === "recent") {
      fetchData(stationId, undefined, undefined, recentHours);
    }
    fetchPrediction(stationId);
  }, [stationId, fetchData, fetchPrediction, dateMode, recentHours]);

  const handleDateSearch = () => {
    if (dateMode === "custom" && customStart) {
      fetchData(stationId, customStart, customEnd || undefined);
      fetchPrediction(stationId);
    } else {
      fetchData(stationId, undefined, undefined, recentHours);
    }
  };

  const stationName = WAVE_STATIONS.find((s) => s.id === stationId)?.name ?? stationId;
  const latest = data.length > 0 ? data[data.length - 1] : null;
  const nowTime = latest?.datetime ?? null;

  // Dynamic period label for metric cards
  const periodLabel = useMemo(() => {
    if (data.length === 0) return "";
    const first = data[0].datetime.slice(0, 10);
    const last = data[data.length - 1].datetime.slice(0, 10);
    if (first === last) return first;
    return `${first} ~ ${last}`;
  }, [data]);

  // Compute range statistics from queried data
  const rangeStats = useMemo(() => {
    const heights = data.map((d) => d.wave_height).filter((v): v is number => v != null);
    const winds = data.map((d) => d.wind_speed).filter((v): v is number => v != null);
    return {
      maxWave: heights.length > 0 ? Math.max(...heights) : null,
      minWave: heights.length > 0 ? Math.min(...heights) : null,
      avgWave: heights.length > 0 ? heights.reduce((a, b) => a + b, 0) / heights.length : null,
      maxWind: winds.length > 0 ? Math.max(...winds) : null,
      avgWind: winds.length > 0 ? winds.reduce((a, b) => a + b, 0) / winds.length : null,
    };
  }, [data]);

  // 보간 후 남은 결측 (보간 불가능한 경우)
  const remainingNull = useMemo(() => data.filter((d) => d.wave_height == null).length, [data]);

  const currentWaveLevel = useMemo(() => {
    if (latest?.wave_height == null) return null;
    return waveLevel(latest.wave_height);
  }, [latest]);

  const pred = prediction?.available ? prediction : null;
  const retroAll = pred?.retro?.[horizon] ?? [];
  const future = pred?.future?.[horizon] ?? [];
  const perStepErrors = pred?.per_step_errors?.[horizon] ?? [];
  const retroMae = pred?.retro_mae ?? {};

  // MAPE per horizon from retro data
  const retroMapes = useMemo(() => {
    const result: Record<string, number | null> = {};
    for (const h of ["6h", "12h", "24h"]) {
      const retros = pred?.retro?.[h] ?? [];
      const pairs = retros
        .filter((r: PredictionPoint) => r.actual != null)
        .map((r: PredictionPoint) => ({ actual: r.actual!, pred: r.pred }));
      result[h] = calcWaveMape(pairs);
    }
    return result;
  }, [pred]);

  // Filter retro to match user-selected observation range
  const dataStart = data.length > 0 ? data[0].datetime : "";
  const dataEnd = data.length > 0 ? data[data.length - 1].datetime : "";
  const retro = retroAll.filter((p) => p.datetime >= dataStart && p.datetime <= dataEnd);

  // Build chart traces and overlays
  const buildPredictionChart = () => {
    const traces: Trace[] = [];
    const errorBands: ErrorBand[] = [];
    const vrects: VRect[] = [];

    // Use user-selected observation data (not pred.obs_times which is always 120h)
    const obsT = data.map((d) => d.datetime);
    const obsW = data.map((d) => d.wave_height as number);

    const firstTime = obsT[0];
    const lastObsTime = obsT[obsT.length - 1];
    const futureEnd = future.length > 0 ? future[future.length - 1].datetime : lastObsTime;

    // Background regions
    vrects.push(
      { x0: firstTime, x1: lastObsTime, fillcolor: "rgba(200,200,200,0.08)" },
      { x0: lastObsTime, x1: futureEnd, fillcolor: "rgba(52,152,219,0.06)" },
    );

    // Observation line
    traces.push({
      x: obsT,
      y: obsW,
      name: "관측 실황",
      color: "#1f77b4",
      width: 2,
    });

    // Wind speed on y2
    const windSpeeds = data.map((d) => d.wind_speed);
    if (windSpeeds.some((v) => v != null)) {
      traces.push({
        x: obsT,
        y: windSpeeds,
        name: "풍속 (m/s)",
        color: "#e67e22",
        dash: "dot",
        width: 1,
        yaxis: "y2",
      });
    }

    // Retro prediction (dotted + circle-open markers)
    if (retro.length > 0) {
      traces.push({
        x: retro.map((p) => p.datetime),
        y: retro.map((p) => p.pred),
        name: `검증 예보 ${horizon}`,
        color: HORIZON_COLORS[horizon],
        dash: "dot",
        width: 1.5,
        mode: "lines+markers",
        markerSymbol: "circle-open",
        markerSize: 5,
      });
    }

    // Future prediction (dashed)
    if (future.length > 0) {
      traces.push({
        x: future.map((p) => p.datetime),
        y: future.map((p) => p.pred),
        name: `예보 ${horizon}`,
        color: HORIZON_COLORS[horizon],
        dash: "dash",
        width: 2,
        mode: "lines+markers",
        markerSize: 5,
      });

      // Error band
      const nBand = Math.min(future.length, perStepErrors.length);
      if (nBand > 0) {
        errorBands.push({
          x: future.slice(0, nBand).map((p) => p.datetime),
          center: future.slice(0, nBand).map((p) => p.pred),
          errors: perStepErrors.slice(0, nBand),
          color: BAND_COLORS[horizon],
          name: horizon,
          showLegend: true,
        });
      }
    }

    const xRange: [string, string] = [firstTime, futureEnd];
    return { traces, errorBands, vrects, xRange };
  };

  return (
    <div className="space-y-6">
      {/* Station selection */}
      <div className="flex flex-wrap items-end gap-4">
        <div className="w-64">
          <StationSelect
            label="파고 관측소"
            stations={WAVE_STATIONS}
            value={stationId}
            onChange={setStationId}
          />
        </div>
        {hasModel && (
          <div className="text-xs text-gray-400">
            * 이 관측소는 LSTM-Transformer AI 모델로 6/12/24시간 예보를 지원합니다.
          </div>
        )}
      </div>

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
                fetchData(stationId, undefined, undefined, recentHours);
              }
            }}
          >
            <option value="recent">최근</option>
            <option value="custom">날짜 지정</option>
          </select>
        </div>

        {dateMode === "recent" ? (
          <div className="flex items-center gap-2">
            {[
              { label: "2일", hours: 48 },
              { label: "5일", hours: 120 },
              { label: "7일", hours: 168 },
              { label: "14일", hours: 336 },
            ].map(({ label, hours }) => (
              <button
                key={hours}
                onClick={() => {
                  setRecentHours(hours);
                  fetchData(stationId, undefined, undefined, hours);
                }}
                className={`rounded px-2.5 py-1 text-sm ${
                  recentHours === hours
                    ? "bg-blue-600 text-white"
                    : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        ) : (
          <div className="flex items-center gap-2">
            <input
              type="date"
              className="rounded border border-gray-300 px-2 py-1 text-sm"
              value={customStart}
              onChange={(e) => setCustomStart(e.target.value)}
            />
            <span className="text-gray-400">~</span>
            <input
              type="date"
              className="rounded border border-gray-300 px-2 py-1 text-sm"
              value={customEnd}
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

      <h2 className="text-xl font-bold text-gray-900">
        {hasModel ? "파고 관측 + 예보" : "파고 관측"} - {stationName}
        {hasModel && (
          <span className="ml-2 inline-block rounded bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-700">
            AI 예보
          </span>
        )}
      </h2>

      {(loading || predLoading) && (
        <div className="flex items-center gap-2 text-gray-500">
          <svg className="h-5 w-5 animate-spin" viewBox="0 0 24 24">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" fill="none" />
            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
          </svg>
          {predLoading ? "AI 예측 모델 추론 중... (최초 로딩 시 30초 이상 소요될 수 있습니다)" : "관측 데이터 불러오는 중..."}
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          데이터를 불러오지 못했습니다: {error}
        </div>
      )}

      {!loading && !error && data.length > 0 && (
        <>
          {/* Wave level indicator */}
          {currentWaveLevel && (
            <div className={`inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm font-medium ${currentWaveLevel.bg} ${currentWaveLevel.color}`}>
              <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ backgroundColor: "currentColor" }} />
              {isCurrentPeriod ? "현재" : "마지막 관측"} 해상 상태: {currentWaveLevel.label} ({latest?.wave_height?.toFixed(1)}m)
            </div>
          )}

          {/* Observation metrics - reflects queried date range */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            <MetricCard
              label={isCurrentPeriod ? "현재 유의파고" : "마지막 관측 파고"}
              value={latest?.wave_height != null ? latest.wave_height.toFixed(2) : "N/A"}
              unit="m"
              description={`${latest?.datetime ?? ""} 관측값. 상위 1/3 파고의 평균`}
            />
            <MetricCard
              label="최대 유의파고"
              value={rangeStats.maxWave != null ? rangeStats.maxWave.toFixed(2) : "N/A"}
              unit="m"
              description={`조회기간 (${periodLabel}) 내 최대 유의파고`}
            />
            <MetricCard
              label="평균 유의파고"
              value={rangeStats.avgWave != null ? rangeStats.avgWave.toFixed(2) : "N/A"}
              unit="m"
              description={`조회기간 (${periodLabel}) 내 평균 유의파고`}
            />
            <MetricCard
              label={isCurrentPeriod ? "현재 풍속" : "평균 풍속"}
              value={
                isCurrentPeriod
                  ? (latest?.wind_speed != null ? latest.wind_speed.toFixed(1) : "N/A")
                  : (rangeStats.avgWind != null ? rangeStats.avgWind.toFixed(1) : "N/A")
              }
              unit="m/s"
              description={isCurrentPeriod ? "해양부이 10분 평균 풍속" : `조회기간 평균 풍속 (최대 ${rangeStats.maxWind?.toFixed(1) ?? "-"} m/s)`}
            />
            <MetricCard
              label="수온"
              value={latest?.water_temp != null ? latest.water_temp.toFixed(1) : "N/A"}
              unit="°C"
              description={`${latest?.datetime ?? ""} 해수면 부근 수온`}
            />
          </div>

          {/* Period info + missing data */}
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
            {interpolatedCount > 0 && (
              <span className="inline-flex items-center gap-1 rounded bg-yellow-100 px-2 py-0.5 text-xs font-medium text-yellow-700">
                결측 {interpolatedCount}건 (선형보간 적용)
              </span>
            )}
            {remainingNull > 0 && (
              <span className="inline-flex items-center gap-1 rounded bg-red-100 px-2 py-0.5 text-xs font-medium text-red-700">
                보간 불가 {remainingNull}건
              </span>
            )}
            {!isCurrentPeriod && (
              <span className="inline-flex items-center gap-1 rounded bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-500">
                과거 데이터 조회
              </span>
            )}
          </div>

          {/* Prediction section */}
          {pred && !pred.error && (
            <>
              {/* Accuracy metrics */}
              <div className="rounded-lg border border-gray-200 bg-white p-4">
                <h3 className="mb-3 text-sm font-semibold text-gray-800">
                  AI 검증 결과 (과거 데이터로 모델 정확도 확인)
                </h3>
                <div className="grid grid-cols-3 gap-3 sm:grid-cols-6">
                  {(["6h", "12h", "24h"] as const).map((h) => {
                    const mae = retroMae[h];
                    const mape = retroMapes[h];
                    const hLabel = h === "6h" ? "6시간" : h === "12h" ? "12시간" : "24시간";
                    return [
                      <MetricCard
                        key={`mape-${h}`}
                        label={`${hLabel} 오차율`}
                        value={mape != null ? mape.toFixed(1) : "N/A"}
                        unit="%"
                        grade={mape != null ? waveMapeGrade(mape) : undefined}
                        subValue={mae != null ? `MAE ${mae.toFixed(3)}m` : undefined}
                        description={`${hLabel} 예보의 파고 범위 대비 평균 오차 비율`}
                      />,
                      <MetricCard
                        key={`mae-${h}`}
                        label={`${hLabel} MAE`}
                        value={mae?.toFixed(3) ?? "N/A"}
                        unit="m"
                        grade={mae != null ? waveMaeGrade(mae) : undefined}
                        description={`${hLabel} 전 예측과 실제 관측의 평균 절대 오차`}
                      />,
                    ];
                  })}
                </div>
                <p className="mt-2 text-xs text-gray-400">
                  오차율: 관측 파고 범위 대비 평균 오차 비율 (낮을수록 정확) | MAE: 절대 오차 (0.2m 이하 양호)
                </p>
              </div>

              {/* Horizon selector */}
              <div className="flex items-center gap-2">
                <span className="text-sm font-medium text-gray-700">예보 기간 선택:</span>
                {(["6h", "12h", "24h"] as Horizon[]).map((h) => (
                  <button
                    key={h}
                    onClick={() => setHorizon(h)}
                    className={`rounded-lg px-3 py-1.5 text-sm font-medium transition-colors ${
                      horizon === h
                        ? "text-white shadow-sm"
                        : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                    }`}
                    style={horizon === h ? { backgroundColor: HORIZON_COLORS[h] } : undefined}
                  >
                    {h === "6h" ? "6시간" : h === "12h" ? "12시간" : "24시간"}
                  </button>
                ))}
                <span className="ml-2 text-xs text-gray-400">
                  예보 기간이 짧을수록 정확도가 높습니다
                </span>
              </div>

              {/* Unified prediction chart */}
              {(() => {
                const { traces, errorBands, vrects, xRange } = buildPredictionChart();
                return (
                  <>
                    <div className="rounded-lg border border-gray-200 bg-white p-2">
                      <div className="mb-2 flex flex-wrap gap-3 px-2 text-xs text-gray-500">
                        <span>실선 = 관측값</span>
                        <span>점선 = 과거 검증 예보</span>
                        <span>대시선 = 미래 예보</span>
                        <span>음영 = 예보 불확실성 범위</span>
                      </div>
                      <OceanChart
                        traces={traces}
                        yTitle="유의파고 (m)"
                        y2Title="풍속 (m/s)"
                        nowLine={nowTime ?? undefined}
                        errorBands={errorBands}
                        vrects={vrects}
                        xRange={xRange}
                      />
                    </div>
                  </>
                );
              })()}

              {/* Forecast details */}
              <details className="rounded-lg border border-gray-200 bg-white">
                <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-gray-700 hover:bg-gray-50">
                  예보 데이터 상세 보기 ({horizon === "6h" ? "6시간" : horizon === "12h" ? "12시간" : "24시간"})
                </summary>
                <div className="border-t border-gray-100 p-4">
                  {future.length > 0 && (
                    <>
                      <h4 className="mb-2 text-sm font-semibold text-gray-800">
                        향후 {horizon === "6h" ? "6시간" : horizon === "12h" ? "12시간" : "24시간"} 예보
                      </h4>
                      <div className="max-h-60 overflow-auto">
                        <table className="w-full text-left text-sm">
                          <thead className="sticky top-0 bg-gray-50 text-gray-600">
                            <tr>
                              <th className="px-3 py-2">시간</th>
                              <th className="px-3 py-2">예보 파고 (m)</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-gray-100">
                            {future.map((p, i) => (
                              <tr key={i} className="hover:bg-gray-50">
                                <td className="whitespace-nowrap px-3 py-1.5">{p.datetime}</td>
                                <td className="px-3 py-1.5">{p.pred.toFixed(3)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </>
                  )}

                  {retro.length > 0 && (
                    <>
                      <hr className="my-3" />
                      <h4 className="mb-2 text-sm font-semibold text-gray-800">
                        과거 검증 결과 &mdash; MAE: {retroMae[horizon]?.toFixed(3) ?? "N/A"} m
                      </h4>
                      <p className="mb-2 text-xs text-gray-400">
                        과거 관측 데이터에 대해 모델이 얼마나 정확하게 예측했는지 보여줍니다.
                      </p>
                      <div className="max-h-60 overflow-auto">
                        <table className="w-full text-left text-sm">
                          <thead className="sticky top-0 bg-gray-50 text-gray-600">
                            <tr>
                              <th className="px-3 py-2">시간</th>
                              <th className="px-3 py-2">예측 (m)</th>
                              <th className="px-3 py-2">실측 (m)</th>
                              <th className="px-3 py-2">오차 (m)</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-gray-100">
                            {retro.slice(-48).map((p: PredictionPoint, i: number) => (
                              <tr key={i} className="hover:bg-gray-50">
                                <td className="whitespace-nowrap px-3 py-1.5">{p.datetime}</td>
                                <td className="px-3 py-1.5">{p.pred.toFixed(3)}</td>
                                <td className="px-3 py-1.5">{p.actual?.toFixed(3) ?? "-"}</td>
                                <td className="px-3 py-1.5">
                                  {p.actual != null ? (p.pred - p.actual).toFixed(3) : "-"}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </>
                  )}
                </div>
              </details>
            </>
          )}

          {/* Fallback: observation-only chart when no prediction */}
          {(!pred || pred.error) && (
            <>
              {hasModel && isCurrentPeriod && prediction && !prediction.available && !predLoading && (
                <div className="rounded-lg border border-yellow-200 bg-yellow-50 p-3 text-sm text-yellow-700">
                  AI 예측 서버에 연결할 수 없습니다. 관측 데이터만 표시합니다.
                </div>
              )}
              <div className="rounded-lg border border-gray-200 bg-white p-2">
                <OceanChart
                  traces={[
                    {
                      x: data.map((d) => d.datetime),
                      y: data.map((d) => d.wave_height),
                      name: "유의파고 (m)",
                      color: "#1f77b4",
                      width: 2,
                    },
                    {
                      x: data.map((d) => d.datetime),
                      y: data.map((d) => d.wind_speed),
                      name: "풍속 (m/s)",
                      color: "#e67e22",
                      dash: "dot",
                      width: 1.5,
                      yaxis: "y2",
                    },
                  ]}
                  yTitle="유의파고 (m)"
                  y2Title="풍속 (m/s)"
                  nowLine={isCurrentPeriod ? (nowTime ?? undefined) : undefined}
                />
              </div>
            </>
          )}

          {/* Data summary (always shown) */}
          <details className="rounded-lg border border-gray-200 bg-white">
            <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-gray-700 hover:bg-gray-50">
              관측 데이터 상세 보기 ({data.length}건)
            </summary>
            <div className="max-h-80 overflow-auto border-t border-gray-100">
              <table className="w-full text-left text-sm">
                <thead className="sticky top-0 bg-gray-50 text-gray-600">
                  <tr>
                    <th className="px-3 py-2">시간</th>
                    <th className="px-3 py-2">유의파고 (m)</th>
                    <th className="px-3 py-2">최대파고 (m)</th>
                    <th className="px-3 py-2">풍속 (m/s)</th>
                    <th className="px-3 py-2">풍향 (°)</th>
                    <th className="px-3 py-2">수온 (°C)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {[...data].reverse().slice(0, 120).map((d, i) => (
                    <tr key={i} className="hover:bg-gray-50">
                      <td className="whitespace-nowrap px-3 py-1.5">{d.datetime}</td>
                      <td className="px-3 py-1.5">{d.wave_height?.toFixed(2) ?? "-"}</td>
                      <td className="px-3 py-1.5">{d.max_wave?.toFixed(2) ?? "-"}</td>
                      <td className="px-3 py-1.5">{d.wind_speed?.toFixed(1) ?? "-"}</td>
                      <td className="px-3 py-1.5">{d.wind_dir?.toFixed(0) ?? "-"}</td>
                      <td className="px-3 py-1.5">{d.water_temp?.toFixed(1) ?? "-"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}

      {!loading && !error && data.length === 0 && (
        <p className="text-gray-500">선택한 관측소의 데이터가 없습니다. 다른 관측소를 선택해 주세요.</p>
      )}
    </div>
  );
}
