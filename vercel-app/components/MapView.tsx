"use client";

import { useState, useMemo, useCallback, useRef } from "react";
import L from "leaflet";
import { MapContainer, TileLayer, Marker, Tooltip } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import {
  WAVE_STATIONS,
  TIDE_STATIONS,
  MODEL_WAVE_STATIONS,
  MODEL_TIDE_STATIONS,
} from "@/lib/stations";

// Placeholder 좌표를 가진 파고 관측소 제외
const EXCLUDED_WAVE_IDS = new Set([
  "22191", "22192", "22193", "22299", "22300",
  "22301", "22302", "22304", "22305", "22309",
]);

export interface MapStation {
  id: string;
  name: string;
  type: "wave" | "tide";
}

interface MapViewProps {
  onStationClick: (station: MapStation) => void;
}

// --- Live data cache for tooltips ---
interface LiveValue {
  value: string; // e.g. "324.5cm" or "1.2m"
  time: string;  // e.g. "10:00"
}

function makeIcon(type: "wave" | "tide", hasModel: boolean): L.DivIcon {
  const color = type === "wave" ? "#3b82f6" : "#10b981";
  const size = hasModel ? 18 : 14;
  const ring = hasModel
    ? `box-shadow:0 0 0 3px #f59e0b,0 2px 6px rgba(0,0,0,0.3);`
    : `box-shadow:0 2px 4px rgba(0,0,0,0.3);`;

  return L.divIcon({
    className: "",
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
    html: `<div style="
      width:${size}px;height:${size}px;border-radius:50%;
      background:${color};border:2px solid white;
      ${ring}cursor:pointer;
    "></div>`,
  });
}

