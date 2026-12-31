import { EditKeyBindings, shortcuts, useKeyState } from "./EditKeyBindings";
import { composing, editNames, commands, displayKey } from "./EditKeys";
import { useRef, useState } from "react";
import { Keyboard, RotateCcw, Check } from "lucide-react";

import {
  workspaceDefaults as defaults,
  validWorkspace as valid,
  fileLimit,
  type KeyState,
  type KeySet,
} from "./KeyTransfer";
type Action = keyof typeof defaults;
type Keys = Record<Action, string>;
const names: Record<Action, string> = {
  main: "模型或视频视图",
  production: "制作中心",
  edit: "工业工程或精剪",
  workshop: "专业工坊",
  handoff: "复核交接",
  desk: "项目台",
  dock: "面板布局菜单",
  detach: "独立窗口 / 归位",
  reset: "恢复面板位置",
};
const actions = Object.keys(defaults) as Action[];
const mac = /Mac|iPad|iPhone/.test(navigator.platform);
const format = (v: string) =>
  v
    .replace("Mod", "Ctrl")
    .replace("Shift", mac ? "⇧" : "Shift")
    .replace("Alt", mac ? "⌥" : "Alt")
    .replaceAll("+", " + ");
function chord(e: KeyboardEvent) {
  if ((e.ctrlKey && e.metaKey) || !/^Digit[0-9]$/.test(e.code)) return "";
  const modifiers = [
    (e.ctrlKey || e.metaKey) && "Mod",
    e.altKey && "Alt",
    e.shiftKey && "Shift",
  ].filter(Boolean);
  return [...modifiers, e.code.replace(/^Digit/, "")].join("+");
}
export function workspaceKey(e: KeyboardEvent) {
  if (
    e.repeat ||
    composing(e) ||
    e.defaultPrevented ||
    (e.target as Element)?.closest?.(
      'input,textarea,select,[contenteditable],[role="textbox"],[role="combobox"]',
    )
  )
    return;
  const pressed = chord(e);
  return actions.find(
    (k) => shortcuts.snapshot().current.workspace[k] === pressed,
  );
}
export function KeyBindings() {
  const current = useKeyState();
  const [draft, setDraft] = useState<{ base: KeyState; keys: Keys } | null>(
      null,
    ),
    [editDirty, setEditDirty] = useState(false),
    [record, pick] = useState<Action | null>(null);
  const [message, say] = useState("");
  const next = draft?.keys ?? current.current.workspace;
  function change(keys: Keys) {
    setDraft({ base: draft?.base ?? current, keys });
  }
  const assign = (k: Action, e: React.KeyboardEvent) => {
    if (record !== k || e.key === "Tab" || composing(e.nativeEvent)) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "Escape") {
      pick(null);
      say("");
      return;
    }
    if (["Meta", "Control", "Alt", "Shift"].includes(e.key) || e.repeat) return;
    const v = chord(e.nativeEvent);
    if (!valid(v)) {
      say("请选择两枚修饰键，加主键盘上的一枚数字键。");
      return;
    }
    const conflict = actions.find((id) => id !== k && next[id] === v);
    if (conflict) {
      say("组合已分配给「" + names[conflict] + "」，请换一个。");
      return;
    }
    change({ ...next, [k]: v });
    pick(null);
    say("已修改，保存后生效。");
  };
  return (
    <section className="bindings">
      <h3>
        <Keyboard /> 自定义工作区键位
      </h3>
      <p>
        点选键位后，同时按下{mac ? " Ctrl、⌥、⇧" : " Ctrl、Alt、Shift"}{" "}
        中的两个键和数字 0–9。Esc 取消。系统可能优先使用部分组合。
      </p>
      {actions.map((k) => (
        <div key={k}>
          <span>{names[k]}</span>
          <button
            type="button"
            aria-label={"设置" + names[k] + "快捷键"}
            aria-pressed={record === k}
            onClick={(e) => {
              e.currentTarget.focus({ preventScroll: true });
              pick(k);
              say("");
            }}
            onBlur={() => pick(null)}
            onKeyDown={(e) => assign(k, e)}
          >
            {record === k ? "等待按键…" : format(next[k])}
          </button>
        </div>
      ))}
      <p role="status">{message}</p>
      {draft && (
        <button
          type="button"
          onClick={() => {
            setDraft(null);
            say("");
          }}
        >
          取消工作区修改
        </button>
      )}
      <div>
        <button
          onClick={() => {
            change({ ...defaults });
            say("已载入默认值，保存后生效。");
          }}
        >
          <RotateCcw />
          重置
        </button>
        <button
          className="primary"
          disabled={!!record || !draft}
          onClick={() => {
            if (!draft) return;
            try {
              if (
                JSON.stringify(draft.base.current.workspace) !==
                JSON.stringify(current.current.workspace)
              )
                throw new Error("stale");
              shortcuts.update(current, {
                kind: "save",
                keys: { ...current.current, workspace: next },
              });
              setDraft(null);
              say("已保存到本机。");
            } catch {
              say("未保存。请检查本机存储和其他窗口的改动。当前修改仍保留。");
            }
          }}
        >
          <Check />
          保存键位
        </button>
      </div>
      <EditKeyBindings onDraft={setEditDirty} />
      <KeyImport dirty={!!draft || editDirty || !!record} />
    </section>
  );
}

