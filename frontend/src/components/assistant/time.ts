/** The API sends UTC times without a zone marker. */
export function parseUtc(iso: string) {
  return new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z");
}

export function ago(iso: string) {
  const mins = Math.round((Date.now() - parseUtc(iso).getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours} h ago`;
  return parseUtc(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}
