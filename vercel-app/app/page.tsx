"use client";

import { useState } from "react";
import WaveTab from "@/components/WaveTab";
import TideTab from "@/components/TideTab";
import MapViewWrapper from "@/components/MapViewWrapper";
import StationModal from "@/components/StationModal";
import ValidationModal from "@/components/ValidationModal";
import type { ModalStation } from "@/components/StationModal";
import type { ValidationStation } from "@/components/ValidationModal";

type View = "map" | "tide" | "wave";

export default function Home() {
  const [activeView, setActiveView] = useState<View>("map");
  const [modalStation, setModalStation] = useState<ModalStation | null>(null);
  const [validationStation, setValidationStation] = useState<ValidationStation | null>(null);

  return (
    <div className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
      {/* Header */}
      <header className="mb-6">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-blue-600 text-white text-lg">
            ~
          </div>
          <div>
            <h1 className="text-2xl font-bold text-gray-900 sm:text-3xl">
              해양 관측 대시보드
            </h1>
            <p className="mt-0.5 text-sm text-gray-500">
              기상청(KMA) 해양부이 및 해양수산부(KHOA) 조위 관측소의 실시간 데이터와 AI 예측
            </p>
          </div>
        </div>
      </header>

      {/* Info banner */}
      <div className="mb-4 rounded-lg border border-blue-100 bg-blue-50 px-4 py-3 text-sm text-blue-700">
        <strong>안내:</strong> 지도에서 관측소를 클릭하면 상세 데이터를 볼 수 있습니다.
        AI 예보가 지원되는 관측소는 <span className="font-semibold text-amber-600">노란 테두리</span>로 표시됩니다.
        {" "}<span className="text-red-600 font-semibold">빨간 사각형(■)</span>은 TideBED 격자 검증 지점입니다.
      </div>

      {/* Tab navigation */}
      <div className="mb-6 flex border-b border-gray-200">
        <button
          className={`tab-btn flex items-center gap-1.5 ${activeView === "map" ? "active" : ""}`}
          onClick={() => setActiveView("map")}
        >
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M9 20l-5.447-2.724A1 1 0 013 16.382V5.618a1 1 0 011.447-.894L9 7m0 13l6-3m-6 3V7m6 10l4.553 2.276A1 1 0 0021 18.382V7.618a1 1 0 00-.553-.894L15 4m0 13V4m0 0L9 7" />
          </svg>
          지도
        </button>
        <button
          className={`tab-btn flex items-center gap-1.5 ${activeView === "tide" ? "active" : ""}`}
          onClick={() => setActiveView("tide")}
        >
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M3 17l3-3 3 3 3-3 3 3 3-3 3 3" />
            <path strokeLinecap="round" strokeLinejoin="round" d="M3 7v4M21 7v4M12 3v4" />
          </svg>
          조위 관측
        </button>
        <button
          className={`tab-btn flex items-center gap-1.5 ${activeView === "wave" ? "active" : ""}`}
          onClick={() => setActiveView("wave")}
        >
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M3 15c2.483 0 4.345-3 6-3s3.517 3 6 3 4.345-3 6-3" />
            <path strokeLinecap="round" strokeLinejoin="round" d="M3 19c2.483 0 4.345-3 6-3s3.517 3 6 3 4.345-3 6-3" />
          </svg>
          파고 관측
        </button>
      </div>

      {/* Tab content */}
      <main>
        {activeView === "map" && (
          <MapViewWrapper
            onStationClick={(s) => setModalStation(s)}
            onGridClick={(s) => setValidationStation(s)}
          />
        )}
        {activeView === "tide" && <TideTab />}
        {activeView === "wave" && <WaveTab />}
      </main>

      {/* Station detail modal */}
      {modalStation && (
        <StationModal
          station={modalStation}
          onClose={() => setModalStation(null)}
        />
      )}

      {/* Validation modal (grid click) */}
      {validationStation && (
        <ValidationModal
          station={validationStation}
          onClose={() => setValidationStation(null)}
        />
      )}

      {/* Footer */}
      <footer className="mt-12 border-t border-gray-200 pt-4 text-center text-xs text-gray-400">
        <p>데이터 출처: 기상청 KMA (파고/풍속/수온) | 국립해양조사원 KHOA (조위/천문조 예측)</p>
        <p className="mt-1">AI 예측 모델: LSTM-Transformer (파고 6/12/24h) | ConvLSTM (조위 24h)</p>
      </footer>
    </div>
  );
}
