const PREDICTION_API_URL =
  process.env.PREDICTION_API_URL ?? "http://localhost:8000";

export async function executeTool(name: string, args: Record<string, unknown>): Promise<unknown> {
  const pathMap: Record<string, { path: string; params: Record<string, string> }> = {
    getWaveData: {
      path: "/wave/data",
      params: { station: String(args.station ?? "22108"), hours: String(args.hours ?? 24) },
    },
    getTideData: {
      path: "/tide/data",
      params: { station: String(args.station ?? "DT_0001"), days: String(args.days ?? 1) },
    },
    predictWave: {
      path: "/wave/predict",
      params: { station: String(args.station ?? "22108") },
    },
    predictTide: {
      path: "/tide/predict",
      params: { station: String(args.station ?? "DT_0001") },
    },
    getStations: { path: "/stations", params: {} },
    getWaveStatistics: {
      path: "/wave/statistics",
      params: { station: String(args.station ?? "22108") },
    },
    getSystemHealth: { path: "/health", params: {} },
    getWaveDataRange: {
      path: "/wave/data",
      params: { station: String(args.station ?? "22108"), start: String(args.start ?? ""), end: String(args.end ?? "") },
    },
    getTideDataRange: {
      path: "/tide/data",
      params: { station: String(args.station ?? "DT_0001"), start: String(args.start ?? ""), end: String(args.end ?? "") },
    },
    compareTidePredictions: {
      path: "/tide/compare",
      params: { station: String(args.station ?? "DT_0001"), start: String(args.start_date ?? ""), days: String(args.days ?? 5) },
    },
    getTideRetroPrediction: {
      path: "/tide/retro-predict",
      params: { station: String(args.station ?? "DT_0001"), start: String(args.start ?? ""), end: String(args.end ?? "") },
    },
  };

  const config = pathMap[name];
  if (!config) return { error: `알 수 없는 도구: ${name}` };

  const url = new URL(config.path, PREDICTION_API_URL);
  for (const [k, v] of Object.entries(config.params)) {
    if (v) url.searchParams.set(k, v);
  }

  try {
    const resp = await fetch(url.toString(), {
      signal: AbortSignal.timeout(50000),
      headers: { "Bypass-Tunnel-Reminder": "true" },
    });
    if (!resp.ok) return { error: `서버 오류 (${resp.status})` };
    return await resp.json();
  } catch {
    return { error: "예측 서버에 연결할 수 없습니다. prediction_server가 실행 중인지 확인하세요." };
  }
}
