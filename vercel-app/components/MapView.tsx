"use client";

import { useState, useMemo } from "react";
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

  const waveStations = useMemo(
    () => WAVE_STATIONS.filter((s) => !EXCLUDED_WAVE_IDS.has(s.id)),
    [],
  );

  const waveIcon = useMemo(() => makeIcon("wave", false), []);
  const waveModelIcon = useMemo(() => makeIcon("wave", true), []);
  const tideIcon = useMemo(() => makeIcon("tide", false), []);
  const tideModelIcon = useMemo(() => makeIcon("tide", true), []);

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
              }}
            >
              <Tooltip
                direction="top"
                offset={[0, -10]}
                className="station-tooltip"
              >
                <span className="font-medium">{s.name}</span>
                <span className="text-gray-400 ml-1 text-[10px]">파고</span>
                {MODEL_WAVE_STATIONS.has(s.id) && (
                  <span className="ml-1 text-amber-600 text-[10px]">AI</span>
                )}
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
              }}
            >
              <Tooltip
                direction="top"
                offset={[0, -10]}
                className="station-tooltip"
              >
                <span className="font-medium">{s.name}</span>
                <span className="text-gray-400 ml-1 text-[10px]">조위</span>
                {MODEL_TIDE_STATIONS.has(s.id) && (
                  <span className="ml-1 text-amber-600 text-[10px]">AI</span>
                )}
              </Tooltip>
            </Marker>
          ))}
      </MapContainer>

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
