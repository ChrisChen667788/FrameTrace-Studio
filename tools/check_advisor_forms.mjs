// Launched by check_advisor_parity.py only, against its private loopback workspace.
import assert from "node:assert/strict";
import { writeFileSync, readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { join } from "node:path";

const [root, module, executable] = process.argv.slice(2);
const { chromium } = await import(pathToFileURL(module).href);
const { pid, v, actions } = JSON.parse(
  readFileSync(join(root, "catalog.json")),
);
const origin = "http://127.0.0.1:8826";
const endpoint = origin + "/api/advisor/" + pid + "/" + v + "/plan";
const proof = process.env.FT_PARITY_SESSION;
assert(proof && actions.length === 60 && /^[a-f0-9]{32}$/.test(pid));
const browser = await chromium.launch({
  executablePath: executable || undefined,
  args: ["--disable-background-networking"],
});

// Use the array editors to make the same number of rows as the reference.
// Object order follows the contract. Every leaf is filled through its own control.
async function fill(form, data) {
  for (let i = 0; ; i++) {
    assert(i < 100, "Array controls did not settle");
    const changed = await form.evaluate((node, values) => {
      function resize(value, parent) {
        if (!value || typeof value !== "object") return false;
        if (Array.isArray(value)) {
          const rows = parent.querySelectorAll(":scope > .schemaItem");
          if (rows.length < value.length) {
            parent.querySelector(":scope > button").click();
            return true;
          }
          if (rows.length > value.length) {
            rows[rows.length - 1]
              .querySelector(":scope > .adRow > button:last-child")
              .click();
            return true;
          }
          return value.some((item, n) =>
            resize(item, rows[n].firstElementChild),
          );
        }
        return Object.values(value).some((item, n) =>
          resize(item, parent.children[n + 1]),
        );
      }
      return resize(values, node.querySelector("fieldset.schemaBranch"));
    }, data);
    if (!changed) break;
  }
  let count = 0;
  async function enter(value, path = "") {
    if (value && typeof value === "object") {
      for (const [k, child] of Object.entries(value))
        await enter(
          child,
          Array.isArray(value)
            ? path + "[" + (+k + 1) + "]"
            : path
              ? path + "." + k
              : k,
        );
      return;
    }
    const control = form.locator("[data-field=" + JSON.stringify(path) + "]");
    if (value === null) assert.equal(await control.inputValue(), "");
    else if (typeof value === "boolean")
      await control.selectOption(String(value));
    else await control.fill(String(value));
    count++;
  }
  await enter(data);
  return count;
}

async function exercise(start, end) {
  const ctx = await browser.newContext({
    serviceWorkers: "block",
    viewport: { width: 1440, height: 980 },
  });
  const issues = [];
  await ctx.route("**/*", (route) => {
    const req = route.request(),
      url = req.url();
    if (
      (url.startsWith(origin + "/") && req.method() === "GET") ||
      (url === endpoint && req.method() === "POST")
    )
      return route.continue({
        headers: { ...req.headers(), "x-ft-parity": proof },
      });
    issues.push("Unexpected browser request");
    return route.abort();
  });
  await ctx.addInitScript((id) => {
    localStorage.ftLast = id;
  }, pid);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => issues.push(e.message));
  p.on("dialog", (d) => d.accept());
  p.setDefaultTimeout(30000);
  const button = (name) => p.getByRole("button", { name, exact: true }).first();
  const write = (file, data) =>
    writeFileSync(join(root, file), JSON.stringify(data), {
      flag: "wx",
      mode: 0o600,
    });
  try {
    await p.goto(origin);
    await p
      .locator(".studio-switch button:visible,.compactNav button:visible")
      .filter({ hasText: "制作中心" })
      .first()
      .click();
    await p.locator(".adStart").click();
    // Repeat a form with edited content. A fixture echo must fail this check.
    const changed = structuredClone(
      actions.find((a) => a.id === "plant_evidence"),
    );
    changed.example.equipment = "QA-94";
    for (const row of changed.example.sources)
      row.equipment = changed.example.equipment;
    const tests = [...actions, changed];
    for (let i = start; i < end; i++) {
      const action = tests[i];
      const { id, example } = action;
      const started = performance.now();
      await button("能力库 60").click();
      const item = p
        .locator(".adItem")
        .nth(actions.findIndex((x) => x.id === id));
      assert((await item.innerText()).includes(action.title), id);
      await item.click();
      const needs = p.waitForResponse(
        (r) =>
          r.url() === endpoint &&
          r.request().postDataJSON().manual?.[0] === id &&
          !r.request().postDataJSON().inputs?.[id],
      );
      await button("单独使用").click();
      const planned = await needs;
      assert.equal(
        planned.request().postDataJSON().task,
        action.title,
        "obsolete automatic title for " + id,
      );
      const empty = await planned.json();
      assert.deepEqual(
        empty.steps.map((s) => s.id),
        [id],
      );
      const complete = button("使用完整字段表单");
      const form = p.locator('[data-action="' + id + '"]');
      await form.or(complete).first().waitFor();
      if (await complete.isVisible()) await complete.click();
      await form.waitFor();
      const submit = form.locator('[type="submit"]');
      if (i === 0) {
        await submit.click();
        await form.getByRole("alert").first().waitFor();
        assert(await form.locator("[data-field]:focus").count());
        await p.screenshot({ path: join(root, "invalid.png") });
      }
      const fields = await fill(form, example);
      const candidate = p.waitForResponse(
        (r) =>
          r.url() === endpoint && !!r.request().postDataJSON().inputs?.[id],
      );
      await submit.click();
      const res = await candidate;
      assert.equal(res.status(), 200);
      const order = res.request().postDataJSON(),
        plan = await res.json();
      assert.deepEqual(order.manual, [id]);
      assert.equal(order.task, action.title);
      assert.equal(order.demo, false);
      assert.deepEqual(order.inputs, { [id]: example });
      assert.equal(plan.status, "matched", id);
      const download = p.waitForEvent("download");
      await button("导出 CLI 工作单").click();
      const exported = await download;
      const slug = String(i + 1).padStart(2, "0");
      const file = join(root, slug + ".order.json");
      await exported.saveAs(file);
      assert.deepEqual(JSON.parse(readFileSync(file)), order);
      write(slug + ".form.json", {
        id,
        fields,
        elapsed_ms: Math.round(performance.now() - started),
        order,
        plan,
        empty,
      });
      console.log("form", slug, id, fields);
      if (i === 0) await p.screenshot({ path: join(root, "export.png") });
      assert.deepEqual(issues, []);
    }
    // Typing exactly the same text as an automatic title must transfer ownership.
    // Also check an ordinary manual prompt followed by another single-action selection.
    await button("清空").click();
    const prompt = p.getByLabel("任务要求", { exact: true });
    const text =
      start === 0 ? tests[end - 1].title : "请核对工程设备的现场资料";
    await prompt.fill("");
    await prompt.fill(text);
    await button("能力库 60").click();
    await p.locator(".adItem").nth(1).click();
    const pending = p.waitForResponse(
      (r) =>
        r.url() === endpoint &&
        r.request().postDataJSON().manual?.[0] === actions[1].id,
    );
    await button("单独使用").click();
    const request = await pending;
    assert.equal(request.request().postDataJSON().task, text);
    assert.equal(await prompt.inputValue(), text);
    assert.equal((await request.json()).status, "needs_input");
    assert.deepEqual(issues, []);
    return { start: start + 1, end, manual_text_preserved: text };
  } catch (e) {
    await p
      .screenshot({ path: join(root, "failure-" + start + ".png") })
      .catch(() => {});
    throw e;
  } finally {
    await ctx.close();
  }
}

try {
  const sessions = await Promise.all([exercise(0, 30), exercise(30, 61)]);
  writeFileSync(
    join(root, "browser.json"),
    JSON.stringify({
      browser: browser.version(),
      blank_form_focus: true,
      sessions,
    }),
    { flag: "wx", mode: 0o600 },
  );
} finally {
  await browser.close();
}
