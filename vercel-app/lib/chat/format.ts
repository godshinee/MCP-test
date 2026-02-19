import { STATION_NAMES, WAVE_STATIONS, TIDE_STATIONS } from "./station-match";

function getWaveCondition(h: number): string {
  if (h < 0.5) return "매우 잔잔한";
  if (h < 1.0) return "잔잔한";
  if (h < 1.5) return "약간 거친";
  if (h < 2.0) return "거친";
  if (h < 3.0) return "매우 거친";
  return "위험한";
}

export function getWaveAdvice(max: number): string {
  if (max < 1.0) return "해상 활동에 적합한 상태이니 낚시나 해양 레저를 즐기셔도 좋겠습니다.";
  if (max < 1.5) return "소형 선박은 약간 주의가 필요하고, 해양 레저 시 안전에 유의하시기 바랍니다.";
  if (max < 2.0) return "소형 선박의 출항은 자제하시는 것이 좋겠고, 해안가 접근 시에도 주의가 필요합니다.";
  if (max < 3.0) return "파도가 상당히 높으니 선박 출항을 자제하시고, 해안가 접근도 삼가시기 바랍니다.";
  return "매우 위험한 해상 상태입니다. 모든 해상 활동을 즉시 중단해 주세요.";
}

function getTideAdvice(range: number): string {
  if (range < 100) return "조차가 작은 편이라 해안 활동에 큰 영향은 없을 것으로 보입니다.";
  if (range < 300) return "조차가 보통 수준이니, 갯벌 체험이나 해안 활동을 계획하신다면 물때를 미리 확인하시는 게 좋겠습니다.";
  if (range < 500) return "조차가 큰 편이라 간조 때 갯벌이 넓게 드러나고, 만조 때는 해안 침수 가능성이 있으니 주의하세요.";
  return "조차가 매우 큰 지역입니다. 만조 시 해안 저지대 침수 위험이 있으니 각별한 주의가 필요합니다.";
}

function fmtTime(dt: string | undefined): string {
  if (!dt) return "알 수 없음";
  const m = dt.match(/(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2})/);
  if (!m) return dt;
  return `${parseInt(m[2])}월 ${parseInt(m[3])}일 ${m[4]}:${m[5]}`;
}

function fmtTimeShort(dt: string | undefined): string {
  if (!dt) return "";
  const m = dt.match(/(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2})/);
  if (!m) return dt;
  return `${m[4]}:${m[5]}`;
}

export function notFoundMessage(name: string): string {
  const waveNames = Object.keys(WAVE_STATIONS).slice(0, 6).join(", ");
  const tideNames = Object.keys(TIDE_STATIONS).slice(0, 6).join(", ");
  return `"${name}"은(는) 현재 등록된 관측소가 아니라서 데이터를 조회할 수 없습니다.\n\n파고 관측이 가능한 곳은 ${waveNames} 등이 있고, 조위 관측이 가능한 곳은 ${tideNames} 등이 있습니다.\n\n전체 목록이 궁금하시면 "관측소 목록"이라고 물어봐 주세요.`;
}

