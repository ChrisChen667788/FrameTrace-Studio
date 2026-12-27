import { test } from "node:test";
import assert from "node:assert/strict";
import { estimateShots } from "./ShotEstimate.ts";
import { rankedMatches } from "./ToolSearch.ts";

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
