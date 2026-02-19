import { tool } from "@langchain/core/tools";
import { z } from "zod";
import { WAVE_STATIONS, TIDE_STATIONS, bestMatch, resolveAlias } from "./station-match";
import { executeTool } from "./prediction-api";
import { formatToolResult } from "./format";

function resolveWaveStation(station: string): { name: string; id: string } {
  const waveEntries = Object.entries(WAVE_STATIONS).sort((a, b) => b[0].length - a[0].length);
  const match = bestMatch(waveEntries, station);
  if (match) return match;
  const alias = resolveAlias(station);
  if (alias?.wave) return alias.wave;
  return { name: "외연도", id: "22108" };
}

function resolveTideStation(station: string): { name: string; id: string } {
  const tideEntries = Object.entries(TIDE_STATIONS).sort((a, b) => b[0].length - a[0].length);
  const match = bestMatch(tideEntries, station);
  if (match) return match;
  const alias = resolveAlias(station);
  if (alias?.tide) return alias.tide;
  return { name: "인천", id: "DT_0001" };
}

const getWaveDataTool = tool(
  async ({ station, hours }: { station: string; hours: number }) => {
    const resolved = resolveWaveStation(station);
    const args = { station: resolved.id, hours };
    const data = await executeTool("getWaveData", args);
    return formatToolResult("getWaveData", args, data);
  },
  {
    name: "getWaveData",
    description: "파고(유의파고) 관측 데이터를 조회합니다. 관측소 이름이나 지역명을 지정하세요.",
    schema: z.object({
      station: z.string().describe("관측소 이름 또는 지역명 (예: 외연도, 덕적도, 부산)"),
      hours: z.number().default(24).describe("조회할 시간 범위 (기본 24시간)"),
    }),
  }
);

const getTideDataTool = tool(
  async ({ station, days }: { station: string; days: number }) => {
    const resolved = resolveTideStation(station);
    const args = { station: resolved.id, days };
    const data = await executeTool("getTideData", args);
    return formatToolResult("getTideData", args, data);
  },
  {
    name: "getTideData",
    description: "조위(해수면 높이) 관측 데이터를 조회합니다. 관측소 이름이나 지역명을 지정하세요.",
    schema: z.object({
      station: z.string().describe("관측소 이름 또는 지역명 (예: 인천, 부산, 제주)"),
      days: z.number().default(1).describe("조회할 일수 (기본 1일)"),
    }),
  }
);

const predictWaveTool = tool(
  async ({ station }: { station: string }) => {
    const resolved = resolveWaveStation(station);
    const args = { station: resolved.id };
    const data = await executeTool("predictWave", args);
    return formatToolResult("predictWave", args, data);
  },
  {
    name: "predictWave",
    description: "AI 모델로 파고를 예측합니다 (6h/12h/24h). 관측소 이름이나 지역명을 지정하세요.",
    schema: z.object({
      station: z.string().describe("관측소 이름 또는 지역명 (예: 외연도, 덕적도)"),
    }),
  }
);

const predictTideTool = tool(
  async ({ station }: { station: string }) => {
    const resolved = resolveTideStation(station);
    const args = { station: resolved.id };
    const data = await executeTool("predictTide", args);
    return formatToolResult("predictTide", args, data);
  },
  {
    name: "predictTide",
    description: "AI 모델로 24시간 조위를 예측합니다. 관측소 이름이나 지역명을 지정하세요.",
    schema: z.object({
      station: z.string().describe("관측소 이름 또는 지역명 (예: 인천, 부산, 제주)"),
    }),
  }
);

const getStationsTool = tool(
  async () => {
    const data = await executeTool("getStations", {});
    return formatToolResult("getStations", {}, data);
  },
  {
    name: "getStations",
    description: "사용 가능한 파고/조위 관측소 목록을 조회합니다.",
    schema: z.object({}),
  }
);

// ── 새 도구 6개 ──────────────────────────────────────────

const getWaveStatisticsTool = tool(
  async ({ station }: { station: string }) => {
    const resolved = resolveWaveStation(station);
    const args = { station: resolved.id };
    const data = await executeTool("getWaveStatistics", args);
    return formatToolResult("getWaveStatistics", args, data);
  },
  {
    name: "getWaveStatistics",
    description: "파고 통계 요약을 조회합니다 (평균, 최대, 최소, 표준편차, 추세). 관측소 이름이나 지역명을 지정하세요.",
    schema: z.object({
      station: z.string().describe("관측소 이름 또는 지역명 (예: 외연도, 덕적도, 부산)"),
    }),
  }
);

