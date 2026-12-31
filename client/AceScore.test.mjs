import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";
import {
  attachDialogue,
  authorize,
  bound,
  isTrack,
  isLocalACE,
  receiptLabel,
  scoreAccess,
  scoreWorksheets,
  dialogueIssue,
  readInput,
} from "./AceScore.ts";

const input = {
  spec: { seconds: 30 },
  dialogue: { sha256: "a".repeat(64), ranges: [[0, 24]] },
  music: null,
  required: true,
};
const track = {
  sha256: "b".repeat(64),
  seconds: 30,
  bpm: 96,
  seed: 0,
  lufs: -22.8,
  dbtp: -3.4,
};
test("score revision edits do not overwrite an incomplete or malformed draft", () => {
  assert.deepEqual(readInput(JSON.stringify(input)), input);
  for (const value of [
    "",
    "[]",
    "{",
    "null",
    JSON.stringify({ ...input, music: [] }),
    JSON.stringify({ ...input, dialogue: null }),
    JSON.stringify({ ...input, spec: { seconds: "30" } }),
  ])
    assert.equal(readInput(value), undefined);
});
test("accept only finite measurements and bounded local score identifiers", () => {
  assert.ok(isTrack(track));
  for (const override of [
    { sha256: "../track" },
    { sha256: "b".repeat(65) },
    { seconds: 9 },
    { seconds: 181 },
    { bpm: 39 },
    { bpm: 201 },
    { seed: -1 },
    { seed: 1.5 },
    { seed: 2 ** 31 },
    { lufs: -Infinity },
    { dbtp: NaN },
  ])
    assert.equal(isTrack({ ...track, ...override }), false);
});
test("binding needs explicit film and music rights, equal duration and valid amounts", () => {
  for (const args of [
    [track, "Studio", false, 12],
    [track, "", true, 12],
    [track, "../x", true, 12],
    [track, "x", true, 49],
    [track, "x", true, 0.5],
    [{ ...track, seconds: 29 }, "x", true, 0],
  ]) {
    assert.equal(authorize(input, ...args), undefined);
  }
  const args = [track, "工作室-A", true, 12];
  const d = authorize(input, ...args);
  assert.deepEqual(d.music, {
    sha256: track.sha256,
    bpm: 96,
    origin: "local",
    offset_frame: 0,
    duck_db: 12,
    grant: {
      holder: "工作室-A",
      sha256: track.sha256,
      film: true,
      track: true,
      stems: false,
    },
  });
  assert.equal(d.required, true);
  assert.equal(input.music, null);
  assert.equal(d.dialogue, input.dialogue);
  assert.ok(bound(d, ...args));
  for (const override of [
    { film: false },
    { track: false },
    { holder: "changed" },
    { sha256: input.dialogue.sha256 },
  ]) {
    const changed = structuredClone(d);
    Object.assign(changed.music.grant, override);
    assert.equal(bound(changed, ...args), false);
  }
  assert.equal(bound(d, track, args[1], true, 10), false);
  assert.equal(bound(d, track, args[1], false, 12), false);
});
function wav(rate = 8000, seconds = 30, channels = 1) {
  const bytes = rate * seconds * 2 * channels,
    buf = Buffer.alloc(44 + bytes);
  buf.write("RIFF");
  buf.writeUInt32LE(bytes + 36, 4);
  buf.write("WAVEfmt ", 8);
  buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(channels, 22);
  buf.writeUInt32LE(rate, 24);
  buf.writeUInt32LE(rate * channels * 2, 28);
  buf.writeUInt16LE(channels * 2, 32);
  buf.writeUInt16LE(16, 34);
  buf.write("data", 36);
  buf.writeUInt32LE(bytes, 40);
  return buf;
}
test("WAV import binds full content hash and preserves the original cue intervals", async () => {
  const raw = wav(48000);
  const result = await attachDialogue(input, new File([raw], "sample.wav"));
  assert.equal(
    result.dialogue.sha256,
    createHash("sha256").update(raw).digest("hex"),
  );
  assert.equal(result.dialogue.wav, raw.toString("base64"));
  assert.deepEqual(result.dialogue.ranges, input.dialogue.ranges);
  assert.equal(input.dialogue.wav, undefined);
});
test("reject invalid WAV headers, short files, wrong rates, channels and lengths", async () => {
  for (const raw of [
    Buffer.alloc(64),
    wav().subarray(0, -1),
    wav(7999),
    wav(48001),
    wav(8000, 30, 2),
    wav(8000, 29),
  ]) {
    await assert.rejects(attachDialogue(input, new File([raw], "sample.wav")));
  }
  await assert.rejects(attachDialogue(input, { size: 18_000_001 }), /18 MB/);
});
test("score edits refuse duplicate keys and lossy IDs, preserving manual beat alignment on the same source", () => {
  for (const edit of ['"music":{}', '"subject":9007199254740993']) {
    assert.equal(
      readInput("{" + edit + "," + JSON.stringify(input).slice(1)),
      undefined,
    );
  }
  const d = authorize(input, track, "A", true, 12);
  d.music.offset_frame = 18;
  assert.equal(authorize(d, track, "A", true, 8).music.offset_frame, 18);
  assert.equal(
    authorize(d, { ...track, sha256: "0".repeat(64) }, "A", true, 8).music
      .offset_frame,
    0,
  );
});
test("legacy aliases and admin connections cannot display the built-in ACE prompt", () => {
  const entry = {
    id: "ace-music-v1-flash-bf16",
    protocol: "binary",
    source: "builtin",
  };
  assert.ok(isLocalACE(entry));
  for (const changed of [
    { source: "admin" },
    { protocol: "http" },
    { source: undefined },
    { id: "other" },
  ])
    assert.equal(isLocalACE({ ...entry, ...changed }), false);
});
test("missing model volume only prevents generation, while disabled or locked forbids both", () => {
  const ready = { selected: true, ready: true };
  assert.deepEqual(scoreAccess(ready, false), {
    existing: true,
    generate: true,
  });
  assert.deepEqual(scoreAccess({ ...ready, ready: false }, false), {
    existing: true,
    generate: false,
  });
  for (const access of [
    scoreAccess(ready, true),
    scoreAccess({ ...ready, selected: false }, false),
    scoreAccess(undefined, false),
  ])
    assert.deepEqual(access, { existing: false, generate: false });
  assert.equal(receiptLabel({ ...track, reused: true }), "复用已有");
  assert.equal(receiptLabel({ ...track, reused: false }), "新生成");
  assert.notEqual(receiptLabel(track), "新生成");
});
test("accept the complete 180 second 48 kHz mono dialogue, including the last PCM byte", async () => {
  const raw = wav(48000, 180);
  raw[raw.length - 1] = 7;
  const data = await attachDialogue(
    { ...input, spec: { seconds: 180 } },
    new File([raw], "full.wav"),
  );
  assert.equal(
    data.dialogue.sha256,
    createHash("sha256").update(raw).digest("hex"),
  );
  assert.equal(Buffer.from(data.dialogue.wav, "base64").compare(raw), 0);
  assert.ok(isTrack({ ...track, seconds: 180 }));
  assert.equal(isTrack({ ...track, seconds: 181 }), false);
});
test("24 fps dialogue errors identify the actual frame; adjacent intervals are valid", () => {
  const issue = (ranges, seconds = 10) =>
    dialogueIssue({ spec: { seconds }, dialogue: { ranges } });
  assert.equal(
    issue([
      [0, 120],
      [120, 240],
    ]),
    "",
  );
  assert.equal(issue([[0, 4320]], 180), "");
  assert.match(
    issue([
      [48, 212],
      [250, 350],
    ]),
    /第 2 段.*250.*350.*越界.*240/,
  );
  assert.match(
    issue([
      [0, 122],
      [121, 240],
    ]),
    /121.*122.*重叠/,
  );
  assert.match(issue([[8, 8]]), /终点帧/);
  assert.match(issue([[0, 0.4]]), /整数/);
  assert.match(issue([null]), /整数/);
  assert.match(issue([[0, 4321]], 180), /4321.*4320/);
  assert.match(issue(Array(501).fill([0, 1])), /500/);
});
const preview = {
  schema: "frametrace.score.preview/1",
  model: "ace-music-v1-flash-bf16",
  independent_acceptance: false,
  seconds: 30,
  request_id: "1".repeat(64),
  music_sha256: track.sha256,
  dialogue_sha256: input.dialogue.sha256,
  music_pcm_sha256: "c".repeat(64),
  mix_sha256: "d".repeat(64),
  mix_pcm_sha256: "e".repeat(64),
  plan_sha256: "f".repeat(64),
  weight_revision: "test-only",
};
test("89 and 97 bind the preview without inventing permits or a final-master digest", () => {
  const sheets = scoreWorksheets(
    JSON.stringify(preview),
    preview.mix_pcm_sha256,
  );
  assert.deepEqual(sheets[89].score_receipt, preview);
  assert.deepEqual(sheets[97], {
    score_rights: sheets[89],
    mix_pcm_sha256: "",
  });
  for (const [n, id, kind, sha256] of [
    [0, "M", "music", track.sha256],
    [1, "V", "voice", input.dialogue.sha256],
  ]) {
    assert.deepEqual(sheets[89].permits[n], {
      id,
      kind,
      sha256,
      regions: ["待核"],
      revoked: true,
      export: false,
      track: false,
      from: "",
      days: 0,
    });
    assert.deepEqual(sheets[89].assets[n], {
      id: kind,
      kind,
      license: id,
      region: "待核",
      queue: "",
      review: "",
      export: "",
      outputs: ["mix"],
    });
  }
});
test("unverified, malformed, signed or stale mix cannot seed rights worksheets", () => {
  for (const s of [
    "{",
    "null",
    ...[
      { mix_pcm_sha256: preview.music_sha256 },
      { independent_acceptance: true },
      { model: "other" },
      { music_sha256: undefined },
      { schema: "wrong" },
    ].map((diff) => JSON.stringify({ ...preview, ...diff })),
  ])
    assert.equal(scoreWorksheets(s, preview.mix_pcm_sha256), undefined);
});
