import { NextRequest, NextResponse } from "next/server";
import type { TideDataPoint } from "@/lib/types";

export const maxDuration = 30;

const KHOA_API_KEY = process.env.KHOA_API_KEY ?? "";
const KHOA_BASE_URL = "https://www.khoa.go.kr/api/oceangrid";
const PREDICTION_API_URL = process.env.PREDICTION_API_URL ?? "";

function parseKHOAData(
  json: Record<string, unknown>
): { time: string; value: number }[] {
  const results: { time: string; value: number }[] = [];
  const result = json?.result as Record<string, unknown> | undefined;
  const data = result?.data as Array<Record<string, string>> | undefined;
  if (!data) return results;

  for (const item of data) {
    const datetime = item.record_time;
    const valStr = item.tide_level;
    if (!datetime || !valStr) continue;
    const val = parseFloat(valStr);
    if (isNaN(val)) continue;
    results.push({ time: datetime, value: val });
  }
  return results;
}

async function fetchDayData(
  endpoint: string,
  station: string,
  dateStr: string
): Promise<{ time: string; value: number }[]> {
  const url =
    `${KHOA_BASE_URL}/${endpoint}/search.do?ServiceKey=${encodeURIComponent(KHOA_API_KEY)}` +
    `&ObsCode=${station}&Date=${dateStr}&ResultType=json`;
  try {
    const resp = await fetch(url, { signal: AbortSignal.timeout(15000) });
    if (!resp.ok) return [];
    const json = await resp.json();
    return parseKHOAData(json);
  } catch {
    return [];
  }
}

/** Supplement DB data with KHOA tideObsPre predictions */
async function supplementKhoaPredictions(
  data: TideDataPoint[],
  station: string
): Promise<void> {
  if (!KHOA_API_KEY) return;

  // Collect unique dates from data (max 30)
  const dates = new Set<string>();
  for (const d of data) {
    const dateStr = d.datetime.slice(0, 10).replace(/-/g, "");
    dates.add(dateStr);
  }
  const sortedDates = Array.from(dates).sort().slice(0, 30);

  // Fetch predictions in parallel batches of 5
  const predAll: { time: string; value: number }[] = [];
  for (let i = 0; i < sortedDates.length; i += 5) {
    const batch = sortedDates.slice(i, i + 5);
    const results = await Promise.all(
      batch.map((dateStr) => fetchDayData("tideObsPre", station, dateStr))
    );
    for (const r of results) predAll.push(...r);
  }

  // Build prediction lookup (hourly only)
  const predMap = new Map<string, number>();
  for (const p of predAll) {
    const parts = p.time.split(" ");
    if (parts.length >= 2) {
      const timeParts = parts[1].split(":");
      if (timeParts.length >= 2 && timeParts[1] === "00") {
        predMap.set(p.time, p.value);
      }
    }
  }

  // Merge into existing data
  const existingTimes = new Set(data.map((d) => d.datetime));
  for (const d of data) {
    if (d.khoa_prediction == null) {
      d.khoa_prediction = predMap.get(d.datetime) ?? null;
    }
  }

  // Add prediction-only entries (future hours with no observation)
  for (const [predTime, predValue] of predMap) {
    if (!existingTimes.has(predTime)) {
      data.push({
        datetime: predTime,
        tide_level: null,
        khoa_prediction: predValue,
      });
    }
  }

  // Sort by datetime
  data.sort((a, b) => a.datetime.localeCompare(b.datetime));
}

/** Try FastAPI DB endpoint first */
async function tryFastAPIDB(
  station: string,
  days: number,
  startDate?: string | null,
): Promise<TideDataPoint[] | null> {
  if (!PREDICTION_API_URL) return null;

  try {
    let url = `${PREDICTION_API_URL}/tide/data?station=${station}`;
    if (startDate) {
      // Convert YYYYMMDD → YYYY-MM-DD
      const start = `${startDate.slice(0, 4)}-${startDate.slice(4, 6)}-${startDate.slice(6, 8)}`;
      // Calculate end date from start + days
      const startD = new Date(
        parseInt(startDate.slice(0, 4)),
        parseInt(startDate.slice(4, 6)) - 1,
        parseInt(startDate.slice(6, 8))
      );
      const endD = new Date(startD.getTime() + (days - 1) * 24 * 60 * 60 * 1000);
      const end = endD.getFullYear() + "-" +
        (endD.getMonth() + 1).toString().padStart(2, "0") + "-" +
        endD.getDate().toString().padStart(2, "0");
      url += `&start=${start}&end=${end}`;
    } else {
      url += `&days=${days}`;
    }

    const resp = await fetch(url, {
      signal: AbortSignal.timeout(5000),
      headers: { "bypass-tunnel-reminder": "true" },
    });
    if (!resp.ok) return null;

    const json = await resp.json();
    if (json.error || !Array.isArray(json) || json.length === 0) return null;

    return json as TideDataPoint[];
  } catch {
    return null;
  }
}

