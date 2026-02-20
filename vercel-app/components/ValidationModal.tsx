"use client";

import { useEffect, useState, useMemo } from "react";
import dynamic from "next/dynamic";
import { TIDE_STATIONS } from "@/lib/stations";

const Plot = dynamic(() => import("react-plotly.js"), { ssr: false });

// ── Types ──────────────────────────────────────────────────────────
export interface GridClickInfo {
  lat: number;
  lon: number;
}

interface TideBedRow {
  obs_time: string;
  obs_level: number;
  tide_time: string;
  tide_level: number;
}

interface TideBedMeta {
  reference_station: string;
  tide_lat: string;
  tide_lon: string;
  obs_lat: string;
  obs_lon: string;
  req_cnt: string;
}

interface NearestStation {
  id: string;
  name: string;
  lat: number;
  lon: number;
  dist: number; // km
}

interface Props {
  click: GridClickInfo;
  onClose: () => void;
}

// Haversine distance in km
function haversine(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6371;
  const dLat = ((lat2 - lat1) * Math.PI) / 180;
  const dLon = ((lon2 - lon1) * Math.PI) / 180;
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos((lat1 * Math.PI) / 180) *
      Math.cos((lat2 * Math.PI) / 180) *
      Math.sin(dLon / 2) ** 2;
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function findNearest(lat: number, lon: number): NearestStation {
  let best: NearestStation = { id: "", name: "?", lat: 0, lon: 0, dist: Infinity };
  for (const s of TIDE_STATIONS) {
    const d = haversine(lat, lon, s.lat, s.lon);
    if (d < best.dist) {
      best = { id: s.id, name: s.name, lat: s.lat, lon: s.lon, dist: d };
    }
  }
  return best;
}

function getDateOptions(): string[] {
  const dates: string[] = [];
  const now = new Date();
  for (let i = 1; i <= 3; i++) {
    const d = new Date(now);
    d.setDate(d.getDate() - i);
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    dates.push(`${y}${m}${day}`);
  }
  return dates;
}

// ── Component ──────────────────────────────────────────────────────
export default function ValidationModal({ click, onClose }: Props) {
  const dates = useMemo(() => getDateOptions(), []);
  const [selectedDate, setSelectedDate] = useState(dates[0]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<TideBedRow[] | null>(null);
  const [meta, setMeta] = useState<TideBedMeta | null>(null);

  const nearest = useMemo(() => findNearest(click.lat, click.lon), [click.lat, click.lon]);

  // ESC to close
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", h);
    return () => document.removeEventListener("keydown", h);
  }, [onClose]);

  // body scroll lock
  useEffect(() => {
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = ""; };
  }, []);

  // Fetch TideBED data
  useEffect(() => {
    setLoading(true);
    setError(null);
    setData(null);
    setMeta(null);

    fetch(`/api/validation-data?lat=${click.lat.toFixed(4)}&lon=${click.lon.toFixed(4)}&date=${selectedDate}`)
      .then(async (r) => {
        const json = await r.json();
        if (!r.ok || json.error) {
          setError(json.error ?? `HTTP ${r.status}`);
          return;
        }
        setData(json.data ?? []);
        setMeta(json.meta ?? null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [click.lat, click.lon, selectedDate]);

  // Compute stats from data: TideBED (obs vs tide)
  const stats = useMemo(() => {
    if (!data || data.length === 0) return null;
    let sumAE = 0;
    let sumSE = 0;
    let sumBias = 0;
    let n = 0;
    for (const row of data) {
      const diff = row.tide_level - row.obs_level;
      sumAE += Math.abs(diff);
      sumSE += diff * diff;
      sumBias += diff;
      n++;
    }
    if (n === 0) return null;
    return {
      mae: sumAE / n,
      rmse: Math.sqrt(sumSE / n),
      bias: sumBias / n,
      n,
    };
  }, [data]);

  return (
    <div className="fixed inset-0 z-[9999] flex items-start justify-center bg-black/50 backdrop-blur-sm overflow-auto pt-4 pb-8">
      <div className="relative w-full max-w-4xl mx-4 rounded-2xl bg-white shadow-2xl">
        {/* Header */}
        <div className="sticky top-0 z-10 flex items-center justify-between rounded-t-2xl border-b border-gray-200 bg-white px-6 py-4">
          <div>
            <h2 className="text-lg font-bold text-gray-900 flex items-center gap-2">
              <span className="inline-block h-3 w-3 rounded-sm bg-red-500" />
              TideBED 격자 조회
            </h2>
            <p className="mt-0.5 text-sm text-gray-500">
              ({click.lat.toFixed(3)}N, {click.lon.toFixed(3)}E)
              {" | "}최근접 관측소: <span className="font-semibold text-emerald-600">{nearest.name}</span>
              <span className="text-gray-400 ml-1">({nearest.dist.toFixed(1)}km)</span>
            </p>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-2 text-gray-400 hover:bg-gray-100 hover:text-gray-600 transition-colors"
          >
            <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>

        <div className="px-6 py-5 space-y-6">
          {/* ── Meta info ── */}
          {meta && (
            <div className="flex flex-wrap gap-3">
              <div className="rounded-lg bg-gray-50 border border-gray-200 px-3 py-2 text-xs">
                <span className="text-gray-500">기준항:</span>{" "}
                <span className="font-semibold text-gray-800">{meta.reference_station}</span>
              </div>
              <div className="rounded-lg bg-gray-50 border border-gray-200 px-3 py-2 text-xs">
                <span className="text-gray-500">격자점:</span>{" "}
                <span className="font-mono text-gray-800">{parseFloat(meta.tide_lat).toFixed(3)}N, {parseFloat(meta.tide_lon).toFixed(3)}E</span>
              </div>
              <div className="rounded-lg bg-gray-50 border border-gray-200 px-3 py-2 text-xs">
                <span className="text-gray-500">API 사용량:</span>{" "}
                <span className="font-mono text-gray-800">{meta.req_cnt}</span>
              </div>
            </div>
          )}

          {/* ── TideBED vs AI cards ── */}
          <div className="grid grid-cols-2 gap-4">
            {/* TideBED */}
            <div className="rounded-xl border-2 border-red-300 bg-red-50 p-4">
              <div className="text-sm font-semibold text-red-600 mb-2">TideBED (KHOA 격자 천문조)</div>
              {stats ? (
                <div>
                  <div className="text-3xl font-bold text-gray-900">
                    {stats.mae.toFixed(1)}
                    <span className="text-base font-normal text-gray-500 ml-1">cm MAE</span>
                  </div>
                  <div className="mt-1 text-xs text-gray-500">
                    RMSE {stats.rmse.toFixed(1)}cm | Bias {stats.bias > 0 ? "+" : ""}{stats.bias.toFixed(1)}cm | N={stats.n}
                  </div>
                </div>
              ) : loading ? (
                <div className="text-gray-400 text-sm animate-pulse">로딩 중...</div>
              ) : (
                <div className="text-gray-400 text-sm">데이터 없음</div>
              )}
            </div>

            {/* AI */}
            <div className="rounded-xl border-2 border-blue-300 bg-blue-50 p-4">
              <div className="text-sm font-semibold text-blue-600 mb-2">
                AI (ConvLSTM)
                <span className="ml-1 text-xs font-normal text-gray-500">via {nearest.name}</span>
              </div>
              <div className="text-gray-400 text-sm">
                <p>최근접 관측소 기반 예측</p>
                <p className="mt-1 text-xs">예측 서버(prediction_server) 연동 시 비교 가능</p>
              </div>
            </div>
          </div>

          {/* ── Date selector ── */}
          <div className="flex items-center gap-3">
            <span className="text-sm font-semibold text-gray-700">날짜 선택:</span>
            <div className="flex gap-1.5">
              {dates.map((d) => (
                <button
                  key={d}
                  onClick={() => setSelectedDate(d)}
                  className={`px-3 py-1.5 text-xs rounded-lg transition-colors ${
                    selectedDate === d
                      ? "bg-red-600 text-white"
                      : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                  }`}
                >
                  {d.slice(4, 6)}/{d.slice(6, 8)}
                </button>
              ))}
            </div>
          </div>

          {/* ── Chart ── */}
          {loading && (
            <div className="flex h-80 items-center justify-center text-gray-400 text-sm">
              <svg className="h-5 w-5 animate-spin mr-2" viewBox="0 0 24 24" fill="none">
                <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" className="opacity-25" />
                <path d="M4 12a8 8 0 018-8" stroke="currentColor" strokeWidth="3" strokeLinecap="round" className="opacity-75" />
              </svg>
              TideBED API 조회 중...
            </div>
          )}

          {error && (
            <div className="flex h-80 items-center justify-center rounded-xl border border-red-200 bg-red-50 text-sm text-red-600 px-4 text-center">
              <div>
                <p className="font-semibold mb-1">TideBED API 오류</p>
                <p className="text-xs text-red-500">{error}</p>
                <p className="text-xs text-gray-400 mt-2">API 할당량 초과이거나 해역 범위 밖일 수 있습니다</p>
              </div>
            </div>
          )}

          {!loading && !error && data && data.length > 0 && (
            <div className="rounded-xl border border-gray-200 overflow-hidden">
              <Plot
                data={[
                  {
                    x: data.map((r) => r.obs_time),
                    y: data.map((r) => r.obs_level),
                    name: "기준항 천문조 (obs_level)",
                    type: "scatter" as const,
                    mode: "lines" as const,
                    line: { color: "#111827", width: 1.5 },
                  },
                  {
                    x: data.map((r) => r.tide_time),
                    y: data.map((r) => r.tide_level),
                    name: "격자점 천문조 (tide_level)",
                    type: "scatter" as const,
                    mode: "lines" as const,
                    line: { color: "#ef4444", width: 2, dash: "dot" },
                  },
                ]}
                layout={{
                  height: 360,
                  margin: { l: 55, r: 20, t: 30, b: 50 },
                  xaxis: {
                    title: { text: "시각", font: { size: 11 } },
                    tickformat: "%H:%M",
                    gridcolor: "#f3f4f6",
                  },
                  yaxis: {
                    title: { text: "조위 (cm)", font: { size: 11 } },
                    gridcolor: "#f3f4f6",
                  },
                  legend: {
                    orientation: "h" as const,
                    yanchor: "bottom" as const,
                    y: 1.02,
                    xanchor: "center" as const,
                    x: 0.5,
                    font: { size: 11 },
                  },
                  plot_bgcolor: "white",
                  paper_bgcolor: "white",
                  font: { family: "system-ui, sans-serif" },
                } as any}
                config={{ responsive: true, displayModeBar: false }}
                style={{ width: "100%" }}
              />
            </div>
          )}

          {/* ── Info ── */}
          <div className="rounded-lg bg-gray-50 px-4 py-3 text-xs text-gray-500 space-y-1">
            <p><strong>기준항 천문조 (obs)</strong>: TideBED가 사용하는 기준 관측소의 천문조위 예측값</p>
            <p><strong>격자점 천문조 (tide)</strong>: 클릭한 좌표의 격자점에 대한 KHOA 천문조위 예측값</p>
            <p>두 값의 차이가 크면 해당 격자점은 기준항과 조석 특성이 다른 지역입니다</p>
          </div>
        </div>
      </div>
    </div>
  );
}