const getSystemHealthTool = tool(
  async () => {
    const data = await executeTool("getSystemHealth", {});
    return formatToolResult("getSystemHealth", {}, data);
  },
  {
    name: "getSystemHealth",
    description: "예측 서버 및 관측소 시스템 상태를 확인합니다.",
    schema: z.object({}),
  }
);

const getWaveDataRangeTool = tool(
  async ({ station, start, end }: { station: string; start: string; end: string }) => {
    const resolved = resolveWaveStation(station);
    const args = { station: resolved.id, start, end };
    const data = await executeTool("getWaveDataRange", args);
    return formatToolResult("getWaveDataRange", args, data);
  },
  {
    name: "getWaveDataRange",
    description: "특정 날짜 범위의 파고 데이터를 조회합니다. 시작/종료 날짜를 YYYY-MM-DD 형식으로 지정하세요.",
    schema: z.object({
      station: z.string().describe("관측소 이름 또는 지역명 (예: 외연도, 덕적도)"),
      start: z.string().describe("시작 날짜 (YYYY-MM-DD)"),
      end: z.string().describe("종료 날짜 (YYYY-MM-DD)"),
    }),
  }
);

const getTideDataRangeTool = tool(
  async ({ station, start, end }: { station: string; start: string; end: string }) => {
    const resolved = resolveTideStation(station);
    const args = { station: resolved.id, start, end };
    const data = await executeTool("getTideDataRange", args);
    return formatToolResult("getTideDataRange", args, data);
  },
  {
    name: "getTideDataRange",
    description: "특정 날짜 범위의 조위 데이터를 조회합니다. 시작/종료 날짜를 YYYY-MM-DD 형식으로 지정하세요.",
    schema: z.object({
      station: z.string().describe("관측소 이름 또는 지역명 (예: 인천, 부산, 제주)"),
      start: z.string().describe("시작 날짜 (YYYY-MM-DD)"),
      end: z.string().describe("종료 날짜 (YYYY-MM-DD)"),
    }),
  }
);

const compareTidePredictionsTool = tool(
  async ({ station, start_date, days }: { station: string; start_date: string; days: number }) => {
    const resolved = resolveTideStation(station);
    const args = { station: resolved.id, start_date, days };
    const data = await executeTool("compareTidePredictions", args);
    return formatToolResult("compareTidePredictions", args, data);
  },
  {
    name: "compareTidePredictions",
    description: "조위 실측값과 KHOA 예측값을 비교합니다. 정확도 검증에 사용됩니다.",
    schema: z.object({
      station: z.string().describe("관측소 이름 또는 지역명 (예: 인천, 부산)"),
      start_date: z.string().describe("시작 날짜 (YYYYMMDD 형식)"),
      days: z.number().default(5).describe("비교 일수 (기본 5일)"),
    }),
  }
);

const getTideRetroPredictionTool = tool(
  async ({ station, start, end }: { station: string; start: string; end: string }) => {
    const resolved = resolveTideStation(station);
    const args = { station: resolved.id, start, end };
    const data = await executeTool("getTideRetroPrediction", args);
    return formatToolResult("getTideRetroPrediction", args, data);
  },
  {
    name: "getTideRetroPrediction",
    description: "과거 특정 기간의 조위 AI 예측 결과를 회고적으로 조회합니다. 모델 정확도 검증에 활용됩니다.",
    schema: z.object({
      station: z.string().describe("관측소 이름 또는 지역명 (예: 인천, 부산)"),
      start: z.string().describe("시작 날짜 (YYYY-MM-DD)"),
      end: z.string().describe("종료 날짜 (YYYY-MM-DD)"),
    }),
  }
);

export const oceanTools = [
  getWaveDataTool,
  getTideDataTool,
  predictWaveTool,
  predictTideTool,
  getStationsTool,
  getWaveStatisticsTool,
  getSystemHealthTool,
  getWaveDataRangeTool,
  getTideDataRangeTool,
  compareTidePredictionsTool,
  getTideRetroPredictionTool,
];
