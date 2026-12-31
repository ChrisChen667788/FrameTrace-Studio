import { test } from "node:test";
import assert from "node:assert/strict";
import { durationMatches, mediaFrame, toFrame, visit } from "./PinTime.ts";
import * as review from "./PinTime.ts";
import { composing, editKey, factoryKeys } from "./EditKeys.ts";

test("24/1 playback of 24000/1001 markers respects both ends of a shot", () => {
  const shot = (frame) => toFrame(frame, 24000, 1001, 24, 72, 72);
  assert.equal(shot(71), undefined);
  assert.equal(shot(72), 0);
  assert.equal(shot(86), 14);
  assert.equal(shot(143), 71);
  assert.equal(shot(144), undefined);
  assert.equal(toFrame(215, 24000, 1001, 24, 216), 215);
  assert.equal(toFrame(216, 24000, 1001, 24, 216), undefined);
  assert.equal(toFrame(1000, 24000, 1001, 24, 2000), 1001);
  assert.equal(toFrame(24, Number.MAX_SAFE_INTEGER + 1, 1, 24, 216), undefined);
});

test("an ended player returns its last real frame, invalid times have no position", () => {
  assert.equal(mediaFrame(9, 24, 216), 215);
  assert.equal(mediaFrame(86.5 / 24, 24, 216), 86);
  for (const time of [-1, NaN, Infinity]) {
    assert.equal(mediaFrame(time, 24, 216), undefined);
    assert.equal(durationMatches(time, 24, 216), false);
  }
  assert(durationMatches(9.001, 24, 216));
  assert(!durationMatches(9 + 1 / 24, 24, 216));
  assert(!durationMatches(3, 24, 216));
});

test("navigation keeps frame and evidence together, caps history and leaves previous views untouched", () => {
  const point = (frame) => ({ frame, index: frame % 3 });
  const original = visit(undefined, point(0), point(1));
  let trail = original;
  for (let i = 1; i <= 24; i++) trail = visit(trail, point(i), point(i + 1));
  assert.equal(trail.back.length, 20);
  assert.deepEqual(trail.back[0], point(5));
  assert.deepEqual(trail.back.at(-1), point(24));
  assert.deepEqual(trail.last, point(25));
  assert.deepEqual(original, { last: point(1), back: [point(0)] });
});

test("AltGraph and unresolved key events never become mapped edit actions", () => {
  for (const e of [
    { key: "Unidentified" },
    { key: "s", getModifierState: (k) => k === "AltGraph" },
  ]) {
    assert(composing(e));
    assert.equal(editKey(e, factoryKeys), "");
  }
  assert.equal(
    editKey({ key: "S", getModifierState: () => false }, factoryKeys),
    "s",
  );
});

const rows = [
  {
    id: "A1",
    frame: 1,
    step: "S1",
    source: "说明书",
    description: "启动",
    session: "作业 33",
  },
  {
    id: "B1",
    frame: 11,
    step: "S2",
    source: "图纸Ａ",
    description: "高压区",
    session: "作业 33",
  },
  {
    id: "B2",
    frame: 11,
    step: "S2",
    source: "图纸Ａ",
    description: "低压区",
    session: "作业 33",
  },
  {
    id: "F11",
    frame: 112,
    step: "S3",
    source: "图纸Ｂ",
    description: "高压区",
    session: "作业 33",
  },
];

test("repeated seek to one marker never masks the actual return frame", () => {
  const start = { frame: 1, index: 0 },
    next = { frame: 11, index: 1 };
  const trail = visit(undefined, start, next);
  assert.deepEqual(visit(trail, next, next), trail);
  assert.deepEqual(visit(undefined, start, start).back, []);
});

