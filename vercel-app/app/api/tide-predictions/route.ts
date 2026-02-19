import { NextRequest, NextResponse } from "next/server";

const PREDICTION_API_URL = process.env.PREDICTION_API_URL ?? "";

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const station = searchParams.get("station") ?? "DT_0001";
  const start = searchParams.get("start") ?? "2025-01-01";
  const end = searchParams.get("end") ?? "";

  if (!PREDICTION_API_URL) {
    return NextResponse.json([]);
  }

  try {
    let url = `${PREDICTION_API_URL}/tide/prediction-history?station=${station}&start=${start}`;
    if (end) url += `&end=${end}`;

    const resp = await fetch(url, {
      signal: AbortSignal.timeout(5000),
      headers: { "Bypass-Tunnel-Reminder": "true" },
    });
    if (!resp.ok) return NextResponse.json([]);
    const data = await resp.json();
    if (data.error) return NextResponse.json([]);
    return NextResponse.json(data, {
      headers: { "Cache-Control": "s-maxage=600, stale-while-revalidate=300" },
    });
  } catch {
    return NextResponse.json([]);
  }
}
