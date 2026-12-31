import assert from "node:assert/strict";
import test from "node:test";
import {
  forgetSession,
  preference,
  remember,
  requestedRun,
  targetRun,
} from "./NavigationStorage.ts";

function blocked() {
  throw new DOMException("Storage unavailable", "SecurityError");
}
function mockStorage(t, name, get) {
  const before = Object.getOwnPropertyDescriptor(globalThis, name);
  Object.defineProperty(globalThis, name, { configurable: true, get });
  t.after(() => {
    if (before) Object.defineProperty(globalThis, name, before);
    else delete globalThis[name];
  });
}

test("blocked storage getters retain navigation but never claim draft removal", (t) => {
  mockStorage(t, "localStorage", blocked);
  mockStorage(t, "sessionStorage", blocked);
  assert.equal(preference("ftMode"), null);
  assert.equal(remember("ftMode", "审阅"), false);
  assert.equal(preference("ftMode"), "审阅");
  assert.equal(remember("ws.film", "v401"), false);
  assert.equal(preference("ws.film"), "v401");
  assert.equal(preference("ws.cad"), null);
  assert.equal(forgetSession("frametrace.draft.one.4"), false);
  assert.equal(targetRun("one", "r4"), false);
  assert.deepEqual(requestedRun("one"), { rid: "r4", available: false });
  assert.deepEqual(requestedRun("other"), { rid: null, available: false });
});

test("failed selection writes mask stale tools until storage recovers", (t) => {
  const map = new Map([["ws.cad", "v200"]]);
  const storage = { getItem: (key) => map.get(key), setItem: blocked };
  mockStorage(t, "localStorage", () => storage);
  assert.equal(preference("ws.cad"), "v200");
  assert.equal(remember("ws.cad", "x205"), false);
  assert.equal(preference("ws.cad"), "x205");
  storage.setItem = (key, value) => map.set(key, value);
  assert.equal(remember("ws.cad", "x209"), true);
  assert.equal(map.get("ws.cad"), "x209");
  map.set("ws.cad", "x203");
  assert.equal(preference("ws.cad"), "x203");
});

test("failed history request and removal never reopen a stale pointer", (t) => {
  const map = new Map([["ft.run.p", "old"]]);
  const storage = {
    getItem: (key) => map.get(key) ?? null,
    setItem: blocked,
    removeItem: blocked,
  };
  mockStorage(t, "sessionStorage", () => storage);
  assert.equal(targetRun("p", "chosen"), false);
  assert.deepEqual(requestedRun("p"), { rid: "chosen", available: false });
  assert.equal(targetRun("p", null), false);
  assert.deepEqual(requestedRun("p"), { rid: null, available: false });
  storage.removeItem = (key) => map.delete(key);
  assert.equal(targetRun("p", null), true);
  assert.deepEqual(requestedRun("p"), { rid: null, available: true });
});

test("a denied read preserves a selected history record after a successful write", (t) => {
  const map = new Map();
  const storage = {
    getItem: blocked,
    setItem: (key, value) => map.set(key, value),
    removeItem: (key) => map.delete(key),
  };
  mockStorage(t, "localStorage", () => storage);
  mockStorage(t, "sessionStorage", () => storage);
  assert.equal(remember("ws.all", "n046"), true);
  assert.equal(preference("ws.all"), "n046");
  assert.equal(targetRun("two", "selected"), true);
  assert.deepEqual(requestedRun("two"), { rid: "selected", available: false });
  assert.equal(targetRun("two", null), true);
  assert.equal(map.has("ft.run.two"), false);
});
