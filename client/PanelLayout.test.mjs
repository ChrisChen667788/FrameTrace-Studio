import { test } from "node:test";
import assert from "node:assert/strict";
import {
  adjacentTab,
  arrange,
  edgeLayout,
  emptyLayout,
  exportPanels,
  importPanels,
  replacePreset,
  placePanel,
  readLayout,
  returnGroup,
  restoreGroup,
  savedGroups,
  savePreset,
  visibleOnScreen,
} from "./PanelLayout.ts";

const scope = "ft.dock.production.film.groups",
  names = ["工具搜索", "经验助手", "其他"];
function portable() {
  const a = placePanel(emptyLayout(), "工具搜索", "popup42");
  const b = placePanel(a, "经验助手", "popup42");
  const c = placePanel(b, "其他", "left");
  c.folded.left = true;
  return exportPanels(scope, names, placePanel(c, "非本页面板", "right"));
}
test("portable layouts transfer only mounted slots and fallback to a visible edge", () => {
  const file = portable();
  assert.doesNotMatch(file, /popup|非本页面板|screenX/);
  const { next, windows, raw } = importPanels(
    file,
    scope,
    [...names].reverse(),
  );
  assert.equal(next.folded.left, true);
  assert.equal(next.places["经验助手"], "right");
  assert.deepEqual(windows, savedGroups(raw, names));
  assert.equal(windows[0].selected, "经验助手");
  assert.equal(
    restoreGroup(next, windows[0], "popup1").selected.popup1,
    "经验助手",
  );
  assert.deepEqual(
    importPanels(exportPanels(scope, names, emptyLayout()), scope, names).next,
    emptyLayout(),
  );
});
test("portable layouts refuse different panes, workspace or excess bytes", () => {
  assert.throws(() =>
    importPanels(portable().replace("{", '{"format":"shadow",'), scope, names),
  );
  assert.throws(() =>
    importPanels(
      portable().replace('"members":', '"members":[],"members":'),
      scope,
      names,
    ),
  );
  assert.throws(() => importPanels(portable(), scope, names.slice(1)));
  assert.throws(() =>
    importPanels(portable(), scope.replace("film", "cad"), names),
  );
  assert.throws(() => exportPanels("customer/path", names, emptyLayout()));
  assert.throws(() => importPanels("页".repeat(12000), scope, names), /32 KiB/);
});
test("malformed or enriched files cannot silently discard a pane or carry extra data", () => {
  for (const change of [
    (d) => (d.path = "x"),
    (d) => (d.format = "other"),
    (d) => (d.preset.customer = "x"),
    (d) => (d.preset.places["其他"] = "popup2"),
    (d) => (d.preset.places["陌生"] = "left"),
    (d) => (d.preset.selected.left = "工具搜索"),
    (d) => (d.preset.folded.right = true),
    (d) => d.preset.windows.push(d.preset.windows[0]),
    (d) => (d.preset.windows[0].x = 2),
    (d) => d.preset.windows[0].members.push("工具搜索"),
    (d) => (d.preset.windows[0].selected = "其他"),
    (d) => (d.preset.windows[0].members = []),
    (d) => (d.preset.windows = [null]),
    (d) => (d.preset.selected = null),
    (d) => (d.preset.places = JSON.parse('{"__proto__":"right"}')),
  ]) {
    const d = JSON.parse(portable());
    change(d);
    assert.throws(
      () => importPanels(JSON.stringify(d), scope, names),
      String(change),
    );
  }
});
test("preset swap and rollback guard against stale preview, quota failure and absent baseline", () => {
  const key = scope + ".saved";
  const store = new Map([[scope, "live"]]);
  const storage = {
    getItem: (k) => store.get(k) ?? null,
    setItem: (k, v) => store.set(k, v),
    removeItem: (k) => store.delete(k),
  };
  const raw = importPanels(portable(), scope, names).raw;
  replacePreset(storage, scope, null, raw);
  assert.equal(store.get(key), raw);
  assert.throws(() => replacePreset(storage, scope, null, "late"));
  replacePreset(storage, scope, raw, null);
  assert.equal(store.size, 1);
  store.set(key, "old");
  assert.throws(() =>
    replacePreset(
      {
        ...storage,
        setItem() {
          throw Error("quota");
        },
      },
      scope,
      "old",
      raw,
    ),
  );
  assert.equal(store.get(key), "old");
  replacePreset(storage, scope, "old", raw);
  store.set(key, "another");
  assert.throws(() => replacePreset(storage, scope, raw, "old"));
  assert.equal(store.get(key), "another");
  assert.equal(store.get(scope), "live");
});

test("saved groups reopen by gesture, preserve the selected editor and never store screen addresses", () => {
  let source = placePanel(emptyLayout(), "原片", "right");
  source = placePanel(source, "字幕", "popup1");
  source = placePanel(source, "调色", "popup1");
  source = placePanel(source, "分镜", "popup2");
  source = placePanel(source, "字幕", "popup1");
  const raw = savePreset({ ...source, draft: "private", screenX: 1400 });
  assert(!/private|screenX|popup/.test(raw));
  const startup = readLayout(raw);
  assert.deepEqual(new Set(Object.values(startup.places)), new Set(["right"]));
  const windows = savedGroups(raw, ["原片", "字幕", "调色", "分镜"]);
  assert.deepEqual(windows, [
    { members: ["字幕", "调色"], selected: "字幕" },
    { members: ["分镜"], selected: "分镜" },
  ]);
  assert.deepEqual(savedGroups(raw, ["字幕", "分镜"]), [windows[1]]);
  const again = restoreGroup(startup, windows[0], "popup7");
  assert.deepEqual(again.places, {
    原片: "right",
    字幕: "popup7",
    调色: "popup7",
    分镜: "right",
  });
  assert.equal(again.selected.popup7, "字幕");
  assert.equal(again.selected.right, "原片");
  assert.equal(startup.places.字幕, "right");
  assert.equal(
    restoreGroup(startup, windows[0], "right").selected.right,
    "字幕",
  );
});

