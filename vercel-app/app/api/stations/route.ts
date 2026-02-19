import { NextResponse } from "next/server";

const PREDICTION_API_URL = process.env.PREDICTION_API_URL ?? "";

export async function GET() {
  if (!PREDICTION_API_URL) {
    return NextResponse.json(
      { error: "PREDICTION_API_URL not configured" },
      { status: 500 }
    );
  }

  try {
    const resp = await fetch(`${PREDICTION_API_URL}/stations`, {
      signal: AbortSignal.timeout(5000),
      headers: { "bypass-tunnel-reminder": "true" },
    });

    if (!resp.ok) {
      return NextResponse.json(
        { error: `Prediction API returned ${resp.status}` },
        { status: 502 }
      );
    }

    const data = await resp.json();
    return NextResponse.json(data, {
      headers: { "Cache-Control": "s-maxage=3600, stale-while-revalidate=600" },
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 502 });
  }
}
