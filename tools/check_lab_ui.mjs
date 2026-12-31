/** Exercise a fresh, isolated local release build. Never point this probe at a user's workspace. */
import fs from "node:fs";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, resolve, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { setTimeout as pause } from "node:timers/promises";
import assert from "node:assert/strict";

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const [engine, output] = process.argv.slice(2);
if (!["chromium", "webkit"].includes(engine) || !output)
  throw Error(
    "node tools/check_lab_ui.mjs <chromium|webkit> <new-output-directory>",
  );
const { chromium, webkit } = await import(
  process.env.LAB_PLAYWRIGHT
    ? pathToFileURL(resolve(process.env.LAB_PLAYWRIGHT)).href
    : "playwright"
);
const dir = resolve(output);
const python = process.env.LAB_PYTHON || join(root, ".venv", "bin", "python");
fs.accessSync(join(root, "client", "release", "index.html"));
fs.mkdirSync(dir, { mode: 0o700 });
const home = mkdtempSync(join(tmpdir(), "ft-lab-test-"));
const signal = join(home, "port");
const probe = String.raw`
import sys,socket,uvicorn
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from frametrace.app import app
with socket.socket() as sock:
    sock.bind(("127.0.0.1",0))
    sock.listen()
    cfg=uvicorn.Config(app,log_level="error",access_log=False,proxy_headers=False)
    Path(sys.argv[1]).write_text(str(sock.getsockname()[1]))
    uvicorn.Server(cfg).run(sockets=[sock])
`;
const child = spawn(python, ["-IB", "-c", probe, signal], {
  cwd: root,
  stdio: ["ignore", "ignore", "inherit"],
  env: {
    PATH: process.env.PATH,
    LANG: "en_US.UTF-8",
    HOME: home,
    TMPDIR: home,
    FT_DEMO_BUILDS: "manual",
    FT_HOME: join(home, "blank"),
    OMP_NUM_THREADS: "1",
    OPENBLAS_NUM_THREADS: "1",
  },
});
const exited = once(child, "exit").catch(() => []);
let browser, base;
const runs = [],
  issues = [],
  checks = [];
const save = () =>
  fs.writeFileSync(
    join(dir, "results.json"),
    JSON.stringify(
      { engine, version: browser?.version(), runs, issues, checks },
      null,
      2,
    ),
  );
