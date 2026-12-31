/** node --test tools/render_directed_workshop.test.mjs
 * Set LAB_PLAYWRIGHT and LAB_BROWSER to exercise a real offline H.264 export.
 */
import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import {
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
  symlinkSync,
  readdirSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const cli = fileURLToPath(
  new URL("./render_directed_workshop.mjs", import.meta.url),
);
const sample = () => ({
  schema: "frametrace.directed.v1",
  chapters: [
    {
      step: 511,
      title: "分时服务能力演练",
      category: "产能演示",
      unit: "件",
      layout: "columns",
      theme: "jade",
      beats: ["4 小时完成", "8 小时完成", "24 小时完成", "24 小时积压"].map(
        (label) => ({
          label,
          value: 0,
          display: "0 件",
          text: label + " 0 件。" + "连续文字".repeat(11),
        }),
      ),
    },
  ],
});
function dir(t) {
  const root = mkdtempSync(join(tmpdir(), "ft-direct-test-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  return root;
}
function run(root) {
  return spawnSync(process.execPath, [cli, "in.json", "film.mp4"], {
    cwd: root,
    encoding: "utf8",
    timeout: 150000,
  });
}
for (const [what, modify, reason] of [
  ["subtitle control", (c) => (c.beats[0].text = "第一行\n第二行"), /控制字符/],
  ["markup", (c) => (c.title = "<img src='file:///tmp'>"), /控制字符/],
  ["negative", (c) => (c.beats[0].value = -5), /指标/],
  ["no beats", (c) => (c.beats = []), /每章/],
  ["unknown animation", (c) => (c.theme = "evil"), /主题/],
]) {
  test("Reject " + what, (t) => {
    const root = dir(t),
      s = sample();
    modify(s.chapters[0]);
    writeFileSync(join(root, "in.json"), JSON.stringify(s));
    const r = run(root);
    assert.equal(r.status, 1);
    assert.match(r.stderr, reason);
    assert.deepEqual(readdirSync(root), ["in.json"]);
  });
}
for (const ext of ["mp4", "srt"]) {
  test("Do not overwrite " + ext, (t) => {
    const root = dir(t),
      file = join(root, "film." + ext);
    writeFileSync(join(root, "in.json"), JSON.stringify(sample()));
    writeFileSync(file, "original");
    const r = run(root);
    assert.equal(r.status, 1);
    assert.match(r.stderr, /已存在/);
    assert.equal(readFileSync(file, "utf8"), "original");
  });
}
test(
  "Do not follow input symlink",
  { skip: process.platform === "win32" },
  (t) => {
    const root = dir(t);
    writeFileSync(join(root, "f.json"), JSON.stringify(sample()));
    symlinkSync("f.json", join(root, "in.json"));
    const r = run(root);
    assert.equal(r.status, 1);
    assert.match(r.stderr, /ELOOP/);
  },
);
test(
  "Zero-valued chart, 480 frames, precise captions",
  { skip: !process.env.LAB_PLAYWRIGHT || !process.env.LAB_BROWSER },
  (t) => {
    const root = dir(t),
      s = sample();
    writeFileSync(join(root, "in.json"), JSON.stringify(s));
    const r = run(root);
    assert.equal(r.status, 0, r.stderr);
    const data = JSON.parse(r.stdout);
    assert.equal(data.total, 480);
    assert.equal(data.seconds, 20);
    const cues = readFileSync(join(root, "film.srt"), "utf8")
      .trim()
      .split("\n\n");
    assert.deepEqual(
      cues.map((c) => c.split("\n")[2]),
      s.chapters[0].beats.map((b) => b.text),
    );
    assert.equal(cues.at(-1).split("\n")[1], "00:00:15,000 --> 00:00:20,000");
  },
);
