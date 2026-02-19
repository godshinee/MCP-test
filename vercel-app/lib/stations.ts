import { WaveStation, TideStation } from "./types";

export const WAVE_STATIONS: WaveStation[] = [
  // Model-supported stations (3)
  { id: "22101", name: "덕적도", lat: 37.236, lon: 126.019 },
  { id: "22108", name: "외연도", lat: 36.25, lon: 125.75 },
  { id: "22183", name: "신안", lat: 34.767, lon: 125.767 },
  // Other named stations
  { id: "21229", name: "울릉도", lat: 37.481, lon: 130.898 },
  { id: "22102", name: "칠발도", lat: 34.793, lon: 125.768 },
  { id: "22103", name: "거문도", lat: 34.028, lon: 127.308 },
  { id: "22104", name: "거제도", lat: 34.768, lon: 128.905 },
  { id: "22105", name: "동해", lat: 37.524, lon: 129.114 },
  { id: "22106", name: "포항", lat: 36.35, lon: 129.784 },
  { id: "22107", name: "마라도", lat: 33.08, lon: 126.27 },
  { id: "22184", name: "추자도", lat: 33.957, lon: 126.301 },
  { id: "22185", name: "인천", lat: 37.452, lon: 126.592 },
  { id: "22186", name: "부안", lat: 35.661, lon: 125.72 },
  { id: "22187", name: "서귀포", lat: 33.24, lon: 126.562 },
  { id: "22188", name: "통영", lat: 34.773, lon: 128.424 },
  { id: "22189", name: "울산", lat: 35.345, lon: 129.584 },
  { id: "22190", name: "울진", lat: 36.897, lon: 129.41 },
  { id: "22297", name: "가거도", lat: 34.07, lon: 125.112 },
  { id: "22298", name: "홍도", lat: 34.683, lon: 125.191 },
  { id: "22310", name: "고성", lat: 38.35, lon: 128.56 },
  { id: "22311", name: "삼척", lat: 37.45, lon: 129.22 },
  // DB-only stations (code names)
  { id: "22191", name: "KOB170", lat: 35.0, lon: 129.0 },
  { id: "22192", name: "KOB206", lat: 35.0, lon: 129.0 },
  { id: "22193", name: "KOB143", lat: 35.0, lon: 129.0 },
  { id: "22299", name: "KOB190", lat: 35.0, lon: 129.0 },
  { id: "22300", name: "KOB239", lat: 35.0, lon: 129.0 },
  { id: "22301", name: "KOB465", lat: 35.0, lon: 129.0 },
  { id: "22302", name: "동해78", lat: 37.0, lon: 129.5 },
  { id: "22304", name: "KOB244", lat: 35.0, lon: 129.0 },
  { id: "22305", name: "동해57", lat: 37.0, lon: 129.5 },
  { id: "22309", name: "KOB111", lat: 35.0, lon: 129.0 },
];