async function start() {
  const deadline = Date.now() + 120000;
  while (
    Date.now() < deadline &&
    child.exitCode === null &&
    child.signalCode === null &&
    child.pid
  ) {
    if (fs.existsSync(signal)) {
      const port = readFileSync(signal, "utf8");
      if (/^\d+$/.test(port)) {
        base = "http://127.0.0.1:" + port;
        try {
          if (
            (
              await fetch(base, {
                signal: AbortSignal.timeout(8000),
                redirect: "error",
              })
            ).ok
          )
            return;
        } catch {}
      }
    }
    await pause(200);
  }
  throw Error("本地隔离服务启动失败");
}
try {
  await start();
  browser = await (engine === "webkit" ? webkit : chromium).launch({
    headless: true,
    timeout: 90000,
    executablePath: process.env.LAB_BROWSER,
  });
  const context = await browser.newContext({
    acceptDownloads: true,
    viewport: { width: 1440, height: 920 },
    locale: "zh-CN",
    serviceWorkers: "block",
  });
  const page = await context.newPage();
  page.setDefaultTimeout(60000);
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (["blob:", "data:"].includes(url.protocol) || url.origin === base)
      return route.continue();
    issues.push("禁止外部连接");
    return route.abort();
  });
  page.on("pageerror", (e) => {
    issues.push(e.name+": "+e.message.slice(0,240));
    console.error(issues.at(-1));
  });
  const snap = async (name) =>
    page.screenshot({
      path: join(dir, name + ".png"),
      animations: "disabled",
      timeout: 90000,
    });
  const dialog = page.getByRole("dialog", { name: "制作实验室" });
  const button = (label, parent = page) =>
    parent.getByRole("button", { name: label, exact: true });
  const search = dialog.getByRole("textbox", { name: "查找制作工具" });
  await page.goto(base, { timeout: 90000 });
  await button("制作实验室").click();
  await search.waitFor();
  await dialog.locator(".labRow").first().waitFor();
  await exercise({ page, dialog, button, search, snap });
  assert.equal(new Set(runs.map((r) => r.n)).size, 450);
  assert.equal(runs.length, 451);
  assert.deepEqual(issues, []);
  console.log(engine, runs.length, "次执行", checks.length, "项操作检查");
} catch (e) {
  issues.push(String(e).slice(0, 450));
  process.exitCode = 1;
  console.error(issues.at(-1));
} finally {
  save();
  try {
    await browser?.close();
  } finally {
    if (child.pid && child.exitCode === null && child.signalCode === null) {
      child.kill("SIGTERM");
      const timer = setTimeout(() => child.kill("SIGKILL"), 6000);
      await exited;
      clearTimeout(timer);
    }
    rmSync(home, { recursive: true, force: true });
  }
}
async function exercise({ page, dialog, button, search, snap }) {
  const pick = async (n) => {
    await search.fill(String(n));
    await dialog
      .locator(".labRow button:first-child:not(:disabled) code")
      .filter({ hasText: new RegExp("^" + n + "$") })
      .waitFor({ timeout: 5000 });
    await search.press("Enter");
    await dialog
      .locator(".labTask header small")
      .filter({ hasText: "#" + n })
      .waitFor({ timeout: 5000 });
  };
  async function exec(n, bad = false) {
    const start = performance.now();
    const response = page.waitForResponse(
      (r) => r.request().method() === "POST" && r.url().endsWith("/run"),
      { timeout: 90000 },
    );
    await button("运行并保存", dialog).click();
    const r = await response;
    if (bad) {
      assert.equal(r.status(), 422);
      await dialog.getByRole("alert").waitFor();
      checks.push("duplicate-rejected");
      return;
    }
    if (!r.ok())
      throw Error(
        n + " HTTP " + r.status() + " " + (await r.text()).slice(0, 120),
      );
    const data = await r.json();
    assert.equal(data.result.step, n);
    assert.equal(data.result.independent_acceptance, false);
    await dialog.locator(".labSummary").waitFor({ timeout: 20000 });
    await page.waitForFunction(
      (summary) =>
        document.querySelector(".labSummary")?.textContent === summary,
      data.result.summary,
      { timeout: 10000 },
    );
    await button("运行并保存", dialog).waitFor();
    runs.push({
      n,
      job: data.job,
      origin: data.origin,
      ms: Math.round(performance.now() - start),
      files: data.result.files.map((f) => f.name),
      hash: data.result.result_sha256,
    });
    save();
    return data;
  }
  const download = async (f) => {
    const [d] = await Promise.all([
      page.waitForEvent("download"),
      dialog
        .locator(".labFiles button")
        .filter({ hasText: f.name })
        .first()
        .click(),
    ]);
    assert.equal(d.suggestedFilename(), f.name);
    const raw = readFileSync(await d.path());
    assert.equal(raw.length, f.size);
    assert.equal(createHash("sha256").update(raw).digest("hex"), f.sha256);
    checks.push("download " + f.name);
  };
  const seen = new Set();
  assert.equal(await dialog.locator(".labRow").count(), 450);
  const quick = dialog.getByLabel("快速进入讲解流程");
  assert.ok(
    (await quick.boundingBox()).height <= 48,
    "scene picker covers the sidebar",
  );
  await quick.selectOption("271");
  await dialog
    .locator(".labTask header small")
    .filter({ hasText: "#271" })
    .waitFor();
  checks.push("scene picker");
  {
    const total = () => dialog.locator(".labRow").count();
    assert.equal(await total(), 150);
    for (const [tab, expected] of [
      ["进阶", 150],
      ["基础", 150],
      ["工坊", 150],
      ["全部", 450],
    ]) {
      await button(tab, dialog).click();
      assert.equal(await total(), expected);
    }
    checks.push("base and extension catalogue filters");
    for (let n = 101; n <= 550; n++) {
      await pick(n);
      const data = await exec(n);
      assert.equal(data.origin, "example", "unexpected origin " + n);
      if (n === 461) {
        const rail = dialog.getByLabel("轨迹逐帧监看");
        await rail.getByRole("button", { name: "正视" }).click();
        const scrub = rail.getByLabel("逐帧定位");
        await scrub.press("End");
        assert.equal(
          await scrub.inputValue(),
          String(data.result.data.positions.length - 1),
        );
        await rail.getByRole("button", { name: "回到首帧" }).click();
        assert.equal(await scrub.inputValue(), "0");
        await rail.getByRole("button", { name: "播放轨迹" }).click();
        await page.waitForFunction(
          () => Number(document.querySelector(".workTime input")?.value) > 0,
        );
        await rail.getByRole("button", { name: "暂停轨迹" }).click();
        checks.push("rail controls");
        await rail.scrollIntoViewIfNeeded();
        await snap("rail-controls");
      }
      if (n === 421) {
        await button("图表预览", dialog).click();
        await page.waitForFunction(() => {
          const image = document.querySelector(".labPreview img");
          const panel = image?.closest(".labResult");
          if (!panel || !image.complete || image.naturalWidth !== 1280)
            return false;
          const rect = image.getBoundingClientRect();
          const view = panel.getBoundingClientRect();
          return (
            rect.height > 0 &&
            rect.top >= Math.max(view.top, 0) - 1 &&
            rect.bottom <= Math.min(view.bottom, innerHeight) + 1
          );
        }, undefined, { timeout: 5000 });
        await snap("water-brief");
        await button("关闭预览", dialog).click();
        checks.push("brief preview");
      }
      for (const f of data.result.files) {
        const ext = f.name.split(".").pop();
        if (
          seen.has(ext) &&
          !(n === 322 && ext === "svg") &&
          !(n === 251 && ext === "glb")
        )
          continue;
        seen.add(ext);
        await download(f);
        {
          await button("预览 " + f.name, dialog).click();
          const region = dialog.locator(".labPreview");
          await region.waitFor();
          if (ext === "svg")
            await page.waitForFunction(
              () => document.querySelector(".labPreview img")?.naturalWidth > 0,
            );
          if (ext === "wav")
            await page.waitForFunction(
              () => document.querySelector(".labPreview audio")?.duration > 0,
            );
          if (ext === "glb") {
            await region.getByText("三角面", { exact: true }).waitFor();
            checks.push((await region.innerText()).slice(0, 85));
          }
          if (n === 322) {
            const before = await region.locator("img").getAttribute("src");
            await button("重新播放图层", dialog).click();
            await page.waitForFunction((old) => {
              const img = document.querySelector(".labPreview img");
              return img?.naturalWidth > 0 && img.src !== old;
            }, before);
            checks.push("motion replay");
            await snap("slider-preview");
          }
          if (["svg", "glb", "wav", "srt"].includes(ext)) await snap(ext);
          await button("关闭预览", dialog).click();
          await region.waitFor({ state: "detached" });
          checks.push("preview " + ext);
        }
      }
      if (
        [
          251, 271, 288, 351, 362, 401, 411, 421, 431, 441, 501, 511, 531,
        ].includes(n)
      ) {
        for (const [label, type] of [
          ["下载完整复演包", "case"],
          ["下载讲解素材包", "lesson"],
        ]) {
          const [d] = await Promise.all([
            page.waitForEvent("download", { timeout: 15000 }),
            dialog.locator("button").filter({ hasText: label }).first().click(),
          ]);
          await d.saveAs(join(dir, type + "-" + n + ".zip"));
          const pin = await dialog.locator(".labPin code").textContent();
          assert.match(pin, /^[a-f0-9]{64}$/);
          fs.writeFileSync(join(dir, type + "-" + n + ".pin"), pin);
          checks.push(type + " " + n);
        }
      }
      if (
        [
          111, 131, 152, 171, 192, 204, 226, 249, 251, 271, 322, 351, 380, 400,
          401, 421, 461, 471, 511, 521, 550,
        ].includes(n)
      )
        await snap(String(n));
    }
  }
  await pick(101);

  await button("复制末行", dialog).click();
  await exec(101, true);
  await button("删除第 3 行", dialog).click();
  const first = dialog.getByLabel("第 1 行 part", { exact: true });
  await first.fill("B");
  await first.blur();
  const b = await exec(101);
  assert.equal(b.inputs[Object.keys(b.inputs)[0]][0].part, "B");
  assert.ok(b.parent);
  assert.notEqual(b.origin, "example");
  await button("运行记录", dialog).click();
  await dialog.locator(".labPast").nth(1).click();
  await button("复用这次输入", dialog).click();
  assert.equal(await first.inputValue(), "A");
  const num = dialog.getByLabel("第 1 行 revision", { exact: true });
  await num.fill("");
  await button("运行并保存", dialog).click();
  await dialog
    .getByRole("alert")
    .filter({ hasText: "请填写有效数字" })
    .waitFor();
  await num.fill("2");
  await num.blur();
  checks.push("invalid numeric cell blocked");
  checks.push("edit, history, restore");
  for (const width of [1152, 820, 768, 390, 320, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    await page.waitForTimeout(140);
    const overflow = await dialog.evaluate(
      (el) => el.scrollWidth - el.clientWidth,
    );
    assert.ok(overflow <= 1, "overflow " + overflow + " at " + width);
    if (width === 390) await snap("narrow");
    checks.push(width);
  }
  await button("关闭制作实验室").click();
  await dialog.waitFor({ state: "hidden" });
  await page.reload();
  await button("制作实验室").click();
  await search.waitFor();
  await pick(101);
  await button("运行记录", dialog).click();
  await dialog.locator(".labPast").first().click();
  await button("复用这次输入", dialog).click();
  assert.equal(await first.inputValue(), "B");
  checks.push("reload and recover");
}
