/** A round axis top at or above `max`, split into `parts` round steps. */
export function niceTicks(max: number, parts = 4): number[] {
  if (max <= 0) return [0, 1];
  const raw = max / parts;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw)!;
  const ticks = [0];
  while (ticks[ticks.length - 1] < max) ticks.push(ticks.length * step);
  return ticks;
}
