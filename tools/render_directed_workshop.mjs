/** Offline H.264 and SRT export from reviewed workshop directions. */
import { execFileSync, spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import {
  closeSync,
  constants,
  fstatSync,
  linkSync,
  lstatSync,
  mkdtempSync,
  openSync,
  readFileSync,
  rmSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const fps = 24,
  beatFrames = fps * 5;
function check(ok, msg) {
  if (!ok) throw new Error(msg);
}
function plain(s, n) {
  check(
    typeof s === "string" &&
      s.trim() &&
      Array.from(s).length <= n &&
      !/[\p{Cc}\p{Cs}<>\u2028\u2029\u202A-\u202E\u2066-\u2069]/u.test(s),
    "字段为空、过长或含有控制字符及标记",
  );
  return s;
}
function load(file) {
  const fd = openSync(
    file,
    constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK,
  );
  let bytes;
  try {
    const stat = fstatSync(fd);
    check(stat.isFile() && stat.size <= 262144, "仅接受 256 KiB 内本地文件");
    bytes = readFileSync(fd);
  } finally {
    closeSync(fd);
  }
  const spec = JSON.parse(
    new TextDecoder("utf-8", { fatal: true }).decode(bytes),
  );
  check(
    spec?.schema === "frametrace.directed.v1" &&
      Array.isArray(spec.chapters) &&
      spec.chapters.length >= 1 &&
      spec.chapters.length <= 16,
    "需要 1 至 16 章已核对的导演脚本",
  );
  const chapters = spec.chapters.map(
    ({ step, title, category, unit, theme, layout, beats }) => {
      check(
        [401, 411, 421, 431, 441, 501, 511, 531].includes(step) &&
          ["cyan", "amber", "jade"].includes(theme) &&
          ["bars", "columns"].includes(layout),
        "工坊、主题或图表不匹配",
      );
      check(
        Array.isArray(beats) && beats.length >= 2 && beats.length <= 4,
        "每章需要 2 至 4 条",
      );
      return {
        step,
        title: plain(title, 34),
        category: plain(category, 24),
        unit: plain(unit, 12),
        theme,
        layout,
        beats: beats.map(({ label, value, display, text }) => {
          check(
            typeof value === "number" &&
              Number.isFinite(value) &&
              value >= 0 &&
              value <= 1e18,
            "无效指标",
          );
          return {
            label: plain(label, 20),
            value,
            display: plain(display, 38),
            text: plain(text, 64),
          };
        }),
      };
    },
  );
  return {
    chapters,
    inputSha256: createHash("sha256").update(bytes).digest("hex"),
  };
}

// Only native Canvas text and paths. No data-driven HTML, styles or file references.
function setup({ chapters, beatFrames, fps }) {
  const canvas = document.createElement("canvas");
  canvas.width = 1280;
  canvas.height = 720;
  const ctx = canvas.getContext("2d", { alpha: false });
  const { sin, cos, PI } = Math,
    tau = PI * 2;
  const font = '"PingFang SC","Noto Sans CJK SC","Microsoft YaHei",sans-serif';
  const mono = "Menlo,Consolas,monospace";
  const themes = {
    cyan: ["#58dfff", "#267dff"],
    amber: ["#ffd18a", "#ed7536"],
    jade: ["#63efcc", "#149f9f"],
  };
  const clamp = (x) => Math.min(1, Math.max(0, x));
  const ease = (x) => 1 - (1 - clamp(x)) ** 4;
  const two = (x) => String(x).padStart(2, "0");
  const total = chapters.reduce((n, c) => n + c.beats.length, 0);
  const white = "#f3f7fd",
    mute = "#a2b8c9";
  function rect(x, y, w, h, color, r = 0) {
    if (w <= 0 || h <= 0) return;
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, r);
    ctx.fill();
  }
  function stroke(c, w) {
    ctx.strokeStyle = c;
    ctx.lineWidth = w;
    ctx.stroke();
  }
  function path(points, color, w = 1, fill = null) {
    ctx.beginPath();
    for (const p of points) ctx.lineTo(...p);
    if (fill) {
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();
    }
    if (color) stroke(color, w);
  }
  function ring(
    x,
    y,
    r,
    color,
    w = 1,
    h = r,
    start = 0,
    end = tau,
    fill = null,
  ) {
    ctx.beginPath();
    ctx.ellipse(x, y, r, h, 0, start, end);
    if (fill) {
      ctx.fillStyle = fill;
      ctx.fill();
    }
    if (color) stroke(color, w);
  }
  function type(
    s,
    x,
    y,
    size,
    color = white,
    weight = 500,
    align = "left",
    max = 1200,
    face = font,
  ) {
    ctx.font = weight + " " + size + "px " + face;
    ctx.textAlign = align;
    ctx.fillStyle = color;
    ctx.fillText(s, x, y, max);
  }
  function grad(x, y, dx, dy, a, b) {
    const g = ctx.createLinearGradient(x, y, x + dx, y + dy);
    g.addColorStop(0, a);
    g.addColorStop(1, b);
    return g;
  }
  function instrument(step, t, accent, deep, factor) {
    ctx.save();
    ctx.translate(254, 351);
    ctx.scale(factor, factor);
    const wire = accent + "88",
      faint = accent + "35";
    const metal = grad(-96, 0, 192, 0, "#0a2536", "#071a2e");
    metal.addColorStop(0.36, deep + "98");
    metal.addColorStop(0.77, "#10263b");
    const plate = (y, r, h, d) => {
      rect(-r, y, 2 * r, d, metal);
      ring(0, y + d, r, wire, 1.2, h, 0, PI, metal);
      for (let s of [-1, 1])
        path(
          [
            [s * r, y],
            [s * r, y + d],
          ],
          wire,
        );
      ring(0, y, r, accent, 1.5, h, 0, tau, "#0a1f33");
    };
    const p = (a, r) => [r * cos(a), r * sin(a)];
    for (let i = 0; i < 96; i++)
      path(
        [p((i * tau) / 96, i % 8 === 0 ? 139 : 145), p((i * tau) / 96, 149)],
        i % 8 ? faint : wire,
        1.35,
      );
    ring(0, 0, 155, faint);
    ring(0, 0, 155, accent, 2, 155, t * 0.33, t * 0.33 + 0.48);
    ring(0, 0, 155, wire, 2, 155, t * 0.33 + PI, t * 0.33 + PI + 0.48);
    switch (step) {
      case 401:
      case 411: {
        plate(50, 111, 40, 17);
        for (let i = 0; i < 6; i++) {
          const a = (tau * i) / 6 + t * 0.23;
          ring(
            cos(a) * 86,
            50 + sin(a) * 31,
            9,
            wire,
            1.3,
            3.7,
            0,
            tau,
            "#03101b",
          );
        }
        plate(-70, 55, 20, 120);
        ring(0, -70, 43, wire, 1, 15, 0, tau, "#020e1d");
        for (let j = 1; j < 7; j++)
          path(
            [
              [-55 * cos((PI * j) / 7), -70 + 20 * sin((PI * j) / 7)],
              [-55 * cos((PI * j) / 7), 50 + 20 * sin((PI * j) / 7)],
            ],
            faint,
          );
        break;
      }
      case 421: {
        ring(0, 73, 88, wire, 1, 29, 0, tau, "#0a263d");
        for (const s of [-1, 1])
          path(
            [
              [s * 88, -73],
              [s * 88, 73],
            ],
            accent,
            1.5,
          );
        ring(0, -73, 88, wire, 1.4, 29);
        const y = -2 + 6 * sin(t * 2.1);
        rect(-87, y, 174, 75 - y, grad(0, y, 0, 92, deep + "ac", deep + "20"));
        ring(0, y, 87, accent, 1.5, 29, 0, tau, accent + "31");
        for (let j = 0; j < 14; j++) {
          const a = (j * 0.37 + t * 0.23) % 1;
          ring(69 * sin(32 * j + t * 0.52), 83 - 55 * a, 1.3 + (j % 3), wire);
        }
        for (let j = 0; j < 7; j++)
          rect(88, -60 + j * 20, j % 3 ? 8 : 16, 1.4, wire);
        break;
      }
      case 431:
      case 441: {
        ring(0, 0, 109, wire, 2);
        ring(0, 0, 97, faint);
        for (let i = 0; i < 16; i++) {
          const a = (tau * i) / 16 + t * 0.56;
          path(
            [p(a, 26), p(a + 0.19, 93), p(a + 0.41, 98), p(a + 0.22, 26)],
            wire,
            1,
            grad(...p(a, 26), ...p(a, 72), deep + "26", accent + "86"),
          );
        }
        ring(0, 0, 21, accent, 2);
        ring(0, 0, 12, wire, 1);
        break;
      }
      case 511: {
        for (let i = -1; i <= 1; i++) {
          const y = i * 49;
          path(
            [
              [-101, y],
              [103, y],
            ],
            wire,
          );
          path(
            [
              [96, y - 6],
              [103, y],
              [96, y + 6],
            ],
            accent,
            1.7,
          );
          for (let k = 0; k < 4; k++) {
            const u = (t * (i + 5) * 0.04 + k * 0.25 + 1 + i * 0.084) % 1;
            ctx.save();
            ctx.globalAlpha = clamp(Math.min(u, 1 - u) * 8);
            rect(
              -110 + u * 186,
              y - 12,
              32,
              24,
              grad(-110 + u * 186, y, 32, 0, deep, accent),
              5,
            );
            ctx.restore();
          }
        }
        break;
      }
      default: {
        for (let j = 1; j >= -1; j--) {
          const y = j * (46 + 5 * sin(t * 1.7));
          path(
            [
              [-95, y],
              [0, y + 44],
              [95, y],
              [95, y + 12],
              [0, y + 56],
              [-95, y + 12],
            ],
            wire,
            1.5,
            metal,
          );
          path(
            [
              [-95, y],
              [0, y + 44],
              [95, y],
              [0, y - 44],
            ],
            accent,
            1.35,
            "#0f3247",
          );
          for (let i = 0; i < 3; i++)
            path(
              [
                [-50 + i * 16, y - 2 - i * 7],
                [-8 + i * 16, y + 17 - i * 7],
              ],
              wire,
              2,
            );
        }
      }
    }
    ctx.restore();
  }

  function caption(line) {
    ctx.font = "500 28px " + font;
    if (ctx.measureText(line).width <= 1150) {
      type(line, 640, 641, 28, white, 500, "center", 1150);
      return;
    }
    const s = Array.from(line);
    let score = Infinity,
      split = Math.floor(s.length / 2);
    for (let i = 1; i < s.length; i++) {
      const l = s.slice(0, i).join(""),
        r = s.slice(i).join("");
      const width = ctx.measureText(l).width;
      const other = ctx.measureText(r).width;
      const badBreak =
        /^[，、。！？；）％]/.test(r) ||
        (/[0-9a-zA-Z]/.test(l.at(-1)) && /^[0-9a-zA-Z]/.test(r));
      const gap =
        Math.abs(width - other) +
        (badBreak ? 500 : 0) +
        (/[，。； ]$/.test(l) ? 0 : 300);
      if (Math.max(width, other) < 1150 && gap < score) {
        score = gap;
        split = i;
      }
    }
    type(s.slice(0, split).join(""), 640, 620, 27, white, 500, "center", 1150);
    type(s.slice(split).join(""), 640, 659, 27, white, 500, "center", 1150);
  }
  window.render = ([chapter, i, offset]) => {
    const c = chapters[chapter],
      t = i / fps;
    const active = Math.floor(i / beatFrames),
      beats = c.beats;
    const [accent, deep] = themes[c.theme];
    const max = Math.max(...beats.map((b) => b.value)) || 1;
    const wash = ctx.createRadialGradient(254, 341, 12, 254, 341, 581);
    wash.addColorStop(0, deep + "42");
    wash.addColorStop(1, deep + "00");
    rect(0, 0, 1280, 720, "#07111e");
    rect(0, 0, 1280, 720, wash);
    ctx.save();
    ctx.beginPath();
    ctx.rect(28, 165, 436, 394);
    ctx.clip();
    for (let x = 38; x <= 452; x += 36) rect(x, 165, 1, 394, "#a9d7ff0c");
    for (let y = 171; y < 558; y += 36) rect(28, y, 436, 1, "#a9d7ff0c");
    ctx.restore();
    for (let x of [56, 450])
      for (let y of [175, 540]) {
        rect(x - 5, y, 11, 1, accent + "85");
        rect(x, y - 5, 1, 11, accent + "85");
      }
    rect(55, 38, 6, 19, accent, 1);
    type("镜证", 76, 56, 22, white, 600);
    type("FRAMETRACE", 137, 55, 17, accent, 600, "left", 145, mono);
    type("/", 275, 56, 19, mute, 400);
    type(c.category, 304, 56, 20, mute, 500, "left", 690);
    type(
      two(chapter + 1) + "  /  " + two(chapters.length),
      1224,
      56,
      18,
      mute,
      500,
      "right",
      210,
      mono,
    );
    type(
      c.title,
      54,
      128 + 10 * (1 - ease(t * 2)),
      44,
      white,
      600,
      "left",
      908,
    );
    type("单位    " + c.unit, 1224, 125, 21, mute, 500, "right", 215);
    rect(56, 151, 1168, 1, "#415262");
    instrument(c.step, t, accent, deep, 0.92 + 0.08 * ease(t * 1.5));
    type("原理示意    /    " + c.step, 254, 549, 16, mute, 500, "center", 315);
    const x = 510,
      end = 1224,
      n = beats.length;
    const colors = grad(x, 0, end - x, 0, deep, accent);
    const isBar = c.layout === "bars";
    if (!isBar) {
      ctx.save();
      for (let k = 0; k <= 4; k++) {
        ctx.setLineDash(k ? [4, 6] : []);
        path(
          [
            [x, 496 - k * 66],
            [end, 496 - k * 66],
          ],
          k ? "#294053" : "#566678",
        );
      }
      ctx.restore();
    }
    for (let j = 0; j < n; j++) {
      const b = beats[j],
        focused = j === active;
      const ratio = (b.value / max) * ease((t - 0.075 * j) / 1.05);
      const label = focused ? white : mute;
      if (isBar) {
        const pitch = Math.min(142, 360 / n),
          y = 357 + pitch * (j - (n - 1) * 0.5);
        if (focused) rect(x - 18, y - 41, end - x + 32, 81, accent + "0e", 10);
        type(b.label, x, y - 5, 24, label, 500, "left", 364);
        type(
          b.display,
          end,
          y - 5,
          27,
          focused ? accent : mute,
          600,
          "right",
          331,
        );
        rect(x, y + 11, end - x, 16, "#203445", 4);
        rect(x, y + 11, (end - x) * ratio, 16, focused ? colors : "#648094", 4);
      } else {
        const pitch = (end - x) / n,
          mid = x + (j + 0.5) * pitch;
        const h = 264 * ratio,
          w = Math.min(114, pitch * 0.55);
        rect(
          mid - w / 2,
          496 - h,
          w,
          h,
          focused ? grad(0, 496, 0, -264, deep, accent) : "#506d85",
          4,
        );
        if (h > 3)
          rect(mid - w / 2, 496 - h, w, 3, focused ? accent : "#8099b2", 2);
        type(
          b.display,
          mid,
          479 - h,
          25,
          focused ? accent : mute,
          600,
          "center",
          pitch - 10,
        );
        type(b.label, mid, 535, 22, label, 500, "center", pitch - 10);
      }
    }
    rect(56, 572, 1168, 1, "#415262");
    caption(beats[active].text);
    const width = 1168 / total;
    for (let j = 0; j < total; j++) {
      rect(56 + j * width, 688, width - 5, 4, "#223344", 2);
      const pos = clamp(offset + i / beatFrames - j + 1 / beatFrames);
      rect(56 + j * width, 688, (width - 5) * pos, 4, accent, 2);
    }
    return canvas.toDataURL("image/png").split(",")[1];
  };
}

function time(beats) {
  const sec = beats * 5;
  return (
    [Math.floor(sec / 3600), Math.floor(sec / 60) % 60, sec % 60]
      .map((x) => String(x).padStart(2, "0"))
      .join(":") + ",000"
  );
}
async function render(input, out) {
  check(
    input?.endsWith(".json") &&
      out?.endsWith(".mp4") &&
      process.argv.length === 4,
    "用法 node tools/render_directed_workshop.mjs validated.json new-film.mp4",
  );
  const movie = resolve(out),
    srt = movie.slice(0, -4) + ".srt";
  for (const name of [movie, srt])
    check(!lstatSync(name, { throwIfNoEntry: false }), "目标文件已存在");
  const { chapters, inputSha256 } = load(input);
  const { chromium } = await import(
    process.env.LAB_PLAYWRIGHT
      ? pathToFileURL(resolve(process.env.LAB_PLAYWRIGHT)).href
      : "playwright"
  );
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
    await page.route("**/*", (r) => r.abort());
    await page.evaluate(setup, { chapters, beatFrames, fps });
    tmp = mkdtempSync(join(dirname(movie), ".ft-direct-"));
    const target = join(tmp, "result.mp4"),
      sub = join(tmp, "result.srt");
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
        "2",
        "-preset",
        "veryfast",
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
    const clips = [],
      lines = [];
    for (const [j, c] of chapters.entries()) {
      const start = lines.length,
        frames = c.beats.length * beatFrames;
      const hash = createHash("sha256");
      for (let f = 0; f < frames; f++) {
        const bytes = Buffer.from(
          await page.evaluate((a) => window.render(a), [j, f, start]),
          "base64",
        );
        hash.update(bytes);
        if (fault || encoder.stdin.destroyed)
          throw fault || Error("编码意外中止");
        await new Promise((yes, no) =>
          encoder.stdin.write(bytes, (e) => (e ? no(e) : yes())),
        );
      }
      clips.push({
        step: c.step,
        layout: c.layout,
        theme: c.theme,
        start: start * beatFrames,
        frames,
        pngStreamSha256: hash.digest("hex"),
      });
      for (const b of c.beats) {
        const i = lines.length;
        lines.push(
          [i + 1, time(i) + " --> " + time(i + 1), b.text, ""].join("\n"),
        );
      }
    }
    encoder.stdin.end();
    if ((await exit) || fault) throw fault || Error("视频编码失败");
    const total = lines.length * beatFrames;
    const { streams } = JSON.parse(
      execFileSync(
        "ffprobe",
        [
          "-v",
          "error",
          "-show_entries",
          "stream=width,height,avg_frame_rate,nb_frames",
          "-of",
          "json",
          target,
        ],
        { encoding: "utf8" },
      ),
    );
    const [v] = streams;
    check(
      streams.length === 1 &&
        v.width === 1280 &&
        v.height === 720 &&
        v.avg_frame_rate === "24/1" &&
        Number(v.nb_frames) === total,
      "输出帧数或尺寸不符",
    );
    writeFileSync(sub, lines.join("\n") + "\n", { flag: "wx" });
    linkSync(sub, srt);
    try {
      linkSync(target, movie);
    } catch (e) {
      if (lstatSync(srt, { throwIfNoEntry: false })?.ino === lstatSync(sub).ino)
        unlinkSync(srt);
      throw e;
    }
    console.log(
      JSON.stringify(
        { inputSha256, clips, total, fps, seconds: total / fps },
        null,
        2,
      ),
    );
  } finally {
    if (encoder?.exitCode === null) encoder.kill();
    if (tmp) rmSync(tmp, { recursive: true, force: true });
    await browser.close();
  }
}
await render(...process.argv.slice(2));
