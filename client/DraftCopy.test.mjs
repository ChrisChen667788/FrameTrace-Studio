import { test } from "node:test";
import assert from "node:assert/strict";
import { packDraft, unpackDraft } from "./DraftCopy.ts";
const draft = {
  brief: {
    task: "测定孔距",
    source: "基准孔 1\n目标孔 5",
    delivery: "asset",
    audience: "maintenance",
    codex: "a",
    claude: "b",
  },
  scene: {
    task: "S02",
    prompt: "前视图",
    camera: "fixed",
    constraints: "不改主体",
    box: "",
    width: 1920,
    height: 1080,
  },
};
const saved = packDraft("project", 2, draft);
test("a local backup preserves both working copies but is bound to a single revision", () => {
  assert.deepEqual(unpackDraft("project", 2, saved), draft);
  for (const args of [
    ["other", 2],
    ["project", 3],
  ])
    assert.throws(() => unpackDraft(...args, saved), /修订/);
});
test("no file imports operational state, arbitrary fields, attachments, budgets or approval", () => {
  for (const field of [
    "approved",
    "config",
    "file",
    "maxCents",
    "__proto__",
    "billing",
  ]) {
    const d = JSON.parse(saved);
    Object.defineProperty(d.data.scene, field, {
      value: true,
      enumerable: true,
    });
    assert.throws(() => unpackDraft("project", 2, JSON.stringify(d)));
  }
  for (const bad of [
    "{}",
    "null",
    '"ok"',
    "{",
    saved.replace("1920", "-1"),
    saved.replace('"asset"', '"hosted"'),
    saved.replace('"maintenance"', '"unknown"'),
  ])
    assert.throws(() => unpackDraft("project", 2, bad));
});
test("invalid dimensions and excessive text are never silently truncated", () => {
  assert.throws(() =>
    packDraft("project", 2, {
      ...draft,
      scene: { ...draft.scene, width: 4096, height: 4096 },
    }),
  );
  assert.throws(() =>
    packDraft("project", 2, {
      ...draft,
      brief: { ...draft.brief, source: "A".repeat(65537) },
    }),
  );
});
test("duplicate fields cannot silently change the project, revision or instructions", () => {
  for (const [token, conflict] of [
    ['"pid"', '"pid":"another"'],
    ['"v"', '"v": 1'],
    ['"source"', '"sour\\u0063e":"other"'],
    ['"prompt"', '"prompt":"side"'],
    ['"constraints"', '"constraints":"keep geometry unchanged"'],
    ['"scene"', '"scene": {}'],
  ]) {
    const ambiguous = saved.replace(token, conflict + ", " + token);
    assert.deepEqual(JSON.parse(ambiguous), JSON.parse(saved));
    assert.throws(() => unpackDraft("project", 2, ambiguous), /重复/);
  }
});
test("rounded fractions cannot impersonate integral revisions or dimensions", () => {
  for (const value of [
    saved.replace('"v": 2', '"v": 2.00000000000000001'),
    saved.replace('"height": 1080', '"height": 1080.00000000000000001'),
    saved.replace('"width": 1920', '"width": 1920000000000000000001e-18'),
  ]) {
    assert.deepEqual(JSON.parse(value), JSON.parse(saved));
    assert.throws(() => unpackDraft("project", 2, value), /整数/);
  }
});
test("draft text keeps embedded JSON, escapes and punctuation verbatim", () => {
  const text = '角度: 2.1e-3\n原文 {"source":1, "source":2} \\\\" : \\ / 👍';
  const modified = {
    brief: { ...draft.brief, source: text, task: "\\".repeat(65536) },
    scene: { ...draft.scene, prompt: text },
  };
  const raw = packDraft("project", 2, modified);
  const encoded = raw.replace('"source"', '"\\u0073ource"');
  for (const doc of [encoded, JSON.stringify(JSON.parse(raw))])
    assert.deepEqual(unpackDraft("project", 2, doc), modified);
});
test("a revision that is not exactly representable cannot identify an import or export", () => {
  const unsafe = Number.MAX_SAFE_INTEGER + 1;
  const other = saved.replace('"v": 2', '"v": 9007199254740993');
  assert.equal(JSON.parse(other).v, unsafe);
  assert.throws(() => packDraft("project", unsafe, draft));
  assert.throws(() => unpackDraft("project", unsafe, other));
});
