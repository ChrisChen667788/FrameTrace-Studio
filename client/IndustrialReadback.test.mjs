import { test } from "node:test";
import assert from "node:assert/strict";
import { nominal, offset, nominalOffsetsCsv } from "./IndustrialReadback.ts";

const hole = (feature, x, y) => ({
  feature,
  centre_mm: [x, y],
  diameter_mm: 11,
});
const a = hole("mount-1", 54, 0);
const b = hole("mount-3", 0, 54);
const c = hole("mount-5", -54, -1e-10);

test("datum reversal changes the sign of both offsets, never the distance", () => {
  assert.deepEqual(offset(a, b), {
    dx: -54,
    dy: 54,
    distance: Math.hypot(54, 54),
  });
  assert.deepEqual(offset(b, a), {
    dx: 54,
    dy: -54,
    distance: Math.hypot(54, 54),
  });
  assert.equal(nominal(offset(a, b).distance), "76.367532");
  assert.equal(nominal(offset(a, c).dy), "0");
  assert.equal(nominal(offset(a, c).distance), "108");
  assert.equal(nominal(offset(a, a).distance), "0");
  const small = hole("mount-2", 54.00000045, 0.00000045);
  assert.equal(nominal(offset(a, small).distance), "0.000001");
});

test("export preserves STEP provenance and order, excluding the datum and shell", () => {
  const holes = Object.freeze([
    hole("centre", 0, 0),
    a,
    b,
    c,
    hole("shell", 0, 0),
  ]);
  const rows = nominalOffsetsCsv("p1", 7, { ...a }, holes)
    .trim()
    .split("\r\n");
  assert.deepEqual(rows.slice(1), [
    "p1,7,STEP_nominal,mount-1,centre,-54,0,54",
    "p1,7,STEP_nominal,mount-1,mount-3,-54,54,76.367532",
    "p1,7,STEP_nominal,mount-1,mount-5,-108,0,108",
  ]);
  assert.equal(rows[0].split(",").length, 8);
});

test("malformed IDs cannot insert formulas, delimiters or rows into CSV", () => {
  const csv = nominalOffsetsCsv("=bad", 2, hole("@bad", 0, 0), [
    hole(",\n+bad", 1, 2),
  ]);
  assert.equal(
    csv.trim().split("\r\n")[1],
    "unknown,2,STEP_nominal,unknown,unknown,1,2,2.236068",
  );
});
