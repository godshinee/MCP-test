"use client";

interface Station {
  id: string;
  name: string;
}

interface StationSelectProps {
  label: string;
  stations: Station[];
  value: string;
  onChange: (id: string) => void;
}

export default function StationSelect({ label, stations, value, onChange }: StationSelectProps) {
  return (
    <div>
      <label className="mb-1 block text-sm font-medium text-gray-700">{label}</label>
      <select
        className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        {stations.map((s) => (
          <option key={s.id} value={s.id}>
            {s.name} ({s.id})
          </option>
        ))}
      </select>
    </div>
  );
}