export const TIDE_STATIONS: TideStation[] = [
  // Group 1: 동해 (저진폭)
  { id: "DT_0012", name: "속초", lat: 38.207, lon: 128.594, group: 1, region: "동해" },
  { id: "DT_0006", name: "묵호", lat: 37.55, lon: 129.117, group: 1, region: "동해" },
  { id: "DT_0011", name: "후포", lat: 36.678, lon: 129.453, group: 1, region: "동해" },
  { id: "DT_0091", name: "포항", lat: 36.05, lon: 129.378, group: 1, region: "동해" },
  { id: "DT_0020", name: "울산", lat: 35.494, lon: 129.387, group: 1, region: "동해" },
  { id: "DT_0013", name: "울릉도", lat: 37.48, lon: 130.9, group: 1, region: "동해" },
  { id: "DT_0039", name: "왕돌초", lat: 36.6, lon: 129.8, group: 1, region: "동해" },
  // Group 2: 남해동부
  { id: "DT_0005", name: "부산", lat: 35.096, lon: 129.036, group: 2, region: "남해동부" },
  { id: "DT_0063", name: "가덕도", lat: 35.022, lon: 128.809, group: 2, region: "남해동부" },
  { id: "DT_0014", name: "통영", lat: 34.828, lon: 128.434, group: 2, region: "남해동부" },
  { id: "DT_0029", name: "거제도", lat: 34.801, lon: 128.604, group: 2, region: "남해동부" },
  { id: "DT_0054", name: "진해", lat: 35.1, lon: 128.7, group: 2, region: "남해동부" },
  { id: "DT_0056", name: "부산항신항", lat: 35.07, lon: 128.8, group: 2, region: "남해동부" },
  { id: "DT_0061", name: "삼천포", lat: 34.9, lon: 128.1, group: 2, region: "남해동부" },
  { id: "DT_0062", name: "마산", lat: 35.2, lon: 128.6, group: 2, region: "남해동부" },
  // Group 3: 남해서부
  { id: "DT_0004", name: "제주", lat: 33.527, lon: 126.543, group: 3, region: "남해서부" },
  { id: "DT_0010", name: "서귀포", lat: 33.24, lon: 126.562, group: 3, region: "남해서부" },
  { id: "DT_0023", name: "모슬포", lat: 33.214, lon: 126.251, group: 3, region: "남해서부" },
  { id: "DT_0021", name: "추자도", lat: 33.957, lon: 126.301, group: 3, region: "남해서부" },
  { id: "DT_0027", name: "완도", lat: 34.315, lon: 126.755, group: 3, region: "남해서부" },
  { id: "DT_0007", name: "목포", lat: 34.779, lon: 126.376, group: 3, region: "남해서부" },
  { id: "DT_0016", name: "여수", lat: 34.747, lon: 127.766, group: 3, region: "남해서부" },
  { id: "DT_0022", name: "성산포", lat: 33.46, lon: 126.93, group: 3, region: "남해서부" },
  { id: "DT_0026", name: "고흥발포", lat: 34.5, lon: 127.3, group: 3, region: "남해서부" },
  { id: "DT_0028", name: "진도", lat: 34.48, lon: 126.32, group: 3, region: "남해서부" },
  { id: "DT_0031", name: "거문도", lat: 34.03, lon: 127.31, group: 3, region: "남해서부" },
  { id: "DT_0035", name: "흑산도", lat: 34.68, lon: 125.43, group: 3, region: "남해서부" },
  { id: "DT_0049", name: "광양", lat: 34.9, lon: 127.7, group: 3, region: "남해서부" },
  { id: "DT_0092", name: "여호항", lat: 34.5, lon: 127.5, group: 3, region: "남해서부" },
  { id: "DT_0094", name: "서거차도", lat: 34.1, lon: 126.0, group: 3, region: "남해서부" },
  { id: "DT_0042", name: "교본초", lat: 36.5, lon: 126.0, group: 3, region: "서해중부" }, // range~288, mean~141 → G3 스케일
  // Group 4: 서해중부
  { id: "DT_0018", name: "군산", lat: 35.975, lon: 126.562, group: 4, region: "서해중부" },
  { id: "DT_0025", name: "보령", lat: 36.408, lon: 126.487, group: 4, region: "서해중부" },
  { id: "DT_0050", name: "태안", lat: 36.913, lon: 126.142, group: 4, region: "서해중부" },
  { id: "DT_0067", name: "안흥", lat: 36.674, lon: 126.131, group: 4, region: "서해중부" },
  { id: "DT_0003", name: "영광", lat: 35.27, lon: 126.42, group: 4, region: "서해중부" },
  { id: "DT_0017", name: "대산", lat: 36.98, lon: 126.35, group: 4, region: "서해중부" },
  { id: "DT_0024", name: "장항", lat: 36.0, lon: 126.69, group: 4, region: "서해중부" },
  { id: "DT_0037", name: "어청도", lat: 36.12, lon: 125.58, group: 4, region: "서해중부" },
  { id: "DT_0051", name: "서천마량", lat: 36.1, lon: 126.5, group: 4, region: "서해중부" },
  { id: "DT_0032", name: "강화대교", lat: 37.73, lon: 126.53, group: 4, region: "서해북부" }, // range~535, mean~304 → G4 스케일
  { id: "DT_0066", name: "향화도", lat: 37.1, lon: 126.3, group: 4, region: "서해북부" }, // range~563, mean~316 → G4 스케일
  // Group 5: 서해북부 (초고진폭)
  { id: "DT_0001", name: "인천", lat: 37.452, lon: 126.592, group: 5, region: "서해북부" },
  { id: "DT_0002", name: "평택", lat: 36.967, lon: 126.823, group: 5, region: "서해북부" },
  { id: "DT_0043", name: "영흥도", lat: 37.258, lon: 126.428, group: 5, region: "서해북부" },
  { id: "DT_0008", name: "안산", lat: 37.3, lon: 126.7, group: 5, region: "서해북부" },
  { id: "DT_0044", name: "영종대교", lat: 37.55, lon: 126.6, group: 5, region: "서해북부" },
  { id: "DT_0052", name: "인천송도", lat: 37.38, lon: 126.65, group: 5, region: "서해북부" },
  { id: "DT_0059", name: "백령도", lat: 37.97, lon: 124.72, group: 5, region: "서해북부" },
  { id: "DT_0065", name: "덕적도", lat: 37.24, lon: 126.02, group: 5, region: "서해북부" },
  { id: "DT_0060", name: "연평도", lat: 37.67, lon: 125.7, group: 5, region: "서해북부" },
  { id: "DT_0064", name: "교동대교", lat: 37.78, lon: 126.3, group: 5, region: "서해북부" },
  { id: "DT_0093", name: "소무의도", lat: 37.4, lon: 126.4, group: 5, region: "서해북부" },
];

export const TIDE_REGIONS: Record<number, { name: string; characteristic: string; tideRange: string }> = {
  1: { name: "동해", characteristic: "저진폭", tideRange: "~100cm" },
  2: { name: "남해동부", characteristic: "중진폭", tideRange: "~300cm" },
  3: { name: "남해서부", characteristic: "중진폭", tideRange: "~550cm" },
  4: { name: "서해중부", characteristic: "고진폭", tideRange: "~860cm" },
  5: { name: "서해북부", characteristic: "초고진폭", tideRange: "~1000cm" },
};

// Model-supported stations (can run AI predictions)
export const MODEL_WAVE_STATIONS = new Set(["22101", "22108", "22183"]);

// 모델 예측 지원 관측소 (전체 — group 재배치로 스케일러 매칭)
export const MODEL_TIDE_STATIONS = new Set(
  TIDE_STATIONS.map((s) => s.id)
);
