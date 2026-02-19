import { WAVE_STATIONS as WAVE_STATION_LIST, TIDE_STATIONS as TIDE_STATION_LIST } from "../stations";

// Record<이름, ID> 매핑 (route.ts에서 사용하던 형태)
export const WAVE_STATIONS: Record<string, string> = {};
for (const s of WAVE_STATION_LIST) WAVE_STATIONS[s.name] = s.id;

export const TIDE_STATIONS: Record<string, string> = {};
for (const s of TIDE_STATION_LIST) TIDE_STATIONS[s.name] = s.id;

// ID → 이름 역매핑
export const STATION_NAMES: Record<string, string> = {};
for (const [name, id] of Object.entries(WAVE_STATIONS)) STATION_NAMES[id] = name;
for (const [name, id] of Object.entries(TIDE_STATIONS)) STATION_NAMES[id] = name;

// 별칭 매핑 (유연한 지명 인식)
export const ALIASES: Record<string, { wave?: string; tide?: string }> = {
  "강화": { tide: "강화대교" },
  "강화도": { tide: "강화대교" },
  "영종": { tide: "영종대교" },
  "영종도": { tide: "영종대교" },
  "교동": { tide: "교동대교" },
  "교동도": { tide: "교동대교" },
  "송도": { tide: "인천송도" },
  "부산항": { tide: "부산항신항" },
  "신항": { tide: "부산항신항" },
  "서천": { tide: "서천마량" },
  "마량": { tide: "서천마량" },
  "발포": { tide: "고흥발포" },
  "고흥": { tide: "고흥발포" },
  "서거차": { tide: "서거차도" },
  "여호": { tide: "여호항" },
  "소무의": { tide: "소무의도" },
  "향화": { tide: "향화도" },
  "왕돌": { tide: "왕돌초" },
  "교본": { tide: "교본초" },
  "가거": { wave: "가거도" },
  "칠발": { wave: "칠발도" },
  "서울": { tide: "인천" },
  "경인": { tide: "인천" },
  "수원": { tide: "평택" },
  "화성": { tide: "평택" },
  "당진": { tide: "대산" },
  "서산": { tide: "태안" },
  "태안군": { tide: "태안" },
  "창원": { tide: "마산" },
  "사천": { tide: "삼천포" },
  "남해": { tide: "삼천포" },
  "순천": { tide: "광양" },
  "광양시": { tide: "광양" },
  "해남": { tide: "완도" },
  "강릉": { tide: "묵호" },
  "동해시": { wave: "동해" },
  "삼척시": { wave: "삼척" },
  "고성군": { wave: "고성" },
  "포항시": { wave: "포항", tide: "포항" },
  "울산시": { wave: "울산", tide: "울산" },
  "부산시": { tide: "부산" },
  "거제시": { wave: "거제도", tide: "거제도" },
  "통영시": { wave: "통영", tide: "통영" },
  "여수시": { tide: "여수" },
  "목포시": { tide: "목포" },
  "군산시": { tide: "군산" },
  "제주도": { tide: "제주" },
  "제주시": { tide: "제주" },
  "서귀포시": { wave: "서귀포", tide: "서귀포" },
  "속초시": { tide: "속초" },
  "울진군": { wave: "울진" },
  "백령": { tide: "백령도" },
  "연평": { tide: "연평도" },
};

export function resolveAlias(text: string): { wave?: { name: string; id: string }; tide?: { name: string; id: string } } | null {
  const sortedAliases = Object.entries(ALIASES).sort((a, b) => b[0].length - a[0].length);
  for (const [alias, target] of sortedAliases) {
    if (text.includes(alias)) {
      const result: { wave?: { name: string; id: string }; tide?: { name: string; id: string } } = {};
      if (target.wave && WAVE_STATIONS[target.wave]) {
        result.wave = { name: target.wave, id: WAVE_STATIONS[target.wave] };
      }
      if (target.tide && TIDE_STATIONS[target.tide]) {
        result.tide = { name: target.tide, id: TIDE_STATIONS[target.tide] };
      }
      if (result.wave || result.tide) return result;
    }
  }
  return null;
}

export function bestMatch(entries: [string, string][], text: string): { name: string; id: string } | null {
  const candidates: { name: string; id: string; exact: boolean }[] = [];
  for (const [name, id] of entries) {
    if (!text.includes(name)) continue;
    const idx = text.indexOf(name);
    const after = text[idx + name.length] || "";
    const isExactBoundary = !/[가-힣]/.test(after);
    candidates.push({ name, id, exact: isExactBoundary });
  }
  const exactMatch = candidates.filter(c => c.exact).sort((a, b) => b.name.length - a.name.length)[0];
  if (exactMatch) return { name: exactMatch.name, id: exactMatch.id };
  const partialMatch = candidates.sort((a, b) => b.name.length - a.name.length)[0];
  if (partialMatch) return { name: partialMatch.name, id: partialMatch.id };
  return null;
}
