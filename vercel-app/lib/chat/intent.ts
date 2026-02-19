import {
  WAVE_STATIONS, TIDE_STATIONS, STATION_NAMES, ALIASES,
  resolveAlias, bestMatch,
} from "./station-match";

export type Intent = {
  action:
    | "wave_data" | "tide_data" | "wave_predict" | "tide_predict" | "stations"
    | "wave_statistics" | "wave_data_range" | "tide_data_range"
    | "tide_compare" | "tide_retro" | "system_health"
    | "not_found" | "unknown";
  stationId?: string;
  stationName?: string;
  hours?: number;
  startDate?: string;
  endDate?: string;
  days?: number;
  userQuery?: string;
};

// ── 날짜 파싱 헬퍼 ──────────────────────────────────────
function parseKoreanDate(text: string): string | null {
  // "2026년 2월 1일" / "2026년2월1일"
  const m1 = text.match(/(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일/);
  if (m1) return `${m1[1]}-${m1[2].padStart(2, "0")}-${m1[3].padStart(2, "0")}`;

  // "2월 1일" (올해로 간주)
  const m2 = text.match(/(\d{1,2})\s*월\s*(\d{1,2})\s*일/);
  if (m2) {
    const y = new Date().getFullYear();
    return `${y}-${m2[1].padStart(2, "0")}-${m2[2].padStart(2, "0")}`;
  }

  // "2026-02-01" 또는 "20260201"
  const m3 = text.match(/(\d{4})-(\d{2})-(\d{2})/);
  if (m3) return m3[0];
  const m4 = text.match(/(\d{4})(\d{2})(\d{2})/);
  if (m4) return `${m4[1]}-${m4[2]}-${m4[3]}`;

  return null;
}

function getRelativeDate(text: string): { start: string; end: string } | null {
  const today = new Date();
  const fmt = (d: Date) => d.toISOString().slice(0, 10);

  if (/어제/.test(text)) {
    const d = new Date(today);
    d.setDate(d.getDate() - 1);
    return { start: fmt(d), end: fmt(d) };
  }
  if (/그저께|그제|그끄저께/.test(text)) {
    const d = new Date(today);
    d.setDate(d.getDate() - 2);
    return { start: fmt(d), end: fmt(d) };
  }
  if (/지난\s*주|저번\s*주|이번\s*주/.test(text)) {
    const end = new Date(today);
    end.setDate(end.getDate() - 1);
    const start = new Date(end);
    start.setDate(start.getDate() - 6);
    return { start: fmt(start), end: fmt(end) };
  }
  if (/최근\s*(\d+)\s*일/.test(text)) {
    const m = text.match(/최근\s*(\d+)\s*일/);
    if (m) {
      const n = parseInt(m[1]);
      const end = new Date(today);
      const start = new Date(today);
      start.setDate(start.getDate() - n);
      return { start: fmt(start), end: fmt(end) };
    }
  }
  return null;
}

function extractDates(text: string): { startDate?: string; endDate?: string } {
  // 상대 날짜 먼저
  const rel = getRelativeDate(text);
  if (rel) return { startDate: rel.start, endDate: rel.end };

  // "2026년 2월 1일부터 2월 5일까지" (년도 포함 범위)
  const rangeFullMatch = text.match(/(\d{4})\s*년?\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일?\s*(?:부터|에서|~|\s)\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일/);
  if (rangeFullMatch) {
    const y = rangeFullMatch[1];
    const s = `${y}-${rangeFullMatch[2].padStart(2, "0")}-${rangeFullMatch[3].padStart(2, "0")}`;
    const e = `${y}-${rangeFullMatch[4].padStart(2, "0")}-${rangeFullMatch[5].padStart(2, "0")}`;
    return { startDate: s, endDate: e };
  }

  // "2월 1일부터 2월 5일까지" / "2월1일~2월5일" (년도 없이 범위)
  const rangeNoYear = text.match(/(\d{1,2})\s*월\s*(\d{1,2})\s*일?\s*(?:부터|에서|~|\s)\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일/);
  if (rangeNoYear) {
    const y = new Date().getFullYear();
    const s = `${y}-${rangeNoYear[1].padStart(2, "0")}-${rangeNoYear[2].padStart(2, "0")}`;
    const e = `${y}-${rangeNoYear[3].padStart(2, "0")}-${rangeNoYear[4].padStart(2, "0")}`;
    return { startDate: s, endDate: e };
  }

  // "2026-02-01~2026-02-05" / "20260201부터 20260205까지"
  const rangeIso = text.match(/(\d{4}[-]?\d{2}[-]?\d{2})\s*(?:부터|에서|~|\s)\s*(\d{4}[-]?\d{2}[-]?\d{2})/);
  if (rangeIso) {
    const s = parseKoreanDate(rangeIso[1]);
    const e = parseKoreanDate(rangeIso[2]);
    if (s && e) return { startDate: s, endDate: e };
  }

  // 단일 날짜
  const single = parseKoreanDate(text);
  if (single) return { startDate: single };

  return {};
}

export function parseIntent(text: string): Intent {
  const q = text.trim();
  const ql = q.toLowerCase();

  // ── 시스템 상태 ──
  if (/시스템|서버\s*상태|서버\s*확인|헬스|health/.test(ql)) {
    return { action: "system_health" };
  }

  if (/관측소|목록|어디|어떤.*있/.test(ql)) {
    return { action: "stations" };
  }

  let foundWave: { name: string; id: string } | null = null;
  let foundTide: { name: string; id: string } | null = null;

  const waveEntries = Object.entries(WAVE_STATIONS).sort((a, b) => b[0].length - a[0].length);
  const tideEntries = Object.entries(TIDE_STATIONS).sort((a, b) => b[0].length - a[0].length);

  foundWave = bestMatch(waveEntries, q);
  foundTide = bestMatch(tideEntries, q);

  const aliasResult = resolveAlias(q);
  if (aliasResult) {
    if (aliasResult.wave) {
      if (!foundWave) {
        foundWave = aliasResult.wave;
      } else {
        const aliasKey = Object.entries(ALIASES)
          .sort((a, b) => b[0].length - a[0].length)
          .find(([alias]) => q.includes(alias) && ALIASES[alias].wave)?.[0];
        if (aliasKey && aliasKey.length > foundWave.name.length) {
          foundWave = aliasResult.wave;
        }
      }
    }
    if (aliasResult.tide) {
      if (!foundTide) {
        foundTide = aliasResult.tide;
      } else {
        const aliasKey = Object.entries(ALIASES)
          .sort((a, b) => b[0].length - a[0].length)
          .find(([alias]) => q.includes(alias) && ALIASES[alias].tide)?.[0];
        if (aliasKey && aliasKey.length > foundTide.name.length) {
          foundTide = aliasResult.tide;
        }
      }
    }
  }

  const waveIdMatch = ql.match(/\b(22\d{3})\b/);
  const tideIdMatch = ql.match(/(dt_\d{4})/i);
  if (waveIdMatch && !foundWave) {
    const id = waveIdMatch[1];
    foundWave = { name: STATION_NAMES[id] ?? id, id };
  }
  if (tideIdMatch && !foundTide) {
    const id = tideIdMatch[1].toUpperCase();
    foundTide = { name: STATION_NAMES[id] ?? id, id };
  }

  const wantPredict = /예측|예보|전망|앞으로|향후|내일|몇시간.*후|될까|될지/.test(ql);
  const wantWave = /파고|파도|파랑|유의파|너울|해상|풍랑|물결/.test(ql);
  const wantTide = /조위|조수|만조|간조|조차|물때|수위|해수면|밀물|썰물/.test(ql);
  const wantStats = /통계|평균|트렌드|추세|추이|변화.*분석|분석/.test(ql);
  const wantCompare = /비교|정확도|검증|오차/.test(ql);
  const wantRetro = /과거.*예측|회고|과거\s*검증|지난.*예측/.test(ql);

  let hours = 24;
  const hMatch = ql.match(/(\d+)\s*시간/);
  if (hMatch) hours = parseInt(hMatch[1]);

  const daysMatch = ql.match(/(\d+)\s*일/);
  let days: number | undefined;
  if (daysMatch && !/월\s*\d+\s*일/.test(ql)) {
    days = parseInt(daysMatch[1]);
  }

  // 날짜 추출
  const dates = extractDates(q);

  // ── 통계 ──
  if (wantStats && wantWave) {
    return {
      action: "wave_statistics",
      stationId: foundWave?.id ?? "22108",
      stationName: foundWave?.name ?? "외연도",
    };
  }

  // ── 날짜 범위 파고 ──
  if (dates.startDate && wantWave && !wantPredict) {
    return {
      action: "wave_data_range",
      stationId: foundWave?.id ?? "22108",
      stationName: foundWave?.name ?? "외연도",
      startDate: dates.startDate,
      endDate: dates.endDate,
    };
  }

  // ── 날짜 범위 조위 ──
  if (dates.startDate && wantTide && !wantPredict) {
    return {
      action: "tide_data_range",
      stationId: foundTide?.id ?? "DT_0001",
      stationName: foundTide?.name ?? "인천",
      startDate: dates.startDate,
      endDate: dates.endDate,
    };
  }

  // ── 조위 비교 ──
  if (wantCompare && wantTide) {
    return {
      action: "tide_compare",
      stationId: foundTide?.id ?? "DT_0001",
      stationName: foundTide?.name ?? "인천",
      startDate: dates.startDate,
      days: days ?? 5,
    };
  }

  // ── 조위 회고 예측 ──
  if (wantRetro && wantTide) {
    return {
      action: "tide_retro",
      stationId: foundTide?.id ?? "DT_0001",
      stationName: foundTide?.name ?? "인천",
      startDate: dates.startDate,
      endDate: dates.endDate,
    };
  }

  // ── 날짜 범위 (파고/조위 키워드 없이, 관측소로 판별) ──
  if (dates.startDate && !wantPredict) {
    if (foundWave && !foundTide) {
      return {
        action: "wave_data_range",
        stationId: foundWave.id,
        stationName: foundWave.name,
        startDate: dates.startDate,
        endDate: dates.endDate,
      };
    }
    if (foundTide && !foundWave) {
      return {
        action: "tide_data_range",
        stationId: foundTide.id,
        stationName: foundTide.name,
        startDate: dates.startDate,
        endDate: dates.endDate,
      };
    }
  }

  const hasStationKeyword = foundWave || foundTide;
  if (!hasStationKeyword && (wantWave || wantTide)) {
    const locationMatch = q.match(/([가-힣]{2,5})(도|섬|항|포)?[\s]*(의|에서|에|는|은|의)?[\s]*(파고|파도|조위|조수|만조|간조|물때|해상)/);
    const locationMatch2 = q.match(/(파고|파도|조위|조수|만조|간조|물때|해상)[\s]*.*?([가-힣]{2,5})/);
    const guessedName = locationMatch?.[1] || locationMatch2?.[2];
    if (guessedName && !WAVE_STATIONS[guessedName] && !TIDE_STATIONS[guessedName]) {
      return { action: "not_found", userQuery: guessedName };
    }
  }

  if (!hasStationKeyword && !wantWave && !wantTide) {
    const placeMatch = q.match(/([가-힣]{2,5})(도|섬|항|포|진)?/);
    if (placeMatch) {
      const name = placeMatch[0];
      if (!WAVE_STATIONS[name] && !TIDE_STATIONS[name]) {
        const partialWave = waveEntries.find(([n]) => name.includes(n) || n.includes(name));
        const partialTide = tideEntries.find(([n]) => name.includes(n) || n.includes(name));
        if (partialWave) return { action: "wave_data", stationId: partialWave[1], stationName: partialWave[0], hours };
        if (partialTide) return { action: "tide_data", stationId: partialTide[1], stationName: partialTide[0], hours };
        return { action: "not_found", userQuery: name };
      }
    }
  }

  if (wantWave && wantPredict) {
    return { action: "wave_predict", stationId: foundWave?.id ?? "22108", stationName: foundWave?.name ?? "외연도", hours };
  }
  if (wantTide && wantPredict) {
    return { action: "tide_predict", stationId: foundTide?.id ?? "DT_0001", stationName: foundTide?.name ?? "인천", hours };
  }
  if (wantWave) {
    if (!foundWave) return { action: "wave_data", stationId: "22108", stationName: "외연도", hours };
    return { action: "wave_data", stationId: foundWave.id, stationName: foundWave.name, hours };
  }
  if (wantTide) {
    if (!foundTide) return { action: "tide_data", stationId: "DT_0001", stationName: "인천", hours };
    return { action: "tide_data", stationId: foundTide.id, stationName: foundTide.name, hours };
  }

  if (foundWave && !foundTide) {
    return { action: "wave_data", stationId: foundWave.id, stationName: foundWave.name, hours };
  }
  if (foundTide && !foundWave) {
    return { action: "tide_data", stationId: foundTide.id, stationName: foundTide.name, hours };
  }
  if (foundWave && foundTide) {
    return { action: "wave_data", stationId: foundWave.id, stationName: foundWave.name, hours };
  }

  return { action: "unknown" };
}
