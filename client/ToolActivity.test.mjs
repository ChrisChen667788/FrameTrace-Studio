import assert from "node:assert/strict";
import { test } from "node:test";
import {
  activityView,
  current,
  displayTarget,
  matchesActivity,
  readRecords,
  tagChoices,
  targetOptions,
} from "./ToolActivity.ts";

const scope = { pid: "A", v: 2, revision: "catalog" };
const key = "library/A/2/activity";
const filters = { activityKey: key, activity: "unused" };
const tools = [{ id: "x1" }, { id: "x2" }, { id: "x3" }];
const run = { mode: "file", runs: 2, files: 1, saved: "2026-12-12 01:02:03" };
const restricted = { ...run, mode: "restricted" };
function read(records, overrides = {}) {
  return readRecords(
    { ...scope, records, ...overrides },
    "A",
    2,
    "catalog",
    tools,
  );
}
const records = read({ x1: run, x2: restricted });
const ready = { key, load: 1, records };

test("unavailable activity never proves a tool is unused", () => {
  for (const view of [
    activityView(ready, key, 2, filters),
    activityView(ready, "library/B/2/activity", 1, filters),
    activityView(ready, "library/A/3/activity", 1, filters),
    activityView(undefined, key, 1, filters),
    activityView(ready, "", 1, filters),
    activityView({ key, load: 1, error: "读取失败" }, key, 1, filters),
  ]) {
    assert.equal(view.records, undefined);
    assert.equal(view.filter, "");
    assert.doesNotMatch(view.unavailable, /暂无/);
    assert.equal(matchesActivity(view.records, "x1", "unused"), false);
    assert.equal(matchesActivity(view.records, "x1", view.filter), true);
  }
});

test("same-revision retry restores filters only after success", () => {
  const next = "library/A/3/activity";
  const retry = activityView({ ...ready, load: 2 }, key, 2, filters);
  assert.equal(retry.filter, "unused");
  assert.equal(matchesActivity(retry.records, "x1", retry.filter), false);
  assert.equal(matchesActivity(retry.records, "x3", retry.filter), true);
  assert.equal(
    activityView({ ...ready, key: next }, next, 1, filters).filter,
    "",
  );
  assert.equal(matchesActivity(read({}), "x1", "unused"), true);
});

test("permission restrictions are separate from usage and redact details on refresh", () => {
  const subset = (f) =>
    tools
      .filter(({ id }) => matchesActivity(records, id, f))
      .map(({ id }) => id);
  assert.deepEqual(subset("used"), ["x1"]);
  assert.deepEqual(subset("unused"), ["x3"]);
  assert.deepEqual(subset("restricted"), ["x2"]);
  assert.deepEqual(subset("file"), ["x1"]);
  assert.deepEqual(records.x2, { mode: "restricted" });
  assert.match(current(records.x1), /2 次/);
  const revoked = read({ x1: restricted });
  assert.equal(current(revoked.x1), "上游许可受限");
  assert.equal(matchesActivity(revoked, "x1", "used"), false);
  assert.equal(current(restricted), "上游许可受限");
});

test("reject inconsistent or incomplete responses instead of synthesizing absence", () => {
  for (const wrong of [{ pid: "B" }, { v: 3 }, { revision: "old" }])
    assert.throws(() => read({}, wrong));
  for (const malformed of [
    null,
    undefined,
    [],
    { old: run },
    { x1: null },
    { x1: { mode: "file" } },
    { x1: { ...run, mode: "constructor" } },
    { x1: { ...run, files: -1 } },
    { x1: { ...run, runs: 0 } },
    { x1: { ...run, saved: "" } },
  ])
    assert.throws(() => read(malformed));
});

test("unlinked targets are filterable without conflating them with all versions", () => {
  const targets = ["10.11.0", "", "10.2.0", "  ", "10.11.0"];
  assert.deepEqual(targetOptions(targets), ["10.2.0", "10.11.0", "待关联"]);
  assert.deepEqual(targetOptions(["10.2.0"]), ["10.2.0"]);
  assert.deepEqual(targetOptions([]), []);
  const matches = (filter) =>
    targets.filter((value) => !filter || displayTarget(value) === filter);
  assert.deepEqual(matches("待关联"), ["", "  "]);
  assert.deepEqual(matches("10.11.0"), ["10.11.0", "10.11.0"]);
  assert.deepEqual(matches(""), targets);
});

test("disclosure exposes all distinct tags, with a stable six-tag preview", () => {
  const tags = Array.from({ length: 54 }, (_, i) => "工序" + (i + 1));
  const input = [...tags].reverse().concat(["", tags[1]]);
  assert.deepEqual(tagChoices(input, false), { visible: tags.slice(0, 6), extra: 48 });
  assert.deepEqual(tagChoices(input, true), { visible: tags, extra: 48 });
  assert.deepEqual(tagChoices(tags.slice(0, 6), false), { visible: tags.slice(0, 6), extra: 0 });
  assert.deepEqual(tagChoices([], true), { visible: [], extra: 0 });
});