test("stale, duplicate or malformed windows never take over another panel", () => {
  const group = { members: ["编辑"], selected: "编辑" };
  for (const windows of [
    null,
    [],
    [null],
    [group, group],
    [42],
    [{ ...group, selected: "ghost" }],
    [{ ...group, members: ["编辑", "编辑"] }],
    [{ ...group, members: ["编辑", "__proto__"] }],
  ]) {
    assert.deepEqual(
      savedGroups(JSON.stringify({ places: { 编辑: "right" }, windows }), [
        "编辑",
      ]),
      [],
    );
  }
  for (const raw of ["{", null, "null", '{"编辑":"right"}'])
    assert.deepEqual(savedGroups(raw, ["编辑"]), []);
});

test("tab navigation wraps without turning input keys into navigation", () => {
  assert.equal(adjacentTab("ArrowRight", 2, 3), 0);
  assert.equal(adjacentTab("ArrowLeft", 0, 3), 2);
  assert.equal(adjacentTab("Home", 2, 3), 0);
  assert.equal(adjacentTab("End", 0, 3), 2);
  for (const key of ["Enter", "Tab", "Escape", "k"])
    assert.equal(adjacentTab(key, 0, 3), undefined);
  assert.equal(adjacentTab("Home", -1, 0), undefined);
});

test("legacy side tabs migrate without persisting stale window IDs or form fields", () => {
  const raw =
    '{"工具搜索":"left","原文依据":"right","失效":"popup7","__proto__":"left","草稿":"未提交文案"}';
  assert.deepEqual(readLayout(raw), {
    places: { 工具搜索: "left", 原文依据: "right" },
    selected: {},
    folded: {},
  });
  for (const bad of [
    null,
    "null",
    "{",
    "42",
    '{"places":{},"folded":{"left":true},"selected":{"right":"不存在"}}',
  ])
    assert.deepEqual(readLayout(bad), emptyLayout());
});

test("split, merge and return affect only the currently mounted page", () => {
  const initial = placePanel(emptyLayout(), "草稿架", "left");
  const names = ["项目简报", "任务清单", "编辑人"];
  const split = arrange(initial, names, "split");
  assert.deepEqual(split.places, {
    草稿架: "left",
    项目简报: "left",
    任务清单: "right",
    编辑人: "left",
  });
  assert.deepEqual(split.selected, { left: "项目简报", right: "任务清单" });
  const merged = arrange(split, names, "right");
  assert.equal(merged.selected.right, "项目简报");
  assert.deepEqual(arrange(merged, names, "").places, initial.places);
  assert.deepEqual(initial.selected, { left: "草稿架" });
});

test("restoring a saved layout keeps visible folded edges and places popups in reach", () => {
  const layout = arrange(emptyLayout(), ["审阅", "参数"], "split");
  layout.folded = { left: true, right: true };
  const next = placePanel(layout, "镜头", "popup1");
  const stored = JSON.stringify(edgeLayout(next));
  assert(!stored.includes("popup"));
  assert.deepEqual(readLayout(stored), {
    places: { 审阅: "left", 参数: "right", 镜头: "right" },
    selected: { left: "审阅", right: "参数" },
    folded: { left: true },
  });
  assert.equal(next.places["镜头"], "popup1");
});

test("two lost windows can be returned in the same batch, including duplicate notifications", () => {
  let layout = placePanel(emptyLayout(), "画面", "popup1");
  layout = placePanel(layout, "字幕", "popup1");
  layout = placePanel(layout, "场记", "popup2");
  layout = placePanel(layout, "原片", "left");
  for (const group of ["popup1", "popup2", "popup1"])
    layout = returnGroup(layout, group);
  assert.deepEqual(layout, placePanel(emptyLayout(), "原片", "left"));
});

test("removing the selected tab clears stale state and adding a new panel opens the edge", () => {
  const layout = arrange(emptyLayout(), ["镜头", "文字"], "left");
  layout.folded.left = true;
  const moved = placePanel(layout, "镜头", "right");
  assert.equal(moved.selected.left, undefined);
  assert.equal(moved.selected.right, "镜头");
  assert.deepEqual(placePanel(moved, "场记", "left").folded, {});
  assert.deepEqual(returnGroup(moved, "left").folded, {});
});

test("screen visibility accepts negative display offsets but rejects a lost title bar", () => {
  const left = {
    availLeft: -1920,
    availTop: -200,
    availWidth: 1920,
    availHeight: 1080,
  };
  const main = { ...left, availLeft: 0, availTop: 0 };
  const win = {
    screenX: -1400,
    screenY: -150,
    outerWidth: 500,
    outerHeight: 680,
  };
  assert(visibleOnScreen([main, left], win));
  assert(!visibleOnScreen([main], win));
  assert(!visibleOnScreen([main], { ...win, screenX: 100 }));
  assert(!visibleOnScreen([main], { ...win, screenX: -430, screenY: 40 }));
  assert(visibleOnScreen([main], { ...win, screenX: -420, screenY: 40 }));
  assert(!visibleOnScreen([], win));
});
