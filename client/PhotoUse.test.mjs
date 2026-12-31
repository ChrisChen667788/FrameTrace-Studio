import { test } from "node:test";
import assert from "node:assert/strict";
import { changesOnUse, readOriginal } from "./PhotoUse.ts";
const bytes = new Uint8Array([0, 255, 126, 41]);
const uri = "data:image/png;base64," + Buffer.from(bytes).toString("base64");
test("photo handoff preserves the server payload including non-ASCII bytes", async () => {
  const p = readOriginal("机组/P01", uri, 3840, 2160);
  assert.equal(p.file.name, "机组_P01.png");
  assert.equal(p.file.type, "image/png");
  assert.deepEqual(new Uint8Array(await p.file.arrayBuffer()), bytes);
});
test("reject malformed service data before changing the current selection", () => {
  for (const x of [
    uri + "0",
    uri.slice(0, -2) + "\t ",
    uri.replace("png", "svg+xml"),
    "data:image/png;base64,",
    "http://example.com",
  ])
    assert.throws(() => readOriginal("A", x, 16, 16), /未更改/);
  for (const [w, h] of [
    [15, 16],
    [4096, 4096],
    [800, 20.5],
    [NaN, 12],
  ])
    assert.throws(() => readOriginal("A", uri, w, h), /未更改/);
});
test("enumerate affected inputs even when the reference field is empty", () => {
  const f = readOriginal("A", uri, 16, 16).file;
  assert.deepEqual(
    changesOnUse({ reference: f, codex: f, minimax: f }, "2,2,4,4", true),
    ["当前参考图", "锁定区域", "已选候选图", "本次报价与确认"],
  );
  assert.deepEqual(changesOnUse({ codex: f }, "", false), ["已选候选图"]);
  assert.deepEqual(changesOnUse({ minimax: undefined }, " ", false), []);
});
