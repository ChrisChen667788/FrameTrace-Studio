import { test } from "node:test";
import assert from "node:assert/strict";
import {
  currentAdvice,
  stopped,
  canTransfer,
  readTracks,
  saveTrack,
  compareRequests,
  dispatchHistory,
  rememberPlace,
  restorePlace,
} from "./EditingPlace.ts";
import { interpret } from "./model.ts";

const film = { title: "应用简介", params: null, shots: [] };
const cad = {
  title: "零件",
  params: { kind: "flange", hole_count: 4, thickness: 8 },
  shots: [],
};

test("T003 photography requests require the exact selected CAD revision", () => {
  const request = { from: "A", to: "B", revision: 2 };
  const next = { pid: "B", v: 2, data: cad };
  assert.equal(canTransfer(request, next), true);
  for (const stale of [{ v: 3 }, { pid: "C" }, { data: film }, { pid: "A" }]) {
    assert.equal(canTransfer(request, { ...next, ...stale }), false);
  }
  const row = compareRequests("环绕一圈", film, interpret)[0];
  assert.equal(row.camera, true);
  assert.match(row.reason, /切换/);
});

test("T006 mixed requests keep the actual parameter values separate from unsupported intents", () => {
  assert(stopped("禁止改动，然后孔数改为6"));
  assert(!stopped("识别图纸，然后检查零件"));
  const before = JSON.stringify(cad);
  const rows = compareRequests(
    "孔数改为6，然后厚度改为10毫米；摄影机焦距设为35mm；剪辑旁白",
    cad,
    interpret,
  );
  assert.equal(rows.length, 4);
  assert.deepEqual(
    rows.slice(0, 2).map((r) => [r.before, r.after]),
    [
      ["4 个", "6 个"],
      ["8 mm", "10 mm"],
    ],
  );
  assert.match(rows[2].after, /35mm/);
  assert.match(rows[3].reason, /轨道/);
  assert.equal(JSON.stringify(cad), before);
  assert.deepEqual(compareRequests("摄影；".repeat(20), cad, interpret), []);
});

test("T011 four playheads preserve inactive lanes, stale sessions and invalid frames fail closed", () => {
  const x = {
    lane: 2,
    zoom: 4,
    left: 8,
    snap: true,
    positions: saveTrack([0, 12, 3, 7], 2, 45, 90),
  };
  assert.deepEqual(x.positions, [0, 12, 45, 7]);
  assert.deepEqual(readTracks(JSON.stringify(x), 90), x);
  for (const change of [
    { lane: 4 },
    { zoom: 0 },
    { positions: [1, 2, 3, 999] },
    { left: -1 },
    { snap: 1 },
  ])
    assert.equal(
      readTracks(JSON.stringify({ ...x, ...change }), 90),
      undefined,
    );
  assert.equal(readTracks(JSON.stringify(x), 40), undefined);
  assert.equal(readTracks("bad", 40), undefined);
});

test("T012 timeline consumes the undo and redo commands exactly once before the shell", () => {
  const bus = new EventTarget(),
    seen = [];
  assert.equal(dispatchHistory(bus, -1), false);
  bus.addEventListener("ft-history-step", (e) => {
    seen.push(e.detail);
    e.preventDefault();
  });
  assert.equal(dispatchHistory(bus, -1), true);
  assert.equal(dispatchHistory(bus, 1), true);
  assert.equal(dispatchHistory(bus, 0), false);
  assert.deepEqual(seen, [-1, 1]);
});

test("T038 nested focus, selection, panel state and file placeholders without file names", () => {
  const old = Object.getOwnPropertyDescriptors(globalThis);
  class El {
    children = [];
    constructor(parent) {
      this.parentElement = parent;
      parent?.children.push(this);
      this.children.item = (i) => this.children[i] ?? null;
    }
    closest() {
      return null;
    }
    matches() {
      return false;
    }
    contains() {
      return true;
    }
    getAttribute() {
      return "镜头备注";
    }
    focus() {
      this.active = true;
    }
    setSelectionRange(...s) {
      this.range = s;
    }
    scrollIntoView() {}
  }
  class Input extends El {}
  const root = new El(null);
  const node = Object.assign(new Input(new El(root)), {
    tagName: "INPUT",
    id: "",
    selectionStart: 3,
    selectionEnd: 7,
    selectionDirection: "backward",
  });
  try {
    Object.assign(globalThis, {
      HTMLElement: El,
      HTMLInputElement: Input,
      HTMLTextAreaElement: Input,
      document: {
        activeElement: node,
        querySelector: (s) => (s === ".shell" ? root : null),
        querySelectorAll: () => [{ files: [{ name: "confidential" }] }],
      },
    });
    const place = rememberPlace(true, { clips: true });
    assert.equal(place.attachments, 1);
    assert.deepEqual(place.path, [0, 0]);
    assert(!JSON.stringify(place).includes("confidential"));
    restorePlace(place);
    assert(node.active);
    assert.deepEqual(node.range, [3, 7, "backward"]);
    node.active = false;
    restorePlace({ ...place, label: "other" });
    assert(!node.active);
  } finally {
    for (const name of [
      "HTMLElement",
      "HTMLInputElement",
      "HTMLTextAreaElement",
      "document",
    ]) {
      if (old[name]) Object.defineProperty(globalThis, name, old[name]);
      else delete globalThis[name];
    }
  }
});

test("T180 stale, hidden and cross-project replies cannot switch the active view", () => {
  assert(currentAdvice(2, 2, true, "P", "P"));
  assert(!currentAdvice(2, 3, true, "P", "P"));
  assert(!currentAdvice(2, 2, false, "P", "P"));
  assert(!currentAdvice(2, 2, true, "P", "Q"));
});
