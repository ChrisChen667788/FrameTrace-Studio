// Only layout data goes into storage. Live popup handles stay in the UI.
export type Layout = {
  places: Record<string, string>;
  selected: Record<string, string>;
  folded: Record<string, boolean>;
};
export const emptyLayout = (): Layout => ({
  places: {},
  selected: {},
  folded: {},
});
export const edges = ["left", "right"] as const;

export function readLayout(raw: string | null): Layout {
  const layout = emptyLayout();
  try {
    const data = JSON.parse(raw || "{}");
    const places = data.places ?? data; // pre-preset layouts stored just the map
    for (const [name, edge] of Object.entries(places)) {
      if (
        name &&
        !Object.hasOwn(Object.prototype, name) &&
        (edge === "left" || edge === "right")
      )
        layout.places[name] = edge;
    }
    for (const edge of edges) {
      const title = data.selected?.[edge];
      if (typeof title === "string" && layout.places[title] === edge)
        layout.selected[edge] = title;
      if (
        data.folded?.[edge] === true &&
        Object.values(layout.places).includes(edge)
      )
        layout.folded[edge] = true;
    }
  } catch {
    return emptyLayout();
  }
  return layout;
}

export function edgeLayout(layout: Layout): Layout {
  const safe = emptyLayout();
  for (const [name, place] of Object.entries(layout.places)) {
    const edge = place === "left" ? place : "right";
    safe.places[name] = edge;
    if (
      layout.selected[place] === name &&
      (!safe.selected[edge] || place === edge)
    )
      safe.selected[edge] = name;
    if (edge === place && layout.folded[edge]) safe.folded[edge] = true;
  }
  // A browser restart cannot recreate a popup without another gesture.
  if (Object.values(layout.places).some((p) => p.startsWith("popup")))
    delete safe.folded.right;
  return safe;
}

export type SavedGroup = { members: string[]; selected: string };

export const panelBytes = 32768;
const format = "frametrace-panels/1";

function slots(key: string, names: string[]) {
  if (
    !/^ft\.dock\.(production|inspector|shot|workspace)\.(?:(desk|engineering|workshop|source|timeline|handoff)\.)?(cad|film)\.groups$/.test(
      key,
    ) ||
    !names.length ||
    new Set(names).size !== names.length ||
    names.some((n) => !n || Object.hasOwn(Object.prototype, n))
  )
    throw Error("当前工作区不可迁移布局。");
  return [...names].sort();
}

// The source of truth is the currently mounted UI, never the full storage map.
export function exportPanels(key: string, names: string[], layout: Layout) {
  const titles = slots(key, names);
  const visible = emptyLayout();
  for (const n of titles) {
    const loc = layout.places[n];
    if (!loc || !/^(left|right|popup[1-9]\d*)$/.test(loc)) continue;
    visible.places[n] = loc;
    if (layout.selected[loc] === n) visible.selected[loc] = n;
    if (layout.folded[loc]) visible.folded[loc] = true;
  }
  const text = JSON.stringify(
    { format, scope: key, titles, preset: JSON.parse(savePreset(visible)) },
    null,
    2,
  );
  if (new TextEncoder().encode(text).length > panelBytes)
    throw Error("布局文件过大。");
  return text;
}

function exactMap(obj: unknown, ref: object) {
  return (
    !!obj &&
    typeof obj === "object" &&
    !Array.isArray(obj) &&
    Object.keys(obj).length === Object.keys(ref).length &&
    Object.entries(ref).every(
      ([k, v]) =>
        Object.hasOwn(obj, k) && (obj as Record<string, unknown>)[k] === v,
    )
  );
}

// Rebuild from allowlisted data and reject *any* dropped fields. The tolerant
// reader for old local preferences is not a file import validator.
export function importPanels(text: string, key: string, names: string[]) {
  const invalid = Error("请选择完整的镜证布局文件，不能添加其他字段。");
  if (new TextEncoder().encode(text).length > panelBytes)
    throw Error("布局文件超过 32 KiB。");
  let d;
  try {
    d = JSON.parse(text);
  } catch {
    throw invalid;
  }
  if (
    !d ||
    !exactMap(d, { format, scope: d.scope, titles: d.titles, preset: d.preset })
  )
    throw invalid;
  const titles = slots(key, names);
  if (
    d.scope !== key ||
    !Array.isArray(d.titles) ||
    d.titles.length !== titles.length ||
    titles.some((n, i) => n !== d.titles[i])
  )
    throw Error("请切换到与导出时相同的工作区和面板。");
  const preset = d.preset;
  if (
    !preset ||
    !Array.isArray(preset.windows) ||
    !exactMap(preset, {
      places: preset.places,
      selected: preset.selected,
      folded: preset.folded,
      windows: preset.windows,
    })
  )
    throw invalid;
  const raw = JSON.stringify(preset);
  const next = readLayout(raw);
  const windows = savedGroups(raw, titles);
  if (
    !exactMap(preset.places, next.places) ||
    !exactMap(preset.selected, next.selected) ||
    !exactMap(preset.folded, next.folded) ||
    Object.keys(next.places).some((n) => !titles.includes(n)) ||
    windows.length !== preset.windows.length ||
    windows.some(
      (g, i) =>
        !exactMap(preset.windows[i], {
          members: preset.windows[i].members,
          selected: g.selected,
        }),
    ) ||
    (windows.length && next.folded.right)
  )
    throw invalid;
  // JSON.parse accepts duplicate fields. Count member names after checking
  // every object and leaf, so a shadowed field cannot slip past the preview.
  const keys = (s: string) => s.match(/"(?:\\.|[^"\\])*"\s*:/g)?.length;
  if (keys(text) !== keys(JSON.stringify(d))) throw invalid;
  return { raw: JSON.stringify({ ...next, windows }), next, windows };
}

