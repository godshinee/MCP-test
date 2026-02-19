import { NextRequest, NextResponse } from "next/server";
import type { WaveDataPoint } from "@/lib/types";

const KMA_API_KEY = process.env.KMA_API_KEY ?? "";
const KMA_BUOY_URL = "https://apihub.kma.go.kr/api/typ01/url/kma_buoy2.php";
const PREDICTION_API_URL = process.env.PREDICTION_API_URL ?? "";

// kma_buoy2 CSV column order
const RAW_COLUMNS = [
  "TM", "STN", "WD1", "WS1", "WS1_GST", "WD2", "WS2", "WS2_GST",
  "PA", "HM", "TA", "TW", "WH_MAX", "WH_SIG", "WH_AVE", "WP", "WO",
];

const MISSING_VALUES = new Set([-99, -999, 9999.9, -99.0]);

function parseKMAResponse(text: string, stationId: string): WaveDataPoint[] {
  const results: WaveDataPoint[] = [];

  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#") || trimmed.startsWith("=")) continue;

    const parts = trimmed.split(",").map((s) => s.trim());
    if (parts.length < RAW_COLUMNS.length) continue;

    // Check first field is a numeric timestamp
    if (!/^\d+$/.test(parts[0])) continue;

    // Filter by station
    if (parts[1] !== stationId) continue;

    const get = (idx: number): number | null => {
      const val = parseFloat(parts[idx]);
      if (isNaN(val) || MISSING_VALUES.has(val)) return null;
      return val;
    };

    // Parse timestamp: YYYYMMDDHHMI
    const tm = parts[0];
    const datetime = `${tm.slice(0, 4)}-${tm.slice(4, 6)}-${tm.slice(6, 8)} ${tm.slice(8, 10)}:${tm.slice(10, 12)}:00`;

    results.push({
      datetime,
      wave_height: get(13),  // WH_SIG
      max_wave: get(12),     // WH_MAX
      wind_speed: get(3),    // WS1
      wind_dir: get(2),      // WD1
      wave_period: get(15),  // WP
      water_temp: get(11),   // TW
    });
  }

  return results;
}

/** Try FastAPI DB endpoint first */
async function tryFastAPIDB(
  station: string,
  hours: number,
  startDate?: string | null,
  endDate?: string | null,
): Promise<WaveDataPoint[] | null> {
  if (!PREDICTION_API_URL) return null;

  try {
    let url = `${PREDICTION_API_URL}/wave/data?station=${station}`;
    if (startDate) {
      // Convert YYYYMMDD → YYYY-MM-DD
      const start = `${startDate.slice(0, 4)}-${startDate.slice(4, 6)}-${startDate.slice(6, 8)}`;
      url += `&start=${start}`;
      if (endDate) {
        const end = `${endDate.slice(0, 4)}-${endDate.slice(4, 6)}-${endDate.slice(6, 8)}`;
        url += `&end=${end}`;
      }
    } else {
      url += `&hours=${hours}`;
    }

    const resp = await fetch(url, {
      signal: AbortSignal.timeout(5000),
      headers: { "bypass-tunnel-reminder": "true" },
    });
    if (!resp.ok) return null;

    const json = await resp.json();
    if (json.error || !Array.isArray(json) || json.length === 0) return null;

    return json as WaveDataPoint[];
  } catch {
    return null;
  }
}

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const station = searchParams.get("station") ?? "22108";
  const hours = parseInt(searchParams.get("hours") ?? "120", 10);
  const startDate = searchParams.get("start_date"); // YYYYMMDD format
  const endDate = searchParams.get("end_date"); // YYYYMMDD format

  // 1차: FastAPI DB 조회 시도
  const dbData = await tryFastAPIDB(station, hours, startDate, endDate);
  if (dbData && dbData.length > 0) {
    return NextResponse.json(dbData, {
      headers: {
        "Cache-Control": "s-maxage=600, stale-while-revalidate=300",
        "X-Data-Source": "db",
      },
    });
  }

  // 2차: KMA API fallback
  if (!KMA_API_KEY) {
    return NextResponse.json({ error: "KMA_API_KEY not configured" }, { status: 500 });
  }

  const kstOffset = 9 * 60 * 60 * 1000;

  const fmt = (d: Date) =>
    d.getUTCFullYear().toString() +
    (d.getUTCMonth() + 1).toString().padStart(2, "0") +
    d.getUTCDate().toString().padStart(2, "0") +
    d.getUTCHours().toString().padStart(2, "0") +
    d.getUTCMinutes().toString().padStart(2, "0");

  let tm1: string;
  let tm2: string;

  if (startDate && /^\d{8}$/.test(startDate)) {
    tm1 = startDate + "0000";
    if (endDate && /^\d{8}$/.test(endDate)) {
      tm2 = endDate + "2359";
    } else {
      // Default: startDate + hours
      const start = new Date(Date.UTC(
        parseInt(startDate.slice(0, 4)),
        parseInt(startDate.slice(4, 6)) - 1,
        parseInt(startDate.slice(6, 8))
      ));
      const end = new Date(start.getTime() + hours * 60 * 60 * 1000);
      tm2 = fmt(end);
    }
  } else {
    // Default: recent hours from now
    const now = new Date();
    const kstNow = new Date(now.getTime() + kstOffset);
    const kstStart = new Date(kstNow.getTime() - hours * 60 * 60 * 1000);
    tm1 = fmt(kstStart);
    tm2 = fmt(kstNow);
  }

  const url = `${KMA_BUOY_URL}?tm1=${tm1}&tm2=${tm2}&stn=${station}&authKey=${KMA_API_KEY}`;

  try {
    const resp = await fetch(url, { signal: AbortSignal.timeout(30000) });
    if (!resp.ok) {
      return NextResponse.json(
        { error: `KMA API returned ${resp.status}` },
        { status: 502 }
      );
    }

    const text = await resp.text();
    const data = parseKMAResponse(text, station);

    // Fire-and-forget: DB에 저장
    if (PREDICTION_API_URL && data.length > 0) {
      fetch(`${PREDICTION_API_URL}/wave/save-observations`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "bypass-tunnel-reminder": "true" },
        body: JSON.stringify({ station_id: station, records: data }),
        signal: AbortSignal.timeout(10000),
      }).catch(() => {});
    }

    return NextResponse.json(data, {
      headers: {
        "Cache-Control": "s-maxage=600, stale-while-revalidate=300",
        "X-Data-Source": "api",
      },
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 502 });
  }
}
