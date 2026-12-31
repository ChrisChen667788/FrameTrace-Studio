import test from "node:test";
import assert from "node:assert/strict";
import {
  freshInputs,
  confirmation,
  encodeDraft,
  decodeDraft,
  mayCache,
  storeDraft,
} from "./WorkshopDraft.ts";
const fields = [
  { key: "author", type: "text", default: "" },
  { key: "scope", type: "select", default: "A", options: ["A", "B"] },
  { key: "allow", type: "bool", default: false },
  { key: "confirmed", type: "bool", default: false },
  { key: "lock", type: "bool", default: false },
  { key: "asset", type: "file", default: null },
  { key: "n", type: "number", default: 3 },
  { key: "grid", type: "json", default: [] },
];
test("review checkboxes compose, but edits, undo, reload and history clear confirmations", () => {
  const original = {
    author: "A",
    allow: true,
    confirmed: true,
    lock: true,
    asset: "file",
  };
  for (const key of ["allow", "confirmed"])
    assert.deepEqual(freshInputs(fields, original, key), original);
  for (const key of [undefined, "asset", "author", "lock"])
    assert.deepEqual(freshInputs(fields, original, key), {
      ...original,
      allow: false,
      confirmed: false,
    });
  assert.deepEqual(decodeDraft(fields, encodeDraft(fields, original)), {
    author: "A",
    lock: true,
  });
  assert.deepEqual(
    decodeDraft(fields, '{"allow":true,"confirmed":true,"scope":"A"}'),
    { scope: "A" },
  );
  assert.equal(original.confirmed, true);
});
test("bad drafts cannot set file inputs, unknown keys, invalid options or disguised booleans", () => {
  for (const v of [
    "{",
    "null",
    "[]",
    "4",
    '{"unknown":0}',
    '{"asset":"disk"}',
    '{"__proto__":{}}',
    '{"author":{}}',
    '{"scope":"C"}',
    '{"lock":"false"}',
    '{"n":1e999}',
    '{"n":"nan"}',
  ])
    assert.throws(() => decodeDraft(fields, v));
  const editing = { n: "", grid: "[", author: "", lock: false };
  assert.deepEqual(decodeDraft(fields, JSON.stringify(editing)), editing);
});
test("protected draft exclusions are applied during read and write", () => {
  for (const id of ["n001", "n089", "n091", "v501", "x504", "x601"])
    assert.equal(mayCache(id), false);
  assert.equal(mayCache("v100"), true);
  for (const k of [
    "consent",
    "approved",
    "okA",
    "okB",
    "okC",
    "c4",
    "review",
    "confirm",
    "trusted",
    "apply",
  ])
    assert(confirmation({ key: k, type: "bool", default: false }));
  assert(!confirmation({ key: "unit", type: "text", default: "" }));
});
test("failed write cannot resurrect a previous revision of a draft", () => {
  const saved = new Map([
    ["old", "A"],
    ["other", "B"],
  ]);
  globalThis.sessionStorage = {
    setItem() {
      throw Error();
    },
    removeItem: (k) => saved.delete(k),
  };
  try {
    assert.equal(storeDraft("old", "C"), false);
    assert.deepEqual([...saved], [["other", "B"]]);
  } finally {
    delete globalThis.sessionStorage;
  }
});
