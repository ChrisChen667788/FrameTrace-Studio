import { useState } from "react";
import { Keyboard, RotateCcw, Check } from "lucide-react";

const defaults = {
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
const storage = "ft.workspace.keys.1";
const mac = /Mac|iPad|iPhone/.test(navigator.platform);
const format = (v: string) =>
  v
    .replace("Mod", "Ctrl")
    .replace("Shift", mac ? "⇧" : "Shift")
    .replace("Alt", mac ? "⌥" : "Alt")
    .replaceAll("+", " + ");
const valid = (v: unknown): v is string =>
  typeof v === "string" && /^(Mod\+Shift|Alt\+Shift|Mod\+Alt)\+[0-9]$/.test(v);
function load() {
  try {
    const data = JSON.parse(localStorage.getItem(storage) || "null");
    if (
      actions.every((k) => valid(data?.[k])) &&
      new Set(actions.map((k) => data[k])).size === actions.length
    )
      return data as Keys;
  } catch {
    /* use defaults */
  }
  return { ...defaults };
}
let active = load();
window.addEventListener("storage", (e) => {
  if (e.key === storage) active = load();
});
function chord(e: KeyboardEvent) {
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
    e.isComposing ||
    e.defaultPrevented ||
    e.getModifierState("AltGraph") ||
    (e.target as Element)?.closest?.(
      "input,textarea,select,[contenteditable=true]",
    )
  )
    return;
  const pressed = chord(e);
  return actions.find((k) => active[k] === pressed);
}
export function KeyBindings() {
  const [next, change] = useState<Keys>(active),
    [record, pick] = useState<Action | null>(null);
  const [message, say] = useState("");
  const assign = (k: Action, e: React.KeyboardEvent) => {
    if (record !== k || e.key === "Tab") return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "Escape") {
      pick(null);
      say("");
      return;
    }
    if (
      ["Meta", "Control", "Alt", "Shift"].includes(e.key) ||
      e.repeat ||
      e.nativeEvent.isComposing
    )
      return;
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
            onClick={() => {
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
          disabled={!!record}
          onClick={() => {
            active = { ...next };
            try {
              localStorage.setItem(storage, JSON.stringify(active));
              say("已保存到本机。");
            } catch {
              say("此浏览器仅在本页保留键位。");
            }
          }}
        >
          <Check />
          保存键位
        </button>
      </div>
    </section>
  );
}
