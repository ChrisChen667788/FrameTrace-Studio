import { test } from "node:test";
import assert from "node:assert/strict";
import { previewShots } from "./ShotEstimate.ts";

test("shot selections point to the original occurrence, including Unicode and CRLF", () => {
  const text = "\n  ## 🧭 进料！ 进料！\r\n  进料！  \u2028###\n读数？";
  const cuts = previewShots(text);
  assert.deepEqual(
    cuts.map((c) => [c.line, c.quote]),
    [
      [2, "🧭 进料！"],
      [2, "进料！"],
      [3, "进料！"],
      [5, "读数？"],
    ],
  );
  cuts.forEach(({ quote, start, end }, i) => {
    assert.equal(text.slice(start, end), quote);
    if (i) assert.ok(start >= cuts[i - 1].end);
  });
});

test("preview ignores trailing padding and fits the 70-codepoint boundary", () => {
  const a = "🧭".repeat(30) + "，";
  const b = "测".repeat(39);
  assert.equal(previewShots(a + b + "  ").length, 1);
  assert.deepEqual(
    previewShots(a + b + "！").map((c) => c.quote),
    [a, b + "！"],
  );
});

test("preview reveals the first excess shot and never auto-truncates a source", () => {
  const text = "有料。\n".repeat(5000);
  const cuts = previewShots(text);
  assert.equal(cuts.length, 25);
  assert.equal(cuts[24].line, 25);
  assert.equal(cuts[24].start, text.indexOf("有料。", 4 * 24));
});
