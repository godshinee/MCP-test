"use client";

import { useState } from "react";

export type GradeLevel = "excellent" | "good" | "fair" | "poor";

const GRADE_STYLES: Record<GradeLevel, { bg: string; border: string; text: string; label: string }> = {
  excellent: { bg: "bg-blue-50", border: "border-blue-200", text: "text-blue-700", label: "매우 정확" },
  good:      { bg: "bg-green-50", border: "border-green-200", text: "text-green-700", label: "정확" },
  fair:      { bg: "bg-yellow-50", border: "border-yellow-200", text: "text-yellow-700", label: "보통" },
  poor:      { bg: "bg-red-50", border: "border-red-200", text: "text-red-700", label: "부정확" },
};

interface MetricCardProps {
  label: string;
  value: string;
  unit?: string;
  description?: string;
  grade?: GradeLevel;
  subValue?: string;
}

export default function MetricCard({ label, value, unit, description, grade, subValue }: MetricCardProps) {
  const [showDesc, setShowDesc] = useState(false);
  const style = grade ? GRADE_STYLES[grade] : null;

  return (
    <div
      className={`rounded-xl border p-4 shadow-sm ${description ? "cursor-pointer" : ""} ${
        style ? `${style.bg} ${style.border}` : "border-gray-200 bg-white"
      }`}
      onClick={() => description && setShowDesc(!showDesc)}
    >
      <p className="text-sm text-gray-500">{label}</p>
      <p className={`mt-1 text-2xl font-semibold ${style ? style.text : "text-gray-900"}`}>
        {value}
        {unit && <span className="ml-1 text-base font-normal text-gray-400">{unit}</span>}
      </p>
      {style && (
        <span className={`mt-1 inline-block rounded-full px-2 py-0.5 text-xs font-medium ${style.bg} ${style.text}`}>
          {style.label}
        </span>
      )}
      {subValue && (
        <p className="mt-1 text-xs text-gray-400">{subValue}</p>
      )}
      {description && showDesc && (
        <p className="mt-2 text-xs leading-relaxed text-gray-400">{description}</p>
      )}
    </div>
  );
}