/**
 * Helper: generate YYYYMMDD strings for a date range
 */
function dateRange(base: Date, days: number): string[] {
  const result: string[] = [];
  for (let d = 0; d < days; d++) {
    const dt = new Date(base.getTime() + d * 86400000);
    result.push(
      dt.getUTCFullYear().toString() +
      (dt.getUTCMonth() + 1).toString().padStart(2, "0") +
      dt.getUTCDate().toString().padStart(2, "0")
    );
  }
  return result;
}

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const station = searchParams.get("station") ?? "DT_0001";
  const days = Math.min(parseInt(searchParams.get("days") ?? "7", 10), 30);
  const startDate = searchParams.get("start_date"); // YYYYMMDD format

  if (!KHOA_API_KEY) {
    return NextResponse.json({ error: "KHOA_API_KEY not configured" }, { status: 500 });
  }

  // Determine date range
  const kstOffset = 9 * 60 * 60 * 1000;
  let baseDate: Date;

  if (startDate && /^\d{8}$/.test(startDate)) {
    const y = parseInt(startDate.slice(0, 4));
    const m = parseInt(startDate.slice(4, 6)) - 1;
    const d = parseInt(startDate.slice(6, 8));
    baseDate = new Date(Date.UTC(y, m, d));
  } else {
    const now = new Date();
    const kstNow = new Date(now.getTime() + kstOffset);
    baseDate = new Date(Date.UTC(kstNow.getUTCFullYear(), kstNow.getUTCMonth(), kstNow.getUTCDate()));
    baseDate = new Date(baseDate.getTime() - (days - 1) * 86400000);
  }

  const dates = dateRange(baseDate, days);

  // 미래 KHOA 예측용: 내일 날짜 추가 (실측은 없지만 tideObsPre 예측은 있음, 24h분)
  const lastDate = new Date(baseDate.getTime() + (days - 1) * 86400000);
  const futurePredDates: string[] = [];
  const tomorrowDate = new Date(lastDate.getTime() + 86400000);
  futurePredDates.push(
    tomorrowDate.getUTCFullYear().toString() +
    (tomorrowDate.getUTCMonth() + 1).toString().padStart(2, "0") +
    tomorrowDate.getUTCDate().toString().padStart(2, "0")
  );

  // KHOA API 1분 단위 직접 조회 (DB는 수집용으로만 사용)
  const seen = new Set<string>();
  const allData: TideDataPoint[] = [];

  try {
    for (let i = 0; i < dates.length; i += 5) {
      const batch = dates.slice(i, i + 5);
      const results = await Promise.all(
        batch.map(async (dateStr) => {
          const [obs, pred] = await Promise.all([
            fetchDayData("tideObs", station, dateStr),
            fetchDayData("tideObsPre", station, dateStr),
          ]);
          return { obs, pred };
        })
      );

      for (const { obs, pred } of results) {
        const pMap = new Map<string, number>();
        for (const p of pred) {
          const parts = p.time.split(" ");
          if (parts.length >= 2) {
            const tp = parts[1].split(":");
            if (tp.length >= 2 && tp[1] === "00") pMap.set(p.time, p.value);
          }
        }

        for (const o of obs) {
          if (!seen.has(o.time)) {
            seen.add(o.time);
            allData.push({
              datetime: o.time,
              tide_level: o.value,
              khoa_prediction: pMap.get(o.time) ?? null,
            });
          }
        }

        for (const [pt, pv] of pMap) {
          if (!seen.has(pt)) {
            seen.add(pt);
            allData.push({ datetime: pt, tide_level: null, khoa_prediction: pv });
          }
        }
      }

      if (i + 5 < dates.length) {
        await new Promise((r) => setTimeout(r, 50));
      }
    }

    // 미래 날짜의 KHOA 예측만 추가 (tideObsPre만 요청, tideObs는 없음)
    if (futurePredDates.length > 0) {
      const futurePredResults = await Promise.all(
        futurePredDates.map((dateStr) => fetchDayData("tideObsPre", station, dateStr))
      );
      for (const predArr of futurePredResults) {
        for (const p of predArr) {
          const parts = p.time.split(" ");
          if (parts.length >= 2) {
            const tp = parts[1].split(":");
            if (tp.length >= 2 && tp[1] === "00" && !seen.has(p.time)) {
              seen.add(p.time);
              allData.push({ datetime: p.time, tide_level: null, khoa_prediction: p.value });
            }
          }
        }
      }
    }

    allData.sort((a, b) => a.datetime.localeCompare(b.datetime));

    // Fire-and-forget: DB에 저장
    if (PREDICTION_API_URL && allData.length > 0) {
      fetch(`${PREDICTION_API_URL}/tide/save-observations`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "bypass-tunnel-reminder": "true" },
        body: JSON.stringify({ obs_code: station, records: allData }),
        signal: AbortSignal.timeout(10000),
      }).catch(() => {});
    }

    return NextResponse.json(allData, {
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
