import { NextRequest, NextResponse } from "next/server";

export const maxDuration = 120;

const PREDICTION_API_URL = process.env.PREDICTION_API_URL ?? "http://localhost:8000";

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const station = searchParams.get("station") ?? "DT_0001";
  const start = searchParams.get("start") ?? "";
  const end = searchParams.get("end") ?? "";

  if (!start || !end) {
    return NextResponse.json(
      { predictions: [], error: "start and end parameters required" },
      { status: 400 }
    );
  }

  try {
    const resp = await fetch(
      `${PREDICTION_API_URL}/tide/retro-predict?station=${station}&start=${start}&end=${end}`,
      {
        signal: AbortSignal.timeout(110000),
        headers: { "Bypass-Tunnel-Reminder": "true" },
      }
    );

    if (!resp.ok) {
      return NextResponse.json(
        { predictions: [], error: `Server returned ${resp.status}` },
        { status: 200 }
      );
    }

    const data = await resp.json();
    return NextResponse.json(data, {
      headers: { "Cache-Control": "s-maxage=3600, stale-while-revalidate=1800" },
    });
  } catch {
    return NextResponse.json(
      { predictions: [], error: "Prediction server unavailable" },
      { status: 200 }
    );
  }
}
