export const editNames = {
  ArrowLeft: "上一帧",
  ArrowRight: "下一帧",
  j: "反向巡帧",
  k: "暂停巡帧",
  l: "正向巡帧",
  i: "标记入点",
  o: "标记出点",
  s: "拆镜",
  z: "适配选区",
};
export type Binding = keyof typeof editNames;
export type KeyMap = Record<Binding, string>;
export const commands = Object.keys(editNames) as Binding[];
export const factoryKeys = Object.fromEntries(
  commands.map((k) => [k, k]),
) as KeyMap;
export const displayKey = (key: string) =>
  key === "ArrowLeft" ? "←" : key === "ArrowRight" ? "→" : key.toUpperCase();
export function parseEditKeys(raw: string | null): KeyMap {
  try {
    const obj = JSON.parse(raw || "null");
    if (
      obj &&
      commands.every(
        (k) =>
          typeof obj[k] === "string" &&
          /^([a-z]|ArrowLeft|ArrowRight)$/.test(obj[k]),
      ) &&
      new Set(commands.map((k) => obj[k])).size === commands.length
    )
      return Object.fromEntries(commands.map((k) => [k, obj[k]])) as KeyMap;
  } catch {
    /* unreadable preferences use safe defaults */
  }
  return factoryKeys;
}
type Press = Pick<
  KeyboardEvent,
  "key" | "isComposing" | "keyCode" | "metaKey" | "ctrlKey" | "altKey"
>;
export function composing(
  e: Pick<Press, "key" | "isComposing" | "keyCode"> &
    Partial<Pick<KeyboardEvent, "getModifierState">>,
) {
  return (
    e.isComposing ||
    e.getModifierState?.("AltGraph") ||
    e.key === "Unidentified" ||
    e.keyCode === 229 ||
    e.key === "Process" ||
    e.key === "Dead"
  );
}

// React portals can move to a second document without remounting their inputs.
// Track the actual editor in each window, not a global "typing" flag. Some IMEs
// report ordinary Enter/Escape events while their composition is still active.
export function protectComposition(win: Window) {
  let editor: EventTarget | null = null;
  let committed: EventTarget | null = null;
  let reset = 0;
  function clear() {
    editor = committed = null;
    win.clearTimeout(reset);
  }
  function begin(e: Event) {
    clear();
    editor = e.target;
  }
  function end(e: Event) {
    clear();
    committed = e.target;
    // A final Enter can arrive after compositionend in the same input task.
    reset = win.setTimeout(clear, 0);
  }
  function leave(e: Event) {
    if (e.target === editor || e.target === committed) clear();
  }
  function guard(e: KeyboardEvent) {
    if (
      composing(e) ||
      (editor && editor === e.target) ||
      (committed && committed === e.target && e.key === "Enter")
    ) {
      // Keep native text conversion and input events; only isolate app shortcuts.
      e.stopPropagation();
    }
  }
  win.addEventListener("compositionstart", begin, true);
  win.addEventListener("compositionend", end, true);
  win.addEventListener("focusout", leave, true);
  win.addEventListener("blur", clear);
  win.addEventListener("keydown", guard, true);
  win.addEventListener("keyup", guard, true);
  return () => {
    clear();
    win.removeEventListener("compositionstart", begin, true);
    win.removeEventListener("compositionend", end, true);
    win.removeEventListener("focusout", leave, true);
    win.removeEventListener("blur", clear);
    win.removeEventListener("keydown", guard, true);
    win.removeEventListener("keyup", guard, true);
  };
}
export function editKey(e: Press, keys: KeyMap) {
  if (composing(e)) return "";
  // Keep global save/undo and OS commands distinct from edit remaps.
  if (e.ctrlKey || e.metaKey || e.altKey) return e.key;
  const physical = /^[A-Z]$/.test(e.key) ? e.key.toLowerCase() : e.key;
  return (
    commands.find((k) => keys[k] === physical) ??
    (Object.hasOwn(editNames, physical) ? "" : e.key)
  );
}
