import { useState, useSyncExternalStore } from "react";
import { keyStore, type KeyState } from "./KeyTransfer";
import {
  commands,
  composing,
  displayKey,
  editNames,
  factoryKeys,
  type KeyMap,
  type Binding,
} from "./EditKeys";

export const shortcuts = keyStore(factoryKeys);
export function useKeyState() {
  return useSyncExternalStore(shortcuts.subscribe, shortcuts.snapshot);
}
export function useEditKeys() {
  return useKeyState().current.edit;
}
export function EditKeyBindings({
  onDraft,
}: { onDraft?: (dirty: boolean) => void } = {}) {
  const current = useKeyState();
  const [draft, change] = useState<{ base: KeyState; keys: KeyMap } | null>(
      null,
    ),
    [waiting, record] = useState<Binding>(),
    [message, say] = useState("");
  const keys = draft?.keys ?? current.current.edit;
  function set(next: KeyMap) {
    change({ base: draft?.base ?? current, keys: next });
    onDraft?.(true);
  }
  function cancel() {
    change(null);
    onDraft?.(false);
    say("");
  }
  return (
    <details className="editKeys" onKeyDown={(e) => e.stopPropagation()}>
      <summary>自定义剪辑键位</summary>
      <p>点击键位后按字母或左右键。Shift 跳镜与跳入出点跟随修改。Esc 取消。</p>
      {commands.map((cmd) => (
        <div key={cmd}>
          <span>{editNames[cmd]}</span>
          <button
            type="button"
            aria-label={"设置" + editNames[cmd] + "键位"}
            aria-pressed={waiting === cmd}
            onClick={(e) => {
              e.currentTarget.focus({ preventScroll: true });
              record(cmd);
              say("");
            }}
            onBlur={() => record(undefined)}
            onKeyDown={(e) => {
              if (
                waiting !== cmd ||
                composing(e.nativeEvent) ||
                e.key === "Tab"
              )
                return;
              e.preventDefault();
              if (e.key === "Escape") {
                record(undefined);
                return;
              }
              if (e.repeat) return;
              const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
              if (
                e.shiftKey ||
                e.altKey ||
                e.metaKey ||
                e.ctrlKey ||
                !/^([a-z]|ArrowLeft|ArrowRight)$/.test(key)
              )
                return say("请按单个字母键或左右键");
              const conflict = commands.find(
                (k) => k !== cmd && keys[k] === key,
              );
              if (conflict)
                return say("已分配给" + editNames[conflict] + "，请换一个键");
              set({ ...keys, [cmd]: key });
              record(undefined);
              say("保存后生效");
            }}
          >
            {waiting === cmd ? "等待按键…" : displayKey(keys[cmd])}
          </button>
        </div>
      ))}
      <p role="status">{message}</p>
      {draft && (
        <button type="button" onClick={cancel}>
          取消剪辑修改
        </button>
      )}
      <div>
        <button
          type="button"
          onClick={() => {
            set(factoryKeys);
            say("已重置，保存后生效");
          }}
        >
          重置剪辑键位
        </button>
        <button
          type="button"
          disabled={!!waiting || !draft}
          onClick={() => {
            if (!draft) return;
            try {
              if (
                JSON.stringify(draft.base.current.edit) !==
                JSON.stringify(current.current.edit)
              )
                throw new Error("stale");
              shortcuts.update(current, {
                kind: "save",
                keys: { ...current.current, edit: keys },
              });
              cancel();
              say("已保存剪辑键位");
            } catch {
              say("未保存。请检查本机存储和其他窗口的改动。当前修改仍保留。");
            }
          }}
        >
          保存剪辑键位
        </button>
      </div>
    </details>
  );
}
