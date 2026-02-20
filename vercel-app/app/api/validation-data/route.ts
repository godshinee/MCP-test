import { NextRequest, NextResponse } from "next/server";

const KHOA_KEY = process.env.KHOA_API_KEY ?? "OZ3cPtCZSsm1lOx0XIdpEg==";

/**
 * GET /api/validation-data?lat=36.5&lon=126.3&date=20260218
 *
 * TideBED API 실시간 프록시
 * - 지정 좌표로 KHOA TideBED API 호출
 * - 10분 간격으로 다운샘플링하여 반환
 * - meta (기준항, 격자좌표, 조화상수 등) 포함
 */
export async function GET(req: NextRequest) {
  const lat = req.nextUrl.searchParams.get("lat");
  const lon = req.nextUrl.searchParams.get("lon");
  const date = req.nextUrl.searchParams.get("date");

  if (!lat || !lon || !date) {
    return NextResponse.json(
      { error: "lat, lon, date required (e.g. ?lat=36.5&lon=126.3&date=20260218)" },
      { status: 400 }
    );
  }

  try {
    const url = new URL("http://www.khoa.go.kr/api/oceangrid/tideBedPre/search.do");
    url.searchParams.set("ServiceKey", KHOA_KEY);
    url.searchParams.set("ObsLat", lat);
    url.searchParams.set("ObsLon", lon);
    url.searchParams.set("Date", date);
    url.searchParams.set("ResultType", "json");

    const resp = await fetch(url.toString(), {
      signal: AbortSignal.timeout(20000),
    });

    if (!resp.ok) {
      return NextResponse.json(
        { error: `KHOA API returned ${resp.status}` },
        { status: 502 }
      );
    }

    const json = await resp.json();
    const result = json?.result;

    if (!result || result.error) {
      return NextResponse.json(
        { error: result?.error?.message ?? "TideBED API error (quota?)" },
        { status: 502 }
      );
    }

    const meta = result.meta ?? {};
    const data: Array<Record<string, string>> = result.data ?? [];

    if (data.length === 0) {
      return NextResponse.json(
        { error: "No data returned (check coordinates or quota)" },
        { status: 404 }
      );
    }

    // 10분 간격 다운샘플링 (1441→144 rows)
    const sampled: Array<{
      obs_time: string;
      obs_level: number;
      tide_time: string;
      tide_level: number;
    }> = [];

    for (let i = 0; i < data.length; i += 10) {
      const row = data[i];
      const obs_level = parseFloat(row.obs_level);
      const tide_level = parseFloat(row.tide_level);
      if (isNaN(obs_level) || isNaN(tide_level)) continue;
      sampled.push({
        obs_time: row.obs_time ?? "",
        obs_level,
        tide_time: row.tide_time ?? "",
        tide_level,
      });
    }

    return NextResponse.json({
      lat: parseFloat(lat),
      lon: parseFloat(lon),
      date,
      meta: {
        reference_station: meta.reference_station ?? "?",
        tide_lat: meta.tide_lat ?? lat,
        tide_lon: meta.tide_lon ?? lon,
        obs_lat: meta.obs_lat ?? lat,
        obs_lon: meta.obs_lon ?? lon,
        req_cnt: meta.obs_last_req_cnt ?? "?",
      },
      count: sampled.length,
      data: sampled,
    });
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : "Unknown error";
    return NextResponse.json({ error: msg }, { status: 500 });
  }
}