function KeyImport({ dirty }: { dirty: boolean }) {
  const current = useKeyState();
  const [preview, show] = useState<{ base: KeyState; keys: KeySet } | null>(
    null,
  );
  const [message, say] = useState("");
  const [busy, read] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  function download() {
    const blob = new Blob([shortcuts.encode(current.current)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "FrameTrace-keys.json";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 30000);
    say("已请求下载当前生效的键位。");
  }
  async function inspect(file: File) {
    read(true);
    show(null);
    try {
      if (file.size > fileLimit)
        throw new Error("请选择 8 KB 以内的 JSON 键位文件。");
      const keys = shortcuts.decode(await file.text());
      if (shortcuts.encode(keys) === shortcuts.encode(current.current)) {
        say("与当前键位一致，无需导入。");
        return;
      }
      show({ base: current, keys });
      say("请核对下方变更，确认前不会应用。");
    } catch (error) {
      say(error instanceof Error ? error.message : "键位文件读取失败。");
    } finally {
      read(false);
    }
  }
  function apply(undo: boolean) {
    if (dirty || busy) return;
    try {
      if (undo) shortcuts.update(current, { kind: "undo" });
      else if (preview)
        shortcuts.update(preview.base, { kind: "import", keys: preview.keys });
      else return;
      show(null);
      say(undo ? "已恢复导入前的键位。" : "已应用工作区和剪辑键位。");
    } catch (error) {
      say(error instanceof Error ? error.message : "未保存键位。");
    }
  }
  const changes = preview
    ? [
        ...actions
          .filter(
            (k) =>
              preview.base.current.workspace[k] !== preview.keys.workspace[k],
          )
          .map((k) => [
            names[k],
            format(preview.base.current.workspace[k]),
            format(preview.keys.workspace[k]),
          ]),
        ...commands
          .filter((k) => preview.base.current.edit[k] !== preview.keys.edit[k])
          .map((k) => [
            editNames[k],
            displayKey(preview.base.current.edit[k]),
            displayKey(preview.keys.edit[k]),
          ]),
      ]
    : [];
  return (
    <details className="editKeys" onKeyDown={(e) => e.stopPropagation()}>
      <summary>迁移快捷键</summary>
      <p>
        仅传递工作区与剪辑键位。可撤回上一次导入，再次保存修改会清除该备份。
      </p>
      <input
        hidden
        type="file"
        ref={picker}
        accept=".json,application/json"
        aria-label="选择键位文件"
        onChange={(e) => {
          const file = e.currentTarget.files?.[0];
          e.currentTarget.value = "";
          if (file) void inspect(file);
        }}
      />
      <div>
        <button type="button" disabled={dirty || busy} onClick={download}>
          导出键位
        </button>
        <button
          type="button"
          disabled={dirty || busy}
          onClick={() => picker.current?.click()}
        >
          导入预览
        </button>
      </div>
      <p role="status" aria-live="polite">
        {dirty
          ? "请先保存或取消两组未保存的修改。"
          : busy
            ? "正在核对文件…"
            : preview && current !== preview.base
              ? "当前键位已变化，请重新导入预览。"
              : message}
      </p>
      {preview && (
        <>
          <strong>待修改 {changes.length} 项</strong>
          {changes.map(([label, before, after]) => (
            <p key={label}>
              {label}
              <br />
              <kbd>{before}</kbd> → <kbd>{after}</kbd>
            </p>
          ))}
          <div>
            <button
              type="button"
              onClick={() => {
                show(null);
                say("已取消导入。");
              }}
            >
              取消导入
            </button>
            <button
              type="button"
              className="primary"
              disabled={dirty || busy || current !== preview.base}
              onClick={() => apply(false)}
            >
              确认应用
            </button>
          </div>
        </>
      )}
      {current.previous && !preview && (
        <button
          type="button"
          disabled={dirty || busy}
          onClick={() => apply(true)}
        >
          恢复导入前键位
        </button>
      )}
    </details>
  );
}
