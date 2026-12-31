import type { KeyMap } from "./EditKeys";

export const workspaceDefaults = {
  main: "Mod+Shift+1",
  production: "Mod+Shift+2",
  edit: "Mod+Shift+3",
  workshop: "Mod+Shift+4",
  handoff: "Mod+Shift+5",
  desk: "Mod+Shift+6",
  dock: "Mod+Shift+7",
  detach: "Mod+Shift+8",
  reset: "Mod+Shift+9",
};
export type WorkspaceMap = typeof workspaceDefaults;
export type KeySet = { workspace: WorkspaceMap; edit: KeyMap };
export type KeyState = { current: KeySet; previous: KeySet | null };
type StoragePort = Pick<Storage, "getItem" | "setItem">;
export const profileKey = "ft.key-profile.1";
const legacyWorkspace = "ft.workspace.keys.1",
  legacyEdit = "ft.edit.keys.1";
const format = "frametrace-keys/1";
export const fileLimit = 8192;

export const validWorkspace = (v: unknown): v is string =>
  typeof v === "string" && /^(Mod\+Shift|Alt\+Shift|Mod\+Alt)\+[0-9]$/.test(v);
const validEdit = (v: unknown): v is string =>
  typeof v === "string" && /^(?:[a-z]|ArrowLeft|ArrowRight)$/.test(v);

function exact(
  input: unknown,
  fields: string[],
): asserts input is Record<string, unknown> {
  if (
    !input ||
    typeof input !== "object" ||
    Array.isArray(input) ||
    Object.keys(input).length !== fields.length ||
    !fields.every((k) => Object.hasOwn(input, k))
  )
    throw new Error("请使用完整的镜证键位文件，不能添加其他字段。");
}

function checked<T extends Record<string, string>>(
  input: unknown,
  defaults: T,
  valid: (s: unknown) => boolean,
): T {
  const keys = Object.keys(defaults);
  exact(input, keys);
  const values = keys.map((k) => input[k]);
  if (!values.every(valid))
    throw new Error("键位格式无效，请检查修饰键和按键。");
  if (new Set(values).size !== keys.length)
    throw new Error("存在重复快捷键，请修正冲突。");
  return Object.fromEntries(keys.map((k) => [k, input[k]])) as T;
}

export function keyTools(factory: KeyMap) {
  const defaults: KeyState = {
    current: { workspace: workspaceDefaults, edit: factory },
    previous: null,
  };
  function clean(input: unknown): KeySet {
    exact(input, ["workspace", "edit"]);
    return {
      workspace: checked(input.workspace, workspaceDefaults, validWorkspace),
      edit: checked(input.edit, factory, validEdit),
    };
  }
  function decode(raw: string): KeySet {
    if (new TextEncoder().encode(raw).length > fileLimit)
      throw new Error("键位文件不能超过 8 KB。");
    let input: unknown;
    try {
      input = JSON.parse(raw);
    } catch {
      throw new Error("无法读取 JSON 键位文件。");
    }
    exact(input, ["format", "workspace", "edit"]);
    if (input.format !== format) throw new Error("不支持此键位版本。");
    const value = clean({ workspace: input.workspace, edit: input.edit });
    // After schema validation all leaf values are flat, whitelisted strings.
    const count =
      3 + Object.keys(workspaceDefaults).length + Object.keys(factory).length;
    if (raw.match(/"(?:\\.|[^"\\])*"\s*:/g)?.length !== count)
      throw new Error("文件中有重复字段，请重新导出。");
    return value;
  }
  function encode(value: KeySet) {
    return JSON.stringify({ format, ...clean(value) }, null, 2);
  }
  function read(port: StoragePort): KeyState {
    const raw = port.getItem(profileKey);
    if (raw !== null) {
      const saved: unknown = JSON.parse(raw);
      exact(saved, ["current", "previous"]);
      return {
        current: clean(saved.current),
        previous: saved.previous === null ? null : clean(saved.previous),
      };
    }
    function legacy<T extends Record<string, string>>(
      name: string,
      map: T,
      valid: (s: unknown) => boolean,
    ) {
      const data = port.getItem(name);
      try {
        return data === null ? map : checked(JSON.parse(data), map, valid);
      } catch {
        return map;
      }
    }
    return {
      current: {
        workspace: legacy(legacyWorkspace, workspaceDefaults, validWorkspace),
        edit: legacy(legacyEdit, factory, validEdit),
      },
      previous: null,
    };
  }
  function commit(
    port: StoragePort,
    base: KeyState,
    change: { kind: "save" | "import"; keys: KeySet } | { kind: "undo" },
  ): KeyState {
    const stored = read(port);
    if (JSON.stringify(stored) !== JSON.stringify(base))
      throw new Error("其他窗口已更新键位，请重新预览。");
    if (change.kind === "undo" && !stored.previous)
      throw new Error("没有可撤回的导入。");
    const current =
      change.kind === "undo" ? stored.previous! : clean(change.keys);
    if (change.kind !== "undo" && encode(current) === encode(stored.current))
      return stored;
    const next = {
      current,
      previous: change.kind === "import" ? stored.current : null,
    };
    // A single atomic Web Storage write for both groups and their undo data.
    port.setItem(profileKey, JSON.stringify(next));
    return next;
  }
  return { defaults, read, encode, decode, commit };
}

export function keyStore(factory: KeyMap) {
  const tools = keyTools(factory);
  function load() {
    try {
      return tools.read(window.localStorage);
    } catch {
      return tools.defaults;
    }
  }
  let state = load();
  const observers = new Set<() => void>();
  function publish(value: KeyState) {
    if (JSON.stringify(value) === JSON.stringify(state)) return;
    state = value;
    observers.forEach((fn) => fn());
  }
  window.addEventListener("storage", (e) => {
    if (
      e.key === null ||
      [legacyWorkspace, legacyEdit, profileKey].includes(e.key)
    )
      publish(load());
  });
  function subscribe(fn: () => void) {
    observers.add(fn);
    return () => {
      observers.delete(fn);
    };
  }
  return {
    ...tools,
    subscribe,
    snapshot: () => state,
    update(base: KeyState, change: Parameters<typeof tools.commit>[2]) {
      if (base !== state) throw new Error("当前键位已更新，请重新预览。");
      try {
        publish(tools.commit(window.localStorage, base, change));
      } catch {
        throw new Error(
          "未保存。请检查浏览器存储或其他窗口的改动，重新核对后再试。",
        );
      }
    },
  };
}