export default function MapView({ onStationClick }: MapViewProps) {
  const [showWave, setShowWave] = useState(true);
  const [showTide, setShowTide] = useState(true);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");

  // Live data cache: stationKey -> LiveValue | "loading" | "error"
  const [liveCache, setLiveCache] = useState<Record<string, LiveValue | "loading" | "error">>({});
  const fetchingRef = useRef<Set<string>>(new Set());

  const waveStations = useMemo(
    () => WAVE_STATIONS.filter((s) => !EXCLUDED_WAVE_IDS.has(s.id)),
    [],
  );

  const waveIcon = useMemo(() => makeIcon("wave", false), []);
  const waveModelIcon = useMemo(() => makeIcon("wave", true), []);
  const tideIcon = useMemo(() => makeIcon("tide", false), []);
  const tideModelIcon = useMemo(() => makeIcon("tide", true), []);

  // --- Dropdown search ---
  const allStations = useMemo(() => {
    const wave = waveStations.map((s) => ({
      id: s.id, name: s.name, type: "wave" as const,
      hasModel: MODEL_WAVE_STATIONS.has(s.id),
    }));
    const tide = TIDE_STATIONS.map((s) => ({
      id: s.id, name: s.name, type: "tide" as const,
      hasModel: MODEL_TIDE_STATIONS.has(s.id),
    }));
    return [...tide, ...wave];
  }, [waveStations]);

  const filteredStations = useMemo(() => {
    if (!searchQuery.trim()) return allStations;
    const q = searchQuery.trim().toLowerCase();
    return allStations.filter(
      (s) => s.name.toLowerCase().includes(q) || s.id.toLowerCase().includes(q),
    );
  }, [allStations, searchQuery]);

  // --- Lazy live data fetch on hover ---
  const fetchLiveData = useCallback(
    (stationId: string, type: "wave" | "tide") => {
      const key = `${type}-${stationId}`;
      // Check via ref to avoid stale closure issues
      if (fetchingRef.current.has(key)) return;
      // Check via setState prev to avoid dependency on liveCache
      setLiveCache((prev) => {
        if (prev[key]) return prev; // already fetched
        // Mark as loading and kick off fetch
        fetchingRef.current.add(key);
        (async () => {
          try {
            if (type === "tide") {
              const resp = await fetch(`/api/tide-data?station=${stationId}&days=1`);
              if (!resp.ok) throw new Error();
              const data = await resp.json();
              if (Array.isArray(data) && data.length > 0) {
                const withLevel = data.filter((d: { tide_level: number | null }) => d.tide_level != null);
                const last = withLevel[withLevel.length - 1];
                if (last) {
                  const time = last.datetime?.split(" ")[1]?.slice(0, 5) ?? "";
                  setLiveCache((p) => ({
                    ...p,
                    [key]: { value: `${last.tide_level.toFixed(0)}cm`, time },
                  }));
                  return;
                }
              }
            } else {
              const resp = await fetch(`/api/wave-data?station=${stationId}&hours=6`);
              if (!resp.ok) throw new Error();
              const data = await resp.json();
              if (Array.isArray(data) && data.length > 0) {
                const last = data[data.length - 1];
                const waveH = last.wave_height ?? last.significant_wave_height;
                if (waveH != null) {
                  const time = last.datetime?.split(" ")[1]?.slice(0, 5) ?? last.time?.slice(0, 5) ?? "";
                  setLiveCache((p) => ({
                    ...p,
                    [key]: { value: `${Number(waveH).toFixed(1)}m`, time },
                  }));
                  return;
                }
              }
            }
            setLiveCache((p) => ({ ...p, [key]: "error" }));
          } catch {
            setLiveCache((p) => ({ ...p, [key]: "error" }));
          }
        })();
        return { ...prev, [key]: "loading" };
      });
    },
    [],
  );

  const getLiveLabel = (stationId: string, type: "wave" | "tide"): string | null => {
    const key = `${type}-${stationId}`;
    const val = liveCache[key];
    if (!val) return null;
    if (val === "loading") return "...";
    if (val === "error") return null;
    return `${val.value} (${val.time})`;
  };

  return (
    <div className="relative w-full" style={{ height: "calc(100vh - 220px)", minHeight: "400px" }}>
      <MapContainer
        center={[36.0, 127.5]}
        zoom={7}
        className="h-full w-full rounded-xl z-0"
        scrollWheelZoom={true}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OSM</a>'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />

        {/* 파고 마커 */}
        {showWave &&
          waveStations.map((s) => (
            <Marker
              key={`wave-${s.id}`}
              position={[s.lat, s.lon]}
              icon={MODEL_WAVE_STATIONS.has(s.id) ? waveModelIcon : waveIcon}
              eventHandlers={{
                click: () => onStationClick({ id: s.id, name: s.name, type: "wave" }),
                mouseover: () => fetchLiveData(s.id, "wave"),
              }}
            >
              <Tooltip
                direction="top"
                offset={[0, -10]}
                className="station-tooltip"
              >
                <div className="flex flex-col gap-0.5">
                  <div>
                    <span className="font-medium">{s.name}</span>
                    <span className="text-gray-400 ml-1 text-[10px]">파고</span>
                    {MODEL_WAVE_STATIONS.has(s.id) && (
                      <span className="ml-1 text-amber-600 text-[10px]">AI</span>
                    )}
                  </div>
                  {getLiveLabel(s.id, "wave") && (
                    <div className="text-[11px] text-blue-600 font-semibold">
                      {getLiveLabel(s.id, "wave")}
                    </div>
                  )}
                </div>
              </Tooltip>
            </Marker>
          ))}

        {/* 조위 마커 */}
        {showTide &&
          TIDE_STATIONS.map((s) => (
            <Marker
              key={`tide-${s.id}`}
              position={[s.lat, s.lon]}
              icon={MODEL_TIDE_STATIONS.has(s.id) ? tideModelIcon : tideIcon}
              eventHandlers={{
                click: () => onStationClick({ id: s.id, name: s.name, type: "tide" }),
                mouseover: () => fetchLiveData(s.id, "tide"),
              }}
            >
              <Tooltip
                direction="top"
                offset={[0, -10]}
                className="station-tooltip"
              >
                <div className="flex flex-col gap-0.5">
                  <div>
                    <span className="font-medium">{s.name}</span>
                    <span className="text-gray-400 ml-1 text-[10px]">조위</span>
                    {MODEL_TIDE_STATIONS.has(s.id) && (
                      <span className="ml-1 text-amber-600 text-[10px]">AI</span>
                    )}
                  </div>
                  {getLiveLabel(s.id, "tide") && (
                    <div className="text-[11px] text-emerald-600 font-semibold">
                      {getLiveLabel(s.id, "tide")}
                    </div>
                  )}
                </div>
              </Tooltip>
            </Marker>
          ))}
      </MapContainer>

      {/* 관측소 검색 드롭다운 — 좌측 상단 */}
      <div className="absolute top-3 left-3 z-[400] w-64">
        <div className="relative">
          <button
            onClick={() => setSearchOpen((v) => !v)}
            className="flex w-full items-center gap-2 rounded-xl bg-white/95 shadow-lg border border-gray-200 px-3 py-2.5 text-sm text-gray-700 backdrop-blur-sm hover:bg-white transition-colors"
          >
            <svg className="h-4 w-4 text-gray-400 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
            </svg>
            <span className="truncate">관측소 검색</span>
            <svg className={`h-4 w-4 text-gray-400 ml-auto shrink-0 transition-transform ${searchOpen ? "rotate-180" : ""}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
            </svg>
          </button>

          {searchOpen && (
            <div className="absolute top-full left-0 right-0 mt-1 rounded-xl bg-white shadow-2xl border border-gray-200 overflow-hidden">
              <div className="p-2 border-b border-gray-100">
                <input
                  type="text"
                  placeholder="관측소명 또는 코드 검색..."
                  className="w-full rounded-lg border border-gray-200 px-3 py-2 text-sm focus:border-blue-400 focus:outline-none focus:ring-1 focus:ring-blue-400"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  autoFocus
                />
              </div>
              <div className="max-h-72 overflow-y-auto">
                {filteredStations.length === 0 && (
                  <div className="px-4 py-3 text-sm text-gray-400 text-center">검색 결과 없음</div>
                )}
                {filteredStations.map((s) => (
                  <button
                    key={`${s.type}-${s.id}`}
                    className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-gray-50 transition-colors"
                    onClick={() => {
                      onStationClick({ id: s.id, name: s.name, type: s.type });
                      setSearchOpen(false);
                      setSearchQuery("");
                    }}
                  >
                    <span
                      className={`inline-block h-2.5 w-2.5 rounded-full shrink-0 ${
                        s.type === "wave" ? "bg-blue-500" : "bg-emerald-500"
                      }`}
                      style={s.hasModel ? { boxShadow: "0 0 0 2px #f59e0b" } : undefined}
                    />
                    <span className="font-medium text-gray-800 truncate">{s.name}</span>
                    <span className="text-[10px] text-gray-400 shrink-0">{s.id}</span>
                    <span className={`ml-auto text-[10px] shrink-0 ${
                      s.type === "wave" ? "text-blue-500" : "text-emerald-500"
                    }`}>
                      {s.type === "wave" ? "파고" : "조위"}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* 필터 + 범례 통합 패널 */}
      <div className="absolute top-3 right-3 z-[400] rounded-xl bg-white/95 shadow-lg border border-gray-200 p-2.5 backdrop-blur-sm">
        <div className="flex flex-col gap-1.5">
          <button
            onClick={() => setShowWave((v) => !v)}
            className={`flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium transition-all ${
              showWave
                ? "bg-blue-50 text-blue-700 ring-1 ring-blue-200"
                : "text-gray-400 hover:bg-gray-50"
            }`}
          >
            <span className={`inline-block h-3 w-3 rounded-full border-2 border-white ${showWave ? "bg-blue-500 shadow-sm" : "bg-gray-300"}`}
              style={{ boxShadow: showWave ? "0 0 0 1px #3b82f6" : "0 0 0 1px #d1d5db" }} />
            파고 관측소
            <span className="ml-auto text-[10px] text-gray-400">{waveStations.length}</span>
          </button>
          <button
            onClick={() => setShowTide((v) => !v)}
            className={`flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium transition-all ${
              showTide
                ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                : "text-gray-400 hover:bg-gray-50"
            }`}
          >
            <span className={`inline-block h-3 w-3 rounded-full border-2 border-white ${showTide ? "bg-emerald-500 shadow-sm" : "bg-gray-300"}`}
              style={{ boxShadow: showTide ? "0 0 0 1px #10b981" : "0 0 0 1px #d1d5db" }} />
            조위 관측소
            <span className="ml-auto text-[10px] text-gray-400">{TIDE_STATIONS.length}</span>
          </button>
          <div className="border-t border-gray-100 mt-1 pt-1.5">
            <div className="flex items-center gap-2 px-3 py-0.5 text-[10px] text-gray-400">
              <span className="inline-block h-2.5 w-2.5 rounded-full bg-gray-300"
                style={{ boxShadow: "0 0 0 2px #f59e0b" }} />
              AI 예보 지원
            </div>
          </div>
        </div>
      </div>

      {/* 관측소 수 안내 */}
      <div className="absolute bottom-3 left-3 z-[400] rounded-lg bg-white/90 px-3 py-1.5 text-[11px] text-gray-500 shadow border border-gray-100 backdrop-blur-sm">
        관측소를 클릭하면 상세 데이터를 볼 수 있습니다
      </div>
    </div>
  );
}
