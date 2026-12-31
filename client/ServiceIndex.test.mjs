import assert from "node:assert/strict";
import { test } from "node:test";
import { filterServices, togglePair, deltaLabel } from "./ServiceIndex.ts";
const labels = { voice: "配音", motion: "局部动态" };
const rows = ["http", "job"].map((protocol, i) => ({
  id: "work" + i,
  label: "工作室",
  model: "Voice-A",
  version: "1.a",
  protocol,
  zone: i ? "lan" : "machine",
  source: "admin",
  steps: [i ? "motion" : "voice"],
  media: [i ? "video/mp4" : "audio/wav"],
}));
test("name collisions, NFKC search, stage, media and network boundary", () => {
  assert.deepEqual(filterServices(rows, labels, "工作室"), rows);
  assert.deepEqual(filterServices(rows, labels, "工作室 配音  ＨＴＴＰ wav"), [
    rows[0],
  ]);
  assert.deepEqual(
    filterServices(rows, labels, "管理员 MP4 1.A", "lan", "motion"),
    [rows[1]],
  );
  assert.deepEqual(filterServices(rows, labels, "", "lan", "voice"), []);
  assert.equal(
    filterServices([...rows, ...Array(500).fill(rows[1])], labels, "work1 job")
      .length,
    501,
  );
});
test("comparison uses identity, keeps selection order and never silently replaces a service", () => {
  const pair = togglePair(["work1"], "work0");
  assert.deepEqual(pair, ["work1", "work0"]);
  assert.deepEqual(togglePair(pair, "third"), pair);
  assert.deepEqual(togglePair(pair, "work1"), ["work0"]);
});
test("rollback to the initial catalogue is visible", () => {
  assert.equal(
    deltaLabel({ added: [], changed: [], removed: ["a"], restored_from: 0 }),
    "回到 R0 · 移除 1 项",
  );
});
