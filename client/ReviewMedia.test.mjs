import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import {
  expectedFile,
  expectedMix,
  samePlayback,
  validReceipt,
  verifiedPreview,
} from "./ReviewMedia.ts";

const bytes = "frame A";
const digest = createHash("sha256").update(bytes).digest("hex");
const origin = "http://127.0.0.1";
const path = "/api/files/abc/1/movie.mp4";

test("bind shots by unique id, programs by their exact name", () => {
  const shot = { id: "S01", sha256: digest };
  const report = {
    sha256: "1".repeat(64),
    shots: [{ ...shot, id: "S02", sha256: "2".repeat(64) }, shot],
  };
  assert.equal(expectedFile(report, "movie.mp4"), report.sha256);
  assert.equal(expectedFile(report, "S01.mp4"), digest);
  for (const name of [
    "S1.mp4",
    "/S01.mp4",
    "../S01.mp4",
    "S03.mp4",
    "movie.mp4?",
  ])
    assert.equal(expectedFile(report, name), undefined);
  assert.equal(expectedFile({ shots: [shot, shot] }, "S01.mp4"), undefined);
  const file = { name: "program.mp4", sha256: digest };
  assert.equal(expectedMix({ files: [file] }), digest);
  assert.equal(expectedMix({ files: [file, file] }), undefined);
  assert.equal(
    expectedMix({ files: [{ ...file, name: "movie.mp4" }] }),
    undefined,
  );
  for (const hash of [
    "",
    null,
    1,
    digest.toUpperCase(),
    digest.slice(1),
    digest + "\n",
  ])
    assert.equal(validReceipt(hash), false);
});

test("an intact URL alone cannot identify the current decoded source", () => {
  const url = "blob:" + origin + "/1";
  const el = { src: url, currentSrc: url, srcObject: null };
  assert.ok(samePlayback(el, url));
  for (const change of [
    { src: path },
    { currentSrc: "" },
    { currentSrc: path },
    { srcObject: {} },
  ]) {
    assert.equal(samePlayback({ ...el, ...change }, url), false);
  }
  assert.equal(samePlayback({ src: path, currentSrc: path }, path), false);
  assert.equal(samePlayback(null, url), false);
});

test("a receipt fetch pins request integrity and independently checks short blobs", async (t) => {
  Object.defineProperty(globalThis, "location", {
    value: { origin },
    configurable: true,
  });
  t.after(() => {
    delete globalThis.location;
  });
  const controller = new AbortController();
  let response = {};
  const mock = t.mock.method(globalThis, "fetch", async (req) => {
    assert.equal(req.headers.get("x-ft-review"), digest);
    assert.equal(
      req.integrity,
      "sha256-" + Buffer.from(digest, "hex").toString("base64"),
    );
    assert.equal(req.redirect, "error");
    assert.equal(req.cache, "no-store");
    assert.equal(req.mode, "same-origin");
    const res = new Response(response.body ?? bytes, {
      status: response.status ?? 200,
      headers: { "Content-Type": "video/mp4", ...response.headers },
    });
    Object.defineProperty(res, "url", { value: response.url ?? req.url });
    return res;
  });
  const read = (url = path, sha = digest) =>
    verifiedPreview(url, sha, controller.signal);
  for (const target of [
    "https://example.org" + path,
    path + "?x=1",
    path + "#test",
    "/other",
  ])
    await assert.rejects(read(target));
  await assert.rejects(read(path, ""));
  assert.equal(mock.mock.callCount(), 0);
  assert.equal(await (await read()).text(), bytes);
  for (const item of [
    { body: "frame B" },
    { body: "" },
    { url: origin + path + "2" },
    { status: 206 },
    { status: 403 },
    { headers: { "Content-Range": "bytes 0-6/7" } },
    { headers: { "Content-Type": "text/html" } },
  ]) {
    response = item;
    await assert.rejects(read());
  }
  response = {};
  controller.abort();
  await assert.rejects(read());
});
