/** Exercise a freshly exported page in an ephemeral, offline browser context. */
import { strict as assert } from "node:assert";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
const [engine, html] = process.argv.slice(2);
if (!["chromium", "webkit"].includes(engine) || !html)
  throw Error(
    "node tools/check_plus_offline.mjs chromium|webkit <review.html>",
  );
const driver = await import(
  process.env.LAB_PLAYWRIGHT
    ? pathToFileURL(resolve(process.env.LAB_PLAYWRIGHT)).href
    : "playwright"
);
const tmp = mkdtempSync(resolve(tmpdir(), "ft-offline-"));
const browser = await driver[engine].launch({
  headless: true,
  executablePath: process.env.LAB_BROWSER || undefined,
});
try {
  const context = await browser.newContext({
    offline: true,
    acceptDownloads: true,
    viewport: { width: 1440, height: 920 },
  });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("request", (r) => {
    if (/^https?:/.test(r.url())) errors.push("Network request");
  });
  page.setDefaultTimeout(5000);
  await page.goto(pathToFileURL(resolve(html)).href);
  const head = page.locator("#heading");
  const workshop = (await head.textContent()).startsWith("471");
  const motion = workshop ? "471" : "322",
    source = workshop ? "421" : "271";
  assert.ok((await head.textContent()).startsWith(motion));
  await page.waitForFunction(
    () => document.querySelector("#drawing").naturalWidth === 1280,
  );
  const src = await page.locator("#drawing").getAttribute("src");
  await page.click("#replay");
  assert.notEqual(src, await page.locator("#drawing").getAttribute("src"));
  const count = await page.evaluate(
    (start) => {
      const items = JSON.parse(
        document.querySelector("#payload").textContent,
      ).items;
      if (
        items.length !== 150 ||
        document.querySelectorAll("#list button").length !== 150
      )
        throw Error("Missing item");
      for (const [pos, i] of items.entries()) {
        document.querySelectorAll("#list button")[pos].click();
        const links = [...document.querySelectorAll("#files a")];
        if (
          i.step !== pos + start ||
          !document.querySelector("#heading").textContent.includes(i.title) ||
          document.querySelectorAll("#rules input").length !== 4 ||
          links[0].download !== i.step + "-case.zip" ||
          links.length !== 3 + Object.keys(i.attachments).length
        )
          throw Error("Review mismatch " + i.step);
      }
      return items.length;
    },
    workshop ? 401 : 251,
  );
  await page.fill("#q", source);
  await page.locator("#list button").first().click();
  assert.ok((await head.textContent()).startsWith(source));
  await page.fill("#notes", "离线自动测试，未提供原件。");
  await page.selectOption("#status", "missing");
  await page.click("#save");
  const pending = page.waitForEvent("download");
  await page.click("#export");
  const name = resolve(tmp, "observations.json");
  await (await pending).saveAs(name);
  const packet = JSON.parse(readFileSync(name, "utf8"));
  assert.equal(packet.independent_acceptance, false);
  assert.equal(packet.records[source].status, "missing");
  await page.reload();
  await page.fill("#q", source);
  await page.locator("#list button").first().click();
  assert.equal(await page.inputValue("#status"), "missing");
  await page.setInputFiles("#pickJSON", {
    name: "invalid.json",
    mimeType: "application/json",
    buffer: Buffer.from(
      JSON.stringify({ ...packet, independent_acceptance: true }),
    ),
  });
  await page.waitForFunction(() =>
    document.querySelector("#notice").textContent.includes("拒绝导入"),
  );
  await page.setInputFiles("#pickJSON", name);
  await page.waitForFunction(() =>
    document.querySelector("#notice").textContent.includes("已读取 1 项"),
  );
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 780 });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await page.click("#showList");
    await page.fill("#q", motion);
    await page.locator("#list button").first().click();
    assert.ok((await head.textContent()).startsWith(motion));
  }
  assert.deepEqual(errors, []);
  console.log(
    JSON.stringify({
      engine,
      count,
      errors,
      replay: true,
      recordRoundTrip: true,
      rejectAcceptance: true,
      narrow: [390, 320],
    }),
  );
} finally {
  await browser.close();
  rmSync(tmp, { recursive: true, force: true });
}
