import { test } from "node:test";
import assert from "node:assert/strict";
import {
  allowedWindow,
  holdKey,
  interrupt,
  loudFrames,
  maskClip,
} from "./CaptureGuard.ts";
test("T177 only dedicated hold keys", () => {
  assert.ok(holdKey(" ") && holdKey("Enter"));
  assert.ok(!holdKey("Process") && !holdKey("Escape"));
});
test("T178 sustained energy after startup and explicit interruption", () => {
  let count = 0;
  for (const [ms, amp, want] of [
    [250, 0.6, 0],
    [265, 0.3, 1],
    [280, 0.01, 0],
    [295, 0.12, 1],
    [310, 0.13, 2],
    [325, 0.2, 3],
  ]) {
    count = loudFrames(count, new Float32Array(1024).fill(amp), ms);
    assert.equal(count, want);
  }
  for (const text of ["停下", "别说了", "暂停一下", "please Stop."])
    assert.ok(interrupt(text));
  assert.ok(!interrupt("nonstop"));
});
test("T181 check again after revocation, muting or surface switch, fail closed on invalid crop", () => {
  let surface = "window";
  const track = {
    readyState: "live",
    muted: false,
    getSettings: () => ({ displaySurface: surface }),
  };
  const stream = { getTracks: () => [track], getVideoTracks: () => [track] };
  assert.equal(allowedWindow(stream), true);
  for (const s of ["monitor", "browser", undefined]) {
    surface = s;
    assert.ok(!allowedWindow(stream));
  }
  surface = "window";
  track.muted = true;
  assert.ok(!allowedWindow(stream));
  track.muted = false;
  assert.ok(!allowedWindow({ ...stream, getTracks: () => [track, {}] }));
  track.readyState = "ended";
  assert.ok(!allowedWindow(stream));
  assert.equal(maskClip(10, 15), "inset(10% 0 15% 0)");
  assert.equal(maskClip(1, 100), "inset(100%)");
});