export function formatToolResult(name: string, args: Record<string, unknown>, data: unknown): string {
  const sid = String(args.station ?? "");
  const sname = STATION_NAMES[sid] ?? sid;

  if (typeof data === "object" && data !== null && "error" in data) {
    return `${sname} 관측소 데이터를 조회하는 중에 문제가 발생했습니다. ${(data as { error: string }).error}`;
  }

  try {
    if (name === "getWaveData") {
      const d = data as { count?: number; latest?: Record<string, unknown>[] } | Record<string, unknown>[];
      let records: Record<string, unknown>[] = [];
      if (Array.isArray(d)) records = d;
      else if (d && "latest" in d && Array.isArray(d.latest)) records = d.latest;
      if (records.length === 0) return `${sname} 관측소에서 파고 데이터를 찾을 수 없었습니다. 잠시 후 다시 시도해 주세요.`;

      const heights = records.map(r => Number(r.wave_height)).filter(h => !isNaN(h));
      if (heights.length === 0) return `${sname} 관측소에 유효한 파고 데이터가 없습니다.`;

      const latest = records[records.length - 1];
      const latestH = Number(latest.wave_height);
      const max = Math.max(...heights);
      const min = Math.min(...heights);
      const avg = heights.reduce((a, b) => a + b, 0) / heights.length;
      const obsTime = fmtTime(String(latest.datetime ?? latest.time ?? ""));

      let t = `${sname} 관측소의 현재 유의파고는 ${latestH.toFixed(1)}m로 ${getWaveCondition(latestH)} 상태입니다. `;
      t += `(${obsTime} 기준)\n\n`;
      t += `최근 관측 ${heights.length}건을 살펴보면, 파고가 최소 ${min.toFixed(1)}m에서 최대 ${max.toFixed(1)}m 사이에서 움직이고 있고 평균은 ${avg.toFixed(1)}m입니다.\n\n`;
      t += getWaveAdvice(max);
      return t;
    }

    if (name === "getTideData") {
      const d = data as { count?: number; latest?: Record<string, unknown>[] } | Record<string, unknown>[];
      let records: Record<string, unknown>[] = [];
      if (Array.isArray(d)) records = d;
      else if (d && "latest" in d && Array.isArray(d.latest)) records = d.latest;
      if (records.length === 0) return `${sname} 관측소에서 조위 데이터를 찾을 수 없었습니다. 잠시 후 다시 시도해 주세요.`;

      const levels = records.map(r => Number(r.tide_level)).filter(h => !isNaN(h));
      if (levels.length === 0) return `${sname} 관측소에 유효한 조위 데이터가 없습니다.`;

      const latest = records[records.length - 1];
      const latestL = Number(latest.tide_level);
      const max = Math.max(...levels);
      const min = Math.min(...levels);
      const range = max - min;
      const obsTime = fmtTime(String(latest.datetime ?? latest.time ?? ""));

      let t = `${sname} 관측소의 현재 해수면 높이는 ${latestL.toFixed(0)}cm입니다. (${obsTime} 기준)\n\n`;
      t += `오늘 기록된 데이터를 보면 만조 시 약 ${max.toFixed(0)}cm, 간조 시 약 ${min.toFixed(0)}cm까지 변동했으며 조차는 약 ${range.toFixed(0)}cm입니다.\n\n`;
      t += getTideAdvice(range);
      return t;
    }

    if (name === "predictWave") {
      const d = data as Record<string, unknown>;
      const pl = sname || "외연도";

      if (d.future && typeof d.future === "object") {
        const future = d.future as Record<string, { datetime: string; pred: number }[]>;
        let t = `${pl} 관측소의 AI 파고 예측 결과를 알려드리겠습니다.\n\n`;

        for (const horizon of ["6h", "12h", "24h"]) {
          const preds = future[horizon];
          if (!preds || preds.length === 0) continue;
          const values = preds.map(p => p.pred);
          const max = Math.max(...values);
          const min = Math.min(...values);
          const last = preds[preds.length - 1];
          const hLabel = horizon === "6h" ? "6시간" : horizon === "12h" ? "12시간" : "24시간";
          t += `${hLabel} 후에는 약 ${last.pred.toFixed(1)}m가 예상되며, 이 구간에서 ${min.toFixed(1)}m~${max.toFixed(1)}m 범위로 변동할 것으로 보입니다.\n`;
        }

        const allPreds = [...(future["6h"] ?? []), ...(future["12h"] ?? []), ...(future["24h"] ?? [])];
        const allMax = allPreds.length > 0 ? Math.max(...allPreds.map(p => p.pred)) : 0;

        if (d.retro_mae && typeof d.retro_mae === "object") {
          const mae = d.retro_mae as Record<string, number>;
          const parts: string[] = [];
          for (const h of ["6h", "12h", "24h"]) {
            if (mae[h] !== undefined) parts.push(`${h === "6h" ? "6시간" : h === "12h" ? "12시간" : "24시간"} ${mae[h].toFixed(2)}m`);
          }
          if (parts.length > 0) t += `\n참고로 모델의 평균 오차(MAE)는 ${parts.join(", ")}입니다.\n`;
        }

        t += `\n${getWaveAdvice(allMax)}`;
        return t;
      }

      if (d.predicted_wave_height !== undefined) {
        const h = Number(d.predicted_wave_height);
        let t = `${pl} 관측소의 6시간 후 예측 파고는 약 ${h.toFixed(1)}m로, ${getWaveCondition(h)} 상태가 예상됩니다.\n\n`;
        t += getWaveAdvice(h);
        return t;
      }
      return `${pl} 관측소의 예측 데이터를 처리하는 데 문제가 발생했습니다.`;
    }

    if (name === "predictTide") {
      const d = data as Record<string, unknown>;
      const pl = sname || "인천";

      if (d.future && Array.isArray(d.future)) {
        const preds = d.future as { datetime: string; pred: number }[];
        if (preds.length === 0) return `${pl} 관측소의 조위 예측 데이터가 없습니다.`;

        const levels = preds.map(p => p.pred);
        const max = Math.max(...levels);
        const min = Math.min(...levels);
        const maxIdx = levels.indexOf(max);
        const minIdx = levels.indexOf(min);
        const range = max - min;

        let t = `${pl} 관측소의 향후 24시간 조위 예측 결과입니다.\n\n`;
        t += `만조는 ${fmtTime(preds[maxIdx]?.datetime)}경 약 ${max.toFixed(0)}cm, `;
        t += `간조는 ${fmtTime(preds[minIdx]?.datetime)}경 약 ${min.toFixed(0)}cm로 예상됩니다. `;
        t += `예상 조차는 약 ${range.toFixed(0)}cm입니다.\n\n`;

        t += `시간대별로 보면:\n`;
        for (let i = 0; i < preds.length; i += 3) {
          const p = preds[i];
          t += `  ${fmtTimeShort(p.datetime)} → ${p.pred.toFixed(0)}cm\n`;
        }
        if (preds.length > 1 && (preds.length - 1) % 3 !== 0) {
          const last = preds[preds.length - 1];
          t += `  ${fmtTimeShort(last.datetime)} → ${last.pred.toFixed(0)}cm\n`;
        }

        if (typeof d.retro_mae === "number") {
          t += `\n모델 평균 오차(MAE)는 ${(d.retro_mae as number).toFixed(1)}cm입니다.\n`;
        }

        t += `\n${getTideAdvice(range)}`;
        return t;
      }
      return `${pl} 관측소의 예측 데이터를 처리하는 데 문제가 발생했습니다.`;
    }

    if (name === "getStations") {
      const d = data as Record<string, unknown>;
      let t = "현재 사용 가능한 관측소 목록입니다.\n\n";
      if (d.wave_stations && Array.isArray(d.wave_stations)) {
        const ws = d.wave_stations as { station_id?: string; id?: string; name?: string }[];
        const named = ws
          .map(s => {
            const id = s.station_id ?? s.id ?? "";
            const name = s.name ?? STATION_NAMES[id] ?? id;
            return { id, name };
          })
          .filter(s => s.name && s.name !== s.id);
        t += `[파고 관측소 ${named.length}곳]\n`;
        t += named.map(s => `${s.name}(${s.id})`).join(", ") + "\n\n";
      }
      if (d.tide_stations && Array.isArray(d.tide_stations)) {
        const ts = d.tide_stations as { station_id?: string; obs_code?: string; id?: string; name?: string }[];
        const named = ts
          .map(s => {
            const id = s.obs_code ?? s.station_id ?? s.id ?? "";
            const name = s.name ?? STATION_NAMES[id] ?? id;
            return { id, name };
          })
          .filter(s => s.name && s.name !== s.id);
        t += `[조위 관측소 ${named.length}곳]\n`;
        t += named.map(s => `${s.name}(${s.id})`).join(", ") + "\n\n";
      }
      t += "관측소 이름을 말씀해 주시면 해당 지역의 데이터를 바로 조회해 드리겠습니다.";
      return t || "관측소 정보를 불러올 수 없습니다.";
    }

    // ── 파고 통계 ──
    if (name === "getWaveStatistics") {
      const d = data as Record<string, unknown>;
      const stName = String(d.station_name ?? sname);
      if (d.error) return `${stName} 관측소 통계를 조회하는 중 문제가 발생했습니다: ${d.error}`;
      let t = `${stName} 관측소의 최근 ${d.period_hours ?? 120}시간 파고 통계입니다.\n\n`;
      t += `관측 건수: ${d.count}건\n`;
      t += `평균 파고: ${Number(d.mean).toFixed(2)}m\n`;
      t += `최대 파고: ${Number(d.max).toFixed(2)}m\n`;
      t += `최소 파고: ${Number(d.min).toFixed(2)}m\n`;
      t += `표준편차: ${Number(d.std).toFixed(2)}m\n`;
      t += `현재 파고: ${Number(d.latest).toFixed(1)}m\n`;
      t += `추세: ${d.trend}\n\n`;
      t += getWaveAdvice(Number(d.max));
      return t;
    }

    // ── 시스템 상태 ──
    if (name === "getSystemHealth") {
      const d = data as Record<string, unknown>;
      if (d.error) return `시스템 상태 확인 중 오류: ${d.error}`;
      let t = `시스템 상태: ${d.status === "ok" ? "정상 운영 중" : String(d.status)}\n\n`;
      const ws = d.wave_stations;
      const ts = d.tide_stations;
      if (Array.isArray(ws)) t += `파고 관측소: ${ws.length}곳 연결됨\n`;
      if (Array.isArray(ts)) t += `조위 관측소: ${ts.length}곳 연결됨\n`;
      t += `\n모든 시스템이 정상 작동하고 있습니다. 관측 데이터를 조회하시려면 관측소 이름을 말씀해주세요.`;
      return t;
    }

    // ── 조위 비교 ──
    if (name === "compareTidePredictions") {
      const d = data as Record<string, unknown>;
      if (d.error) return `조위 비교 데이터를 조회하는 중 문제가 발생했습니다: ${d.error}`;
      const stName = String(d.station_name ?? sname);
      let t = `${stName} 관측소의 실측 vs KHOA 예측 비교 결과입니다.\n\n`;
      t += `기간: ${d.period}\n`;
      t += `총 기록: ${d.total_records}건\n`;
      if (d.khoa_mae_cm !== undefined) {
        t += `KHOA 예측 평균 오차(MAE): ${Number(d.khoa_mae_cm).toFixed(1)}cm\n`;
      }
      const ar = d.actual_range as { min: number; max: number } | undefined;
      if (ar) {
        t += `실측 범위: ${ar.min}cm ~ ${ar.max}cm\n`;
      }
      t += `\n이 데이터를 통해 AI 모델과 KHOA 예측의 정확도를 비교할 수 있습니다.`;
      return t;
    }

    // ── 조위 회고 예측 ──
    if (name === "getTideRetroPrediction") {
      const d = data as Record<string, unknown>;
      if (d.error) return `회고 예측 데이터를 조회하는 중 문제가 발생했습니다: ${d.error}`;
      const preds = d.predictions as { datetime: string; ai_prediction: number; actual?: number }[] | undefined;
      if (!preds || preds.length === 0) return "회고 예측 데이터가 없습니다.";
      let t = `조위 회고 예측 검증 결과 (${preds.length}건)\n\n`;
      const withActual = preds.filter(p => p.actual !== undefined && p.actual !== null);
      if (withActual.length > 0) {
        const errors = withActual.map(p => Math.abs(p.ai_prediction - (p.actual ?? 0)));
        const mae = errors.reduce((a, b) => a + b, 0) / errors.length;
        t += `AI 모델 MAE: ${mae.toFixed(1)}cm\n`;
        t += `검증 기록: ${withActual.length}건\n\n`;
      }
      t += `최근 5건:\n`;
      for (const p of preds.slice(-5)) {
        t += `  ${p.datetime} → 예측: ${p.ai_prediction.toFixed(0)}cm`;
        if (p.actual !== undefined) t += ` / 실측: ${p.actual.toFixed(0)}cm`;
        t += `\n`;
      }
      return t;
    }

    // ── 과거 파고 범위 조회 ──
    if (name === "getWaveDataRange") {
      const d = data as Record<string, unknown>[];
      let records: Record<string, unknown>[] = [];
      if (Array.isArray(d)) records = d;
      else if (d && typeof d === "object" && "latest" in d) {
        const dObj = d as unknown as { latest?: Record<string, unknown>[] };
        if (Array.isArray(dObj.latest)) records = dObj.latest;
      }
      if (records.length === 0) return `${sname} 관측소의 해당 기간 파고 데이터가 없습니다.`;

      const heights = records.map(r => Number(r.wave_height)).filter(h => !isNaN(h));
      if (heights.length === 0) return `${sname} 관측소에 유효한 파고 데이터가 없습니다.`;

      const max = Math.max(...heights);
      const min = Math.min(...heights);
      const avg = heights.reduce((a, b) => a + b, 0) / heights.length;
      const firstTime = fmtTime(String(records[0].datetime ?? records[0].time ?? ""));
      const lastTime = fmtTime(String(records[records.length - 1].datetime ?? records[records.length - 1].time ?? ""));

      // 일별 요약 (최대 7일)
      const dailyMap = new Map<string, number[]>();
      for (const r of records) {
        const dt = String(r.datetime ?? r.time ?? "");
        const dayKey = dt.slice(0, 10);
        if (!dailyMap.has(dayKey)) dailyMap.set(dayKey, []);
        dailyMap.get(dayKey)!.push(Number(r.wave_height));
      }

      let t = `${sname} 관측소의 과거 파고 데이터입니다. (${firstTime} ~ ${lastTime})\n\n`;
      t += `총 ${records.length}건 관측, 평균 ${avg.toFixed(2)}m, 최소 ${min.toFixed(1)}m, 최대 ${max.toFixed(1)}m\n\n`;

      if (dailyMap.size <= 14) {
        t += `일별 요약:\n`;
        for (const [day, values] of dailyMap) {
          const dAvg = values.reduce((a, b) => a + b, 0) / values.length;
          const dMax = Math.max(...values);
          t += `  ${day} → 평균 ${dAvg.toFixed(1)}m, 최대 ${dMax.toFixed(1)}m (${values.length}건)\n`;
        }
        t += `\n`;
      }

      t += getWaveAdvice(max);
      return t;
    }

    // ── 과거 조위 범위 조회 ──
    if (name === "getTideDataRange") {
      const d = data as Record<string, unknown>[];
      let records: Record<string, unknown>[] = [];
      if (Array.isArray(d)) records = d;
      else if (d && typeof d === "object" && "latest" in d) {
        const dObj = d as unknown as { latest?: Record<string, unknown>[] };
        if (Array.isArray(dObj.latest)) records = dObj.latest;
      }
      if (records.length === 0) return `${sname} 관측소의 해당 기간 조위 데이터가 없습니다.`;

      const levels = records.map(r => Number(r.tide_level)).filter(h => !isNaN(h));
      if (levels.length === 0) return `${sname} 관측소에 유효한 조위 데이터가 없습니다.`;

      const max = Math.max(...levels);
      const min = Math.min(...levels);
      const range = max - min;
      const firstTime = fmtTime(String(records[0].datetime ?? records[0].time ?? ""));
      const lastTime = fmtTime(String(records[records.length - 1].datetime ?? records[records.length - 1].time ?? ""));

      // 일별 요약
      const dailyMap = new Map<string, number[]>();
      for (const r of records) {
        const dt = String(r.datetime ?? r.time ?? "");
        const dayKey = dt.slice(0, 10);
        if (!dailyMap.has(dayKey)) dailyMap.set(dayKey, []);
        dailyMap.get(dayKey)!.push(Number(r.tide_level));
      }

      let t = `${sname} 관측소의 과거 조위 데이터입니다. (${firstTime} ~ ${lastTime})\n\n`;
      t += `총 ${records.length}건 관측, 최저 ${min.toFixed(0)}cm, 최고 ${max.toFixed(0)}cm, 조차 약 ${range.toFixed(0)}cm\n\n`;

      if (dailyMap.size <= 14) {
        t += `일별 요약:\n`;
        for (const [day, values] of dailyMap) {
          const dMax = Math.max(...values);
          const dMin = Math.min(...values);
          t += `  ${day} → 만조 ${dMax.toFixed(0)}cm, 간조 ${dMin.toFixed(0)}cm (조차 ${(dMax - dMin).toFixed(0)}cm)\n`;
        }
        t += `\n`;
      }

      t += getTideAdvice(range);
      return t;
    }
  } catch { /* fall through */ }

  const json = JSON.stringify(data);
  return json.length > 500 ? json.slice(0, 500) + "..." : json;
}
