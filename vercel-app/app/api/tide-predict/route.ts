import { NextRequest, NextResponse } from "next/server";

export const maxDuration = 60;

const PREDICTION_API_URL = process.env.PREDICTION_API_URL ?? "http://localhost:8000";

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const station = searchParams.get("station") ?? "DT_0001";

  try {
    const resp = await fetch(
      `${PREDICTION_API_URL}/tide/predict?station=${station}`,
      {
        signal: AbortSignal.timeout(55000),
        headers: { "Bypass-Tunnel-Reminder": "true" },
      }
    );

    if (!resp.ok) {
      return NextResponse.json(
        { available: false, error: `Prediction server returned ${resp.status}` },
        { status: 200 }
      );
    }

    const data = await resp.json();
    return NextResponse.json({ available: true, ...data }, {
      headers: { "Cache-Control": "s-maxage=900, stale-while-revalidate=600" },
    });
  } catch {
    return NextResponse.json(
      { available: false, error: "Prediction server unavailable" },
      { status: 200 }
    );
  }
}
