import { test } from "node:test";
import assert from "node:assert/strict";
import {
  emptyShape,
  validateFields,
  itemShape,
  fileDigest,
} from "./MaterialSchema.ts";
import { toFrame } from "./PinTime.ts";
import { composing, editKey, factoryKeys, parseEditKeys } from "./EditKeys.ts";

test("blank material templates keep tuples and types without copying observations", () => {
  const shape = {
    p: [1, 2, 3],
    links: ["id"],
    triangles: [
      [1, 2, 3],
      [4, 5, 6],
    ],
    reviewed: true,
    entries: [{ id: "A", pixels: 18 }],
  };
  assert.deepEqual(emptyShape(shape), {
    p: [null, null, null],
    links: [""],
    triangles: [[null, null, null]],
    reviewed: null,
    entries: [{ id: "", pixels: null }],
  });
  assert.deepEqual(Object.keys(itemShape([], "orders")), [
    "id",
    "request_sha256",
    "state",
  ]);
  assert.equal(itemShape([], "closed"), "");
});
test("nested types, blank numbers, nullable film scores and out-of-range values", () => {
  const action = {
    id: "film_scores",
    example: { samples: [{ correct: true, id: "A", replay: false }] },
    requires: ["samples"],
  };
  validateFields(action, {
    samples: [{ id: "C", correct: null, replay: null }],
  });
  assert.throws(
    () =>
      validateFields(action, {
        samples: [{ id: "", correct: null, replay: null }],
      }),
    /samples\[1\].id/,
  );
  const spec = { id: "test", requires: ["measure"], example: { measure: 1 } };
  for (const n of [null, NaN, Infinity, "2", Number.MAX_SAFE_INTEGER + 1])
    assert.throws(() => validateFields(spec, { measure: n }));
  validateFields(spec, { measure: 0 });
});
test("media digest reads the supplied bytes only and rejects oversized or empty files", async () => {
  assert.equal(
    await fileDigest(new Blob(["abc"])),
    "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
  );
  await assert.rejects(() => fileDigest(new Blob([])), /64 MB/);
  await assert.rejects(() => fileDigest({ size: 67108865 }), /64 MB/);
});
test("source-time conversion avoids millisecond rounding and refuses out-of-segment jumps", () => {
  assert.equal(toFrame(1, 24, 1, 24, 120), 1);
  assert.equal(toFrame(24000, 24000, 1001, 24, 30000), 24024);
  assert.equal(toFrame(48, 24000, 1001, 24, 60, 40), 8);
  for (const values of [
    [-1, 24, 1, 24, 10],
    [1, 0, 1, 24, 10],
    [10, 24, 1, 24, 10],
    [2, 24, 1, 24, 10, 3],
    [1.5, 24, 1, 24, 10],
  ])
    assert.equal(toFrame(...values), undefined);
});
test("remapping removes old bindings and protects system shortcuts and composition", () => {
  const keys = parseEditKeys(
    JSON.stringify({ ...factoryKeys, ArrowRight: "v", s: "a" }),
  );
  assert.equal(editKey({ key: "v" }, keys), "ArrowRight");
  assert.equal(editKey({ key: "ArrowRight" }, keys), "");
  assert.equal(editKey({ key: "s", ctrlKey: true }, keys), "s");
  for (const e of [
    { key: "v", isComposing: true },
    { key: "v", keyCode: 229 },
    { key: "Dead" },
    { key: "Process" },
  ]) {
    assert(composing(e));
    assert.equal(editKey(e, keys), "");
  }
  for (const value of [
    "{",
    JSON.stringify({ ...keys, k: "j" }),
    JSON.stringify({ ...keys, l: "Tab" }),
  ])
    assert.deepEqual(parseEditKeys(value), factoryKeys);
});
