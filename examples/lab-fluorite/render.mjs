/** Render the bundled teaching scenario, with generated captions and no audio.
 * The only document opened here is generated in a new private folder.
 */
import { spawn, execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync, readFileSync } from "node:fs";
import { join, dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { once } from "node:events";
import { createHash } from "node:crypto";
import assert from "node:assert/strict";

const here = dirname(fileURLToPath(import.meta.url));
const target = process.argv[2];
if (!target)
  throw Error("node examples/lab-fluorite/render.mjs <new-directory>");
const { chromium } = await import(
  process.env.LAB_PLAYWRIGHT
    ? pathToFileURL(resolve(process.env.LAB_PLAYWRIGHT)).href
    : "playwright"
);
const dest = resolve(target);
mkdirSync(dest, { mode: 0o700 });
const doc = join(dest, "lesson");
const python =
  process.env.LAB_PYTHON || resolve(here, "../../.venv/bin/python");
const env = {
  PATH: process.env.PATH,
  LANG: "en_US.UTF-8",
  HOME: dest,
  TMPDIR: dest,
  OPENBLAS_NUM_THREADS: "1",
  OMP_NUM_THREADS: "1",
};
execFileSync(python, ["-IB", join(here, "split.py"), doc], { env });
const film = join(dest, "fluorite.mp4");
const browser = await chromium.launch({
  headless: true,
  timeout: 90000,
  executablePath: process.env.LAB_BROWSER,
});
try {
  const page = await browser.newPage({
    viewport: { width: 1280, height: 720 },
    deviceScaleFactor: 1.5,
    serviceWorkers: "block",
  });
  const url = pathToFileURL(join(doc, "index.html")).href;
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.name));
  await page.route("**/*", (r) =>
    r.request().url() === url ? r.continue() : r.abort(),
  );
  await page.goto(url);
  await page.addStyleTag({
    content: "main{width:1280px;max-width:none}nav{display:none}",
  });
  await page.evaluate(async () => {
    await document.fonts.ready;
    resize();
  });
  assert.equal(await page.locator("section").count(), 4);
  assert.deepEqual(errors, []);
  const enc = spawn(
    "ffmpeg",
    [
      "-nostdin",
      "-v",
      "error",
      "-n",
      "-f",
      "image2pipe",
      "-framerate",
      "24",
      "-c:v",
      "png",
      "-i",
      "pipe:0",
      "-an",
      "-c:v",
      "libx264",
      "-threads",
      "2",
      "-pix_fmt",
      "yuv420p",
      "-preset",
      "fast",
      "-crf",
      "16",
      "-colorspace",
      "bt709",
      "-color_trc",
      "bt709",
      "-color_primaries",
      "bt709",
      "-vf",
      "scale=in_range=full:out_range=tv:out_color_matrix=bt709",
      "-movflags",
      "+faststart",
      film,
    ],
    { env, stdio: ["pipe", "ignore", "inherit"] },
  );
  const done = once(enc, "close").catch(() => [-1]);
  let broken = false;
  enc.stdin.on("error", () => {
    broken = true;
  });
  try {
    for (let i = 0; i < 576; i++) {
      await page.evaluate((t) => paint(t), i / 24);
      assert.deepEqual(errors, []);
      const frame = await page.screenshot({ timeout: 90000 });
      if (broken || !enc.stdin.writable) throw Error("编码器已退出");
      await new Promise((ok, fail) =>
        enc.stdin.write(frame, (e) => (e ? fail(e) : ok())),
      );
    }
    enc.stdin.end();
    assert.equal((await done)[0], 0);
  } finally {
    if (enc.exitCode === null && enc.signalCode === null) enc.kill();
    await done;
  }
} finally {
  await browser.close();
}
const { streams } = JSON.parse(
  execFileSync(
    "ffprobe",
    [
      "-v",
      "error",
      "-count_frames",
      "-show_entries",
      "stream=codec_name,width,height,r_frame_rate,duration,nb_read_frames",
      "-of",
      "json",
      film,
    ],
    { env },
  ),
);
assert.equal(streams.length, 1);
const s = streams[0];
assert.deepEqual(
  [
    s.codec_name,
    s.width,
    s.height,
    s.r_frame_rate,
    +s.duration,
    +s.nb_read_frames,
  ],
  ["h264", 1920, 1080, "24/1", 24, 576],
);
const sha = (name) =>
  createHash("sha256").update(readFileSync(name)).digest("hex");
writeFileSync(
  join(dest, "probe.json"),
  JSON.stringify(
    {
      stream: s,
      sha256: sha(film),
      sources: sha(join(doc, "sources.json")),
      sample_only: true,
      independent_acceptance: false,
    },
    null,
    2,
  ),
  { flag: "wx" },
);
console.log(film);
