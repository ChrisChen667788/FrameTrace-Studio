import assert from "node:assert/strict";
import { test } from "node:test";
import { protectComposition } from "./EditKeys.ts";

function context() {
  let pending;
  const events = new Map();
  const mock = {
    addEventListener: (name, handler) => events.set(name, handler),
    removeEventListener: (name, handler) => {
      assert.equal(handler, events.get(name));
      events.delete(name);
    },
    setTimeout(fn) {
      pending = fn;
      return 1;
    },
    clearTimeout() {
      pending = undefined;
    },
  };
  const dispose = protectComposition(mock);
  const send = (type, target, extra) => {
    let blocked = false;
    events.get(type)?.({
      type,
      target,
      ...extra,
      stopPropagation: () => {
        blocked = true;
      },
      preventDefault: () => assert.fail("Native IME must remain enabled"),
    });
    return blocked;
  };
  return {
    send,
    dispose,
    count: () => events.size,
    tick: () => pending?.(),
    key: (target, key = "Enter", properties = {}) =>
      send("keydown", target, { key, ...properties }),
  };
}

test("composition belongs to the active editor and its own document", () => {
  const editor = {};
  const main = context(),
    popup = context();
  main.send("compositionstart", editor);
  assert.equal(main.key(editor, "s"), true);
  assert.equal(main.key(editor, "Escape"), true);
  assert.equal(main.send("keyup", editor, { key: " " }), true);
  assert.equal(main.key({}), false);
  assert.equal(popup.key(editor), false);
  main.send("compositionend", editor);
  assert.equal(main.key(editor), true);
  assert.equal(main.key(editor, "s"), false);
  main.tick();
  assert.equal(main.key(editor), false);
  main.dispose();
  popup.dispose();
  assert.equal(main.count() + popup.count(), 0);
});

test("blur, moving input or disposing a popup does not leave shortcuts muted", () => {
  const editor = {},
    main = context();
  for (const name of ["blur", "focusout"]) {
    main.send("compositionstart", editor);
    main.send("focusout", {});
    assert(main.key(editor));
    main.send(name, editor);
    assert(!main.key(editor));
  }
  main.send("compositionstart", editor);
  main.dispose();
  assert.equal(main.count(), 0);
  assert(!main.key(editor));
});

test("single flagged keys are isolated without suppressing the next key", () => {
  const main = context(),
    editor = {};
  for (const properties of [
    { keyCode: 229 },
    { key: "Dead" },
    { isComposing: true },
    { key: "Unidentified" },
    { key: "Process" },
    { getModifierState: (modifier) => modifier === "AltGraph" },
  ]) {
    assert(main.key(editor, "Enter", properties));
    assert(!main.key(editor));
  }
  main.dispose();
});
