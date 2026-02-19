"use client";

import { useEffect } from "react";
import WaveTab from "./WaveTab";
import TideTab from "./TideTab";

export interface ModalStation {
  id: string;
  name: string;
  type: "wave" | "tide";
}

interface StationModalProps {
  station: ModalStation;
  onClose: () => void;
}

export default function StationModal({ station, onClose }: StationModalProps) {
  // ESC 키로 닫기
  useEffect(() => {
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", handleKey);
    return () => document.removeEventListener("keydown", handleKey);
  }, [onClose]);

  // body scroll lock
  useEffect(() => {
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = "";
    };
  }, []);

  return (
    <div className="fixed inset-0 z-[500] flex items-center justify-center">
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-black/50"
        onClick={onClose}
      />

      {/* Modal panel */}
      <div className="relative z-10 flex flex-col bg-white
        w-full h-full
        sm:w-[95vw] sm:max-w-6xl sm:h-[90vh] sm:rounded-2xl sm:shadow-2xl
        overflow-hidden"
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-gray-200 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2">
            <span
              className={`inline-block h-3 w-3 rounded-full ${
                station.type === "wave" ? "bg-blue-500" : "bg-emerald-500"
              }`}
            />
            <h2 className="text-lg font-bold text-gray-900">
              {station.name}
            </h2>
            <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-500">
              {station.type === "wave" ? "파고" : "조위"}
            </span>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-600 transition-colors"
            aria-label="닫기"
          >
            <svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24"
              fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto px-2 py-4 sm:px-4">
          {station.type === "wave" ? (
            <WaveTab initialStationId={station.id} />
          ) : (
            <TideTab initialStationId={station.id} />
          )}
        </div>
      </div>
    </div>
  );
}
