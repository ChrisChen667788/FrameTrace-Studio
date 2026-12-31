import { test } from "node:test";
import assert from "node:assert/strict";
import { factoryKeys } from "./EditKeys.ts";
import {
  fileLimit,
  keyStore,
  keyTools,
  profileKey,
  workspaceDefaults,
} from "./KeyTransfer.ts";

const tools = keyTools(factoryKeys);
const other = () => ({
  workspace: { ...workspaceDefaults, main: "Mod+Alt+0" },
  edit: { ...factoryKeys, j: "x" },
});
const storage = () => {
  const data = new Map();
  let writes = 0;
  return {
    data,
    get writes() {
      return writes;
    },
    getItem: (k) => data.get(k) ?? null,
    setItem(k, v) {
      writes++;
      data.set(k, v);
    },
  };
};
test("export only the two whitelisted key groups, never storage history or unrelated values", () => {
  const port = storage();
  port.data.set("ft.project.private", "private");
  port.data.set("ft.workspace.keys.1", JSON.stringify(other().workspace));
  port.data.set("ft.edit.keys.1", JSON.stringify(other().edit));
  const live = tools.read(port);
  const raw = tools.encode(live.current);
  assert.deepEqual(live.current, other());
  assert.deepEqual(Object.keys(JSON.parse(raw)), [
    "format",
    "workspace",
    "edit",
  ]);
  assert.ok(!/private|previous|profile|viewport|agent/.test(raw));
  assert.deepEqual(tools.decode(raw), other());
  assert.equal(port.writes, 0);
  assert.throws(() => tools.encode({ ...live.current, secret: "private" }));
});
test("legacy records with extensions cannot leak into an export", () => {
  const port = storage();
  port.data.set(
    "ft.workspace.keys.1",
    JSON.stringify({ ...other().workspace, project: "private" }),
  );
  port.data.set("ft.edit.keys.1", JSON.stringify({ ...other().edit, s: "x" }));
  assert.deepEqual(tools.read(port), tools.defaults);
});
test("preview is read-only, confirms both groups in one write and undo survives a reload", () => {
  const port = storage();
  const base = tools.read(port);
  const keys = tools.decode(tools.encode(other()));
  assert.equal(port.writes, 0);
  const state = tools.commit(port, base, { kind: "import", keys });
  assert.equal(port.writes, 1);
  assert.deepEqual(state, { current: other(), previous: base.current });
  assert.deepEqual(tools.read(port), state);
  const restored = tools.commit(port, tools.read(port), { kind: "undo" });
  assert.deepEqual(restored, base);
  assert.deepEqual(tools.read(port), base);
  assert.equal(port.writes, 2);
  assert.throws(() => tools.commit(port, restored, { kind: "undo" }));
});
test("a stale preview or undo cannot overwrite a newer tab", () => {
  const port = storage();
  const base = tools.read(port);
  const current = tools.commit(port, base, { kind: "import", keys: other() });
  assert.throws(
    () => tools.commit(port, base, { kind: "import", keys: other() }),
    /更新/,
  );
  const updated = other();
  updated.edit.j = "p";
  const saved = tools.commit(port, current, { kind: "save", keys: updated });
  assert.equal(saved.previous, null);
  assert.throws(() => tools.commit(port, current, { kind: "undo" }), /更新/);
  assert.deepEqual(tools.read(port).current, updated);
  assert.equal(port.writes, 2);
});
test("second import replaces undo; reimport of the active set never consumes it", () => {
  const port = storage();
  const current = tools.commit(port, tools.read(port), {
    kind: "import",
    keys: other(),
  });
  const next = tools.commit(port, current, {
    kind: "import",
    keys: tools.defaults.current,
  });
  assert.deepEqual(next.previous, other());
  assert.deepEqual(
    tools.commit(port, next, { kind: "import", keys: next.current }),
    next,
  );
  assert.equal(port.writes, 2);
  assert.deepEqual(tools.commit(port, next, { kind: "undo" }).current, other());
});
test("failed storage writes do not switch active keys, erase undo or publish partial updates", () => {
  const port = storage();
  const write = port.setItem;
  let events = 0;
  const old = globalThis.window;
  globalThis.window = { localStorage: port, addEventListener() {} };
  try {
    const model = keyStore(factoryKeys);
    const before = model.snapshot();
    const cancel = model.subscribe(() => events++);
    const change = { kind: "import", keys: other() };
    port.setItem = () => {
      throw Error("quota");
    };
    assert.throws(() => model.update(before, change), /未保存/);
    assert.equal(events, 0);
    assert.equal(model.snapshot(), before);
    assert.equal(port.data.size, 0);
    port.setItem = write;
    model.update(before, change);
    assert.equal(events, 1);
    const active = model.snapshot();
    port.setItem = () => {
      throw Error("blocked");
    };
    assert.throws(() => model.update(active, { kind: "undo" }), /未保存/);
    assert.equal(model.snapshot(), active);
    assert.deepEqual(model.read(port), active);
    assert.equal(events, 1);
    cancel();
  } finally {
    if (old === undefined) delete globalThis.window;
    else globalThis.window = old;
  }
});
test("unreadable profile cannot be overwritten by saving fallback defaults", () => {
  const port = storage();
  port.data.set(profileKey, "{broken");
  assert.throws(() =>
    tools.commit(port, tools.defaults, { kind: "import", keys: other() }),
  );
  assert.equal(port.getItem(profileKey), "{broken");
  assert.equal(port.writes, 0);
});
test("reject duplicated member names, malformed JSON and oversized payloads", () => {
  const raw = tools.encode(other());
  for (const bad of [
    raw.replace("{", '{"format":"x",'),
    raw.replace('"j":', '"\\u006a":"x","j":'),
    "null",
    "[]",
    "{",
    raw + " ".repeat(fileLimit),
  ])
    assert.throws(() => tools.decode(bad));
});
for (const [name, mutate] of [
  ["workspace conflict", (x) => (x.workspace.main = x.workspace.desk)],
  ["edit conflict", (x) => (x.edit.j = x.edit.l)],
  ["extra property", (x) => (x.project = "hidden")],
  ["unknown command", (x) => (x.edit.custom = "r")],
  [
    "workspace injection",
    (x) =>
      Object.defineProperty(x.workspace, "__proto__", {
        value: "private",
        enumerable: true,
      }),
  ],
  ["missing action", (x) => delete x.workspace.detach],
  ["modified version", (x) => (x.format = "frametrace-keys/2")],
  ["bad workspace chord", (x) => (x.workspace.main = "Mod+A")],
  ["bad edit key", (x) => (x.edit.s = "Shift+J")],
  ["numeric value", (x) => (x.edit.z = 3)],
]) {
  test("reject " + name, () => {
    const payload = JSON.parse(tools.encode(other()));
    mutate(payload);
    assert.throws(() => tools.decode(JSON.stringify(payload)));
  });
}