test("filter stays in receipt coordinates, keeps same-frame notes distinct and combines sources", () => {
  const query = review.markerSearch(rows);
  assert.deepEqual(query(""), [0, 1, 2, 3]);
  assert.deepEqual(query("作业 ３３　图纸a s2"), [1, 2]);
  assert.deepEqual(query("高压区  图纸"), [1, 3]);
  assert.deepEqual(query("F1"), [0]);
  assert.deepEqual(query("Ｆ１１ 高压"), [1]);
  assert.deepEqual(query("F1-F11"), [0, 1, 2]);
  assert.deepEqual(query("F11-112"), [1, 2, 3]);
  assert.deepEqual(query("F112–F11"), []);
  assert.deepEqual(query("F9007199254740993"), []);
  assert.deepEqual(query("#f11"), [3]);
  assert.deepEqual(query(".*"), []);
});

test("large sets page by original marker index and navigate from keyboard focus", () => {
  const records = Array.from({ length: 20000 }, (_, i) => ({
    ...rows[i % 4],
    frame: i,
  }));
  const hits = review.markerSearch(records)("图纸a");
  assert.equal(hits.length, 10000);
  const page = review.markerPage(hits, hits[33]);
  assert.deepEqual(page.rows, hits.slice(32, 64));
  assert.equal(page.previous, hits[0]);
  assert.equal(page.next, hits[64]);
  const move = (key, i, mode = "arrow") =>
    review.moveMarker(hits, i, key, mode);
  assert.equal(move("ArrowRight", hits[31]), hits[32]);
  assert.equal(move("ArrowLeft", hits[0]), hits.at(-1));
  assert.equal(move("PageDown", hits[34]), hits[66]);
  assert.equal(move("PageUp", hits[1]), hits[0]);
  assert.equal(move("End", hits[4]), hits.at(-1));
  assert.equal(move("Home", hits.at(-1)), hits[0]);
  assert.equal(move("k", hits[31]), undefined);
  assert.equal(move("K", hits[31], "jk"), hits[32]);
  assert.equal(move("ArrowRight", 0), undefined);
  assert.equal(review.moveMarker([], 0, "End", "jk"), undefined);
});

test("back and forward preserve distinct evidence at the same frame and scrubbed position", () => {
  const start = { frame: 1, index: 0 },
    a = { frame: 11, index: 1 },
    b = { frame: 11, index: 2 };
  const trail = visit(visit(undefined, start, a), a, b);
  const back = review.travel(trail, b, "back");
  assert.deepEqual(back.last, a);
  assert.deepEqual(back.ahead, [b]);
  const twice = review.travel(back, a, "back");
  assert.deepEqual(twice.last, start);
  assert.equal(review.travel(twice, start, "back"), undefined);
  const scrubbed = { frame: 4, index: 0 };
  const forward = review.travel(twice, scrubbed, "ahead");
  assert.deepEqual(forward.last, a);
  assert.deepEqual(forward.back, [scrubbed]);
  assert.deepEqual(review.travel(forward, a, "ahead").last, b);
  assert.equal(review.travel(visit(back, a, start), start, "ahead"), undefined);
  assert.deepEqual(trail.back, [start, a]);
});

test("twenty source, same-frame and second-shot visits survive a full roundtrip", () => {
  const points = [
    { frame: 0, index: 0 },
    { frame: 0, index: 1 },
    { frame: 86, index: 2 },
  ];
  let trail;
  const sequence = Array.from({ length: 21 }, (_, i) => points[i % 3]);
  for (let i = 1; i < sequence.length; i++) {
    trail = visit(trail, sequence[i - 1], sequence[i]);
    trail = visit(trail, sequence[i], sequence[i]);
  }
  assert.equal(trail.back.length, 20);
  for (let i = 19; i >= 0; i--) {
    trail = review.travel(trail, trail.last, "back");
    assert.deepEqual(trail.last, sequence[i]);
  }
  assert.equal(trail.ahead.length, 20);
  for (let i = 1; i <= 20; i++) {
    trail = review.travel(trail, trail.last, "ahead");
    assert.deepEqual(trail.last, sequence[i]);
  }
  assert.equal(trail.ahead.length, 0);
  assert.equal(trail.back.length, 20);
});
