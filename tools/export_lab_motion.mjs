/** Render local motion scenes and briefings. Read only task JSON, never external markup. */
import { spawn, execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { existsSync, mkdtempSync, linkSync, rmSync } from "node:fs";
import { dirname, resolve, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const [out, ...specs] = process.argv.slice(2);
if (
  !out?.endsWith(".mp4") ||
  !specs.length ||
  specs.length > 24 ||
  existsSync(out)
)
  throw Error(
    "使用新路径。node tools/export_lab_motion.mjs out.mp4 321 322=参数.json …（至多 24 段）",
  );
const root = dirname(dirname(fileURLToPath(import.meta.url)));
const input = specs.map((s) => {
  const m = /^(32[1-9]|330|47[1-9]|480|4[0-4]1|5[013]1)(?:=(.+))?$/.exec(s);
  if (!m)
    throw Error("请选择 321–330、471–480 或带图表的工坊讲解项，选填 =参数文件");
  return [Number(m[1]), m[2] ? resolve(m[2]) : null];
});
const bridge = String.raw`
from pathlib import Path
import json,sys
sys.path.insert(0,str(Path.cwd()))
from frametrace import production_plus,production_workshop
from frametrace.production_plus.flow import read_file
from frametrace.production_lab import core
for step,path in json.load(sys.stdin):
    api=production_workshop if step>=401 else production_plus
    t=api.feature(step)
    data=core.parse(read_file(Path(path),core.INPUT_LIMIT)) if path else t.example
    report,files=api.execute(t,data)
    if "brief.svg" in files:
        svg=files["brief.svg"]
        ms=core.parse(files["brief.json"])["ms"]
    else:
        [svg]=[v for k,v in files.items() if k.endswith(".svg")]
        ms=report["data"]["ms"]
    print(json.dumps([step,report["result_sha256"],ms,svg.decode()]))
`;
const scenes = execFileSync(
  process.env.LAB_PYTHON || join(root, ".venv/bin/python"),
  ["-IBc", bridge],
  {
    cwd: root,
    input: JSON.stringify(input),
    encoding: "utf8",
    maxBuffer: 32 * 1024 * 1024,
  },
)
  .trim()
  .split("\n")
  .map((s) => JSON.parse(s));
const { chromium } = await import(
  process.env.LAB_PLAYWRIGHT
    ? pathToFileURL(resolve(process.env.LAB_PLAYWRIGHT)).href
    : "playwright"
);
const fps = 24;
const browser = await chromium.launch({
  headless: true,
  args: ["--disable-gpu", "--disable-lcd-text"],
  executablePath: process.env.LAB_BROWSER || undefined,
});
let tmp, encoder;
try {
  const page = await browser.newPage({
    offline: true,
    viewport: { width: 1280, height: 720 },
  });
  tmp = mkdtempSync(join(dirname(resolve(out)), ".ft-motion-"));
  const target = join(tmp, "render.mp4");
  encoder = spawn(
    "ffmpeg",
    [
      "-v",
      "error",
      "-f",
      "image2pipe",
      "-framerate",
      String(fps),
      "-vcodec",
      "png",
      "-i",
      "pipe:0",
      "-an",
      "-c:v",
      "libx264",
      "-threads",
      "1",
      "-pix_fmt",
      "yuv420p",
      "-crf",
      "16",
      "-movflags",
      "+faststart",
      target,
    ],
    { stdio: ["pipe", "ignore", "inherit"] },
  );
  let fault;
  const exit = once(encoder, "close").then(
    ([code]) => code,
    (err) => {
      fault = err;
      return 1;
    },
  );
  encoder.stdin.on("error", (e) => {
    fault = e;
  });
  let total = 0;
  const clips = [];
  for (const [step, hash, ms, svg] of scenes) {
    await page.setContent(
      '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><body style="margin:0;overflow:hidden">' +
        svg +
        "</body>",
    );
    await page.evaluate(async (step) => {
      await document.fonts.ready;
      const root = document.querySelector("svg");
      root.pauseAnimations();
      // Resolve workshop timing against the actual frame clock. A compositor
      // can otherwise advance an SVG between seeking and taking a screenshot.
      window.ftTracks = [];
      if (step >= 401) {
        for (const a of root.querySelectorAll("animate")) {
          const name = a.getAttribute("attributeName");
          const values = a.hasAttribute("values")
            ? a.getAttribute("values").split(";").map(Number)
            : [Number(a.getAttribute("from")), Number(a.getAttribute("to"))];
          const keys = a.hasAttribute("keyTimes")
            ? a.getAttribute("keyTimes").split(";").map(Number)
            : values.map((_, i) => i / (values.length - 1));
          const fromMs = (s) => {
            if (!/^[0-9]+ms$/.test(s)) throw Error("动效时间必须使用毫秒");
            return parseInt(s, 10);
          };
          const duration = fromMs(a.getAttribute("dur"));
          const start = fromMs(a.getAttribute("begin") || "0ms");
          if (
            ![
              "width",
              "height",
              "x",
              "y",
              "cy",
              "opacity",
              "stroke-dashoffset",
            ].includes(name) ||
            (a.getAttribute("calcMode") || "linear") !== "linear" ||
            duration <= 0 ||
            values.length < 2 ||
            values.length !== keys.length ||
            keys[0] !== 0 ||
            keys.at(-1) !== 1 ||
            !values.every(Number.isFinite) ||
            !keys.every((k, j) => Number.isFinite(k) && (!j || keys[j - 1] < k))
          )
            throw Error("不支持的动效轨道");
          window.ftTracks.push({
            node: a.parentElement,
            name,
            start,
            duration,
            values,
            keys,
          });
          a.remove();
        }
        for (const a of root.querySelectorAll(
          'animateTransform[type="rotate"]',
        )) {
          const coords = ["from", "to"].flatMap((k) =>
            a.getAttribute(k).trim().split(/\s+/).map(Number),
          );
          if (
            coords.length !== 6 ||
            !coords.every(Number.isFinite) ||
            coords[1] !== coords[4] ||
            coords[2] !== coords[5]
          )
            throw Error("旋转中心不一致");
          a.parentElement.setAttribute("data-ft-spin", coords.join(" "));
          a.remove();
        }
      }
    }, step);
    const frames = Math.max(2, Math.round((ms * fps) / 1000));
    const start = total;
    const source = createHash("sha256");
    for (let i = 0; i < frames; i++) {
      await page.evaluate(
        ([t, progress]) => {
          const root = document.querySelector("svg");
          if (!window.ftTracks.length) root.setCurrentTime(t);
          for (const track of window.ftTracks) {
            const { node, name, start, duration, values, keys } = track;
            const fraction = Math.min(
              1,
              Math.max(0, (t * 1000 - start) / duration),
            );
            const right = keys.findIndex((key, j) => j > 0 && key >= fraction);
            const mix =
              (fraction - keys[right - 1]) / (keys[right] - keys[right - 1]);
            node.setAttribute(
              name,
              String(values[right - 1] * (1 - mix) + values[right] * mix),
            );
          }
          for (const g of root.querySelectorAll("[data-ft-spin]")) {
            const [from, x, y, to] = g
              .getAttribute("data-ft-spin")
              .split(" ")
              .map(Number);
            g.setAttribute(
              "transform",
              "rotate(" + [from + (to - from) * progress, x, y].join(" ") + ")",
            );
          }
          root.getBBox();
        },
        [(ms * i) / (frames - 1) / 1000, i / (frames - 1)],
      );
      const image = await page.screenshot({ type: "png", animations: "allow" });
      source.update(image);
      if (fault || encoder.stdin.destroyed)
        throw fault || Error("编码进程中断");
      await new Promise((ok, fail) =>
        encoder.stdin.write(image, (e) => (e ? fail(e) : ok())),
      );
      total++;
    }
    clips.push({
      step,
      hash,
      frames,
      start,
      pngStreamSha256: source.digest("hex"),
    });
  }
  encoder.stdin.end();
  if ((await exit) || fault) throw fault || Error("FFmpeg 未生成有效视频");
  const probe = JSON.parse(
    execFileSync(
      "ffprobe",
      [
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,nb_frames",
        "-of",
        "json",
        target,
      ],
      { encoding: "utf8" },
    ),
  ).streams[0];
  if (
    Number(probe.nb_frames) !== total ||
    probe.width !== 1280 ||
    probe.height !== 720
  )
    throw Error("输出帧数或尺寸不符");
  linkSync(target, resolve(out));
  console.log(
    JSON.stringify({ clips, fps, total, seconds: total / fps }, null, 2),
  );
} finally {
  if (encoder?.exitCode === null) encoder.kill();
  if (tmp) rmSync(tmp, { recursive: true, force: true });
  await browser.close();
}
