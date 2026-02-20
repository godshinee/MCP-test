"use client";

import dynamic from "next/dynamic";
import type { MapStation } from "./MapView";
import type { ValidationStation } from "./ValidationModal";

const MapView = dynamic(() => import("./MapView"), {
  ssr: false,
  loading: () => (
    <div
      className="flex items-center justify-center rounded-lg bg-gray-50 text-gray-400"
      style={{ height: "calc(100vh - 220px)", minHeight: "400px" }}
    >
      <div className="flex flex-col items-center gap-2">
        <svg className="h-8 w-8 animate-spin" viewBox="0 0 24 24" fill="none">
          <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" className="opacity-25" />
          <path d="M4 12a8 8 0 018-8" stroke="currentColor" strokeWidth="3" strokeLinecap="round" className="opacity-75" />
        </svg>
        지도 로딩 중...
      </div>
    </div>
  ),
});

interface MapViewWrapperProps {
  onStationClick: (station: MapStation) => void;
  onGridClick?: (station: ValidationStation) => void;
}

export default function MapViewWrapper({ onStationClick, onGridClick }: MapViewWrapperProps) {
  return <MapView onStationClick={onStationClick} onGridClick={onGridClick} />;
}
