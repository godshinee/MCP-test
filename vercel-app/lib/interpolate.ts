/**
 * 결측값(null)을 선형보간으로 채우는 함수.
 * - 전후 유효값이 모두 있으면: 선형보간 (거리 가중 평균)
 * - 한쪽만 있으면: 해당 값으로 채움 (forward/backward fill)
 * - 원본 배열은 변경하지 않고 새 배열을 반환합니다.
 *
 * @param data - datetime이 정렬된 데이터 배열
 * @param key - 보간할 숫자 필드 이름
 * @returns { filled: 보간된 배열, filledCount: 보간된 건수 }
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function fillNearestNeighbor<T>(
  data: T[],
  key: keyof T & string,
): { filled: T[]; filledCount: number } {
  if (data.length === 0) return { filled: [], filledCount: 0 };

  const filled = data.map((d) => ({ ...d }));
  let filledCount = 0;

  const get = (row: T): number | null => {
    const v = (row as Record<string, unknown>)[key];
    return typeof v === "number" ? v : null;
  };

  for (let i = 0; i < filled.length; i++) {
    if (get(filled[i]) != null) continue;

    // 앞쪽에서 가장 가까운 유효값
    let prev: number | null = null;
    let prevDist = Infinity;
    for (let j = i - 1; j >= 0; j--) {
      const v = get(filled[j]);
      if (v != null) { prev = v; prevDist = i - j; break; }
    }

    // 뒤쪽에서 가장 가까운 유효값
    let next: number | null = null;
    let nextDist = Infinity;
    for (let j = i + 1; j < filled.length; j++) {
      const v = get(filled[j]);
      if (v != null) { next = v; nextDist = j - i; break; }
    }

    let value: number | null = null;
    if (prev != null && next != null) {
      // 선형보간: 거리에 반비례하는 가중 평균
      const total = prevDist + nextDist;
      value = prev * (nextDist / total) + next * (prevDist / total);
    } else if (prev != null) {
      value = prev;
    } else if (next != null) {
      value = next;
    }

    if (value != null) {
      (filled[i] as Record<string, unknown>)[key] = Math.round(value * 100) / 100;
      filledCount++;
    }
  }

  return { filled, filledCount };
}

/**
 * 이동평균(Moving Average)으로 관측 노이즈를 부드럽게 하는 함수.
 * - 각 데이터 포인트를 전후 window 범위의 평균으로 교체
 * - null 값은 건너뛰고, 유효값만으로 평균 계산
 * - 원본 배열은 변경하지 않고 새 배열을 반환
 *
 * @param data - 데이터 배열
 * @param key - 평활할 숫자 필드 이름
 * @param windowSize - 전후 포함 총 윈도우 크기 (홀수 권장, 기본 5)
 */
export function movingAverage<T>(
  data: T[],
  key: keyof T & string,
  windowSize: number = 5,
): T[] {
  if (data.length === 0) return [];

  const result = data.map((d) => ({ ...d }));
  const half = Math.floor(windowSize / 2);

  const get = (row: T): number | null => {
    const v = (row as Record<string, unknown>)[key];
    return typeof v === "number" ? v : null;
  };

  for (let i = 0; i < result.length; i++) {
    if (get(data[i]) == null) continue;

    let sum = 0;
    let count = 0;
    for (let j = Math.max(0, i - half); j <= Math.min(data.length - 1, i + half); j++) {
      const v = get(data[j]);
      if (v != null) {
        sum += v;
        count++;
      }
    }
    if (count > 0) {
      (result[i] as Record<string, unknown>)[key] = Math.round((sum / count) * 100) / 100;
    }
  }

  return result;
}
