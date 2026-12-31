import { test } from "node:test";
import assert from "node:assert/strict";
import { estimateShots } from "./ShotEstimate.ts";
import { catalogueSearch, rankedMatches } from "./ToolSearch.ts";

test("indexed searches preserve Unicode ranking and recheck visible items on each query", () => {
  const items = [
    ["v01", "锌矿", 1],
    ["v03", "锌矿", 1],
    ["v02", "配图", null],
    ["x012", "图", 1],
  ];
  let reads = 0;
  const search = catalogueSearch(items, (row) => {
    reads++;
    return row;
  });
  for (const q of ["", "Ｖ０１", "锌矿 1", "图", "配图", "x 1", "no match"]) {
    for (const visible of [items, items.slice(1), [items[2], items[0]], []])
      assert.deepEqual(
        search(visible, q),
        rankedMatches(visible, q, (row) => row),
      );
  }
  assert.deepEqual(search([["v01", "新目录"]], ""), []);
  assert.equal(reads, items.length);
});

test("shot count follows the extractor's punctuation and headings", () => {
  assert.equal(estimateShots("###   \n\t\r\n##"), 0);
  assert.equal(estimateShots(" # 工序 A。后一镜！\r\n## 测点？\n Next!"), 4);
  assert.equal(estimateShots("🧪".repeat(70)), 1);
  assert.equal(estimateShots("🧪".repeat(71)), 2);
  assert.equal(estimateShots("砂".repeat(29) + "，" + "矿".repeat(109)), 2);
  assert.equal(estimateShots("砂".repeat(30) + "，" + "矿".repeat(108)), 3);
  assert.equal(estimateShots("一。".repeat(24)), 24);
  assert.equal(estimateShots("一。".repeat(24000)), 25);
});
test("exact and full-width tool codes beat partial matches, leaving source order intact", () => {
  const tools = [
    ["C-011", "读数"],
    ["C-01", "回读"],
    ["C-012", "回读 2"],
  ];
  assert.deepEqual(
    rankedMatches(tools, "Ｃ-０１", (x) => x),
    [tools[1], tools[0], tools[2]],
  );
  assert.deepEqual(
    rankedMatches(tools, " 回读  012 ", (x) => x),
    [tools[2]],
  );
  assert.deepEqual(
    rankedMatches(tools, "011读数", (x) => x),
    [],
  );
  assert.equal(tools[0][0], "C-011");
});