export function replacePreset(
  storage: Pick<Storage, "getItem" | "setItem" | "removeItem">,
  key: string,
  expected: string | null,
  next: string | null,
) {
  const k = key + ".saved";
  if (storage.getItem(k) !== expected)
    throw Error("已存布局已变化，请重新预览。");
  if (next === null) storage.removeItem(k);
  else storage.setItem(k, next);
}

// Persist names, not window handles, input contents, screen labels or positions.
// Deserializing a preset alone never opens a new window.
export function savePreset(layout: Layout) {
  const windows: SavedGroup[] = [];
  for (const group of new Set(Object.values(layout.places))) {
    if (!/^popup[1-9]\d*$/.test(group)) continue;
    const members = Object.keys(layout.places).filter(
      (name) => layout.places[name] === group,
    );
    const selected = layout.selected[group];
    windows.push({
      members,
      selected: members.includes(selected) ? selected : members[0],
    });
  }
  return JSON.stringify({ ...edgeLayout(layout), windows });
}

export function savedGroups(
  raw: string | null,
  mounted: string[],
): SavedGroup[] {
  if (!raw || raw.length > 65536) return [];
  let groups: unknown;
  try {
    groups = JSON.parse(raw)?.windows;
  } catch {
    return [];
  }
  if (!Array.isArray(groups)) return [];
  const { places } = readLayout(raw);
  const seen = new Set<string>();
  const result: SavedGroup[] = [];
  for (const group of groups) {
    const members: unknown = group?.members;
    if (
      !Array.isArray(members) ||
      !members.includes(group.selected) ||
      new Set(members).size !== members.length ||
      !members.every(
        (n) => typeof n === "string" && places[n] === "right" && !seen.has(n),
      )
    )
      return [];
    members.forEach((n) => seen.add(n));
    // A conditional tab can disappear on a different workspace page. Wait
    // for the entire group instead of silently opening a subset.
    if (members.every((n) => mounted.includes(n)))
      result.push({ members, selected: group.selected });
  }
  return result;
}

export function restoreGroup(layout: Layout, group: SavedGroup, dest: string) {
  const next = group.members.reduce(
    (state, title) => placePanel(state, title, dest),
    layout,
  );
  return placePanel(next, group.selected, dest);
}

export function adjacentTab(key: string, index: number, count: number) {
  if (count < 1 || index < 0 || index >= count) return;
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  if (key === "ArrowLeft") return (index + count - 1) % count;
  if (key === "ArrowRight") return (index + 1) % count;
}

export function placePanel(layout: Layout, name: string, dest: string): Layout {
  const { places, selected, folded } = layout;
  const next = {
    places: { ...places },
    selected: { ...selected },
    folded: { ...folded },
  };
  const origin = places[name];
  if (dest) {
    next.places[name] = dest;
    next.selected[dest] = name;
    delete next.folded[dest];
  } else delete next.places[name];
  if (origin && origin !== dest && selected[origin] === name)
    delete next.selected[origin];
  if (origin && !Object.values(next.places).includes(origin))
    delete next.folded[origin];
  return next;
}

export function returnGroup(layout: Layout, group: string): Layout {
  let next = layout;
  for (const [name, place] of Object.entries(layout.places))
    if (place === group) next = placePanel(next, name, "");
  return next;
}

export function arrange(
  layout: Layout,
  names: string[],
  preset: "left" | "right" | "split" | "",
) {
  // Leave panels on other pages alone. The first tab on each side is active.
  return names.reduceRight(
    (next, name, index) =>
      placePanel(next, name, preset === "split" ? edges[index % 2] : preset),
    layout,
  );
}

export type ScreenArea = {
  availLeft: number;
  availTop: number;
  availWidth: number;
  availHeight: number;
};
export function visibleOnScreen(
  screens: ScreenArea[],
  win: Pick<Window, "screenX" | "screenY" | "outerWidth" | "outerHeight">,
) {
  // Keep at least a draggable portion of the title bar on a remaining display.
  return screens.some(
    (s) =>
      Math.min(s.availLeft + s.availWidth, win.screenX + win.outerWidth) -
        Math.max(s.availLeft, win.screenX) >=
        80 &&
      win.screenY >= s.availTop - 16 &&
      win.screenY + 48 <= s.availTop + s.availHeight,
  );
}
