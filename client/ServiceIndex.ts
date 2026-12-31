export type ServiceRow = {
  id: string;
  label: string;
  model: string;
  version: string;
  protocol: string;
  steps: string[];
  media: string[];
  source: "builtin" | "admin";
  zone: string;
  enabled: boolean;
  probe: string | null;
  max_inflight: number;
  timeout_s: number;
  provider?: string;
};
export const areas: Record<string, string> = {
  machine: "本机",
  lan: "内网",
  external: "云端",
};
export const originName = (row: ServiceRow) =>
  row.source === "builtin" ? "内置" : "管理员登记";
const normalized = (v: string) =>
  v.normalize("NFKC").trim().toLocaleLowerCase();
export function filterServices(
  rows: ServiceRow[],
  labels: Record<string, string>,
  query: string,
  area = "",
  step = "",
) {
  const words = normalized(query).split(/\s+/).filter(Boolean);
  return rows.filter((x) => {
    if ((area && x.zone !== area) || (step && !x.steps.includes(step)))
      return false;
    const text = normalized(
      [
        x.label,
        x.model,
        x.id,
        x.version,
        x.protocol,
        x.provider,
        originName(x),
        areas[x.zone],
        ...x.media,
        ...x.steps,
        ...x.steps.map((y) => labels[y]),
      ].join(" "),
    );
    return words.every((word) => text.includes(word));
  });
}
export function togglePair(pair: string[], id: string) {
  if (pair.includes(id)) return pair.filter((key) => key !== id);
  return pair.length >= 2 ? pair : [...pair, id];
}
export function deltaLabel(change: {
  added: string[];
  changed: string[];
  removed: string[];
  restored_from: number | null;
}) {
  const effects = [
    change.restored_from != null ? "回到 R" + change.restored_from : "",
    change.added.length ? "新增 " + change.added.length + " 项" : "",
    change.changed.length ? "更改 " + change.changed.length + " 项" : "",
    change.removed.length ? "移除 " + change.removed.length + " 项" : "",
  ].filter(Boolean);
  return effects.join(" · ") || "调整美术外发许可";
}
