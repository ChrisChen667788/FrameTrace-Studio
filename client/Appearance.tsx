import { useLayoutEffect, useState } from "react";
import { Contrast, Rows3, Orbit, RotateCcw, Check } from "lucide-react";

const settings = [
  {
    id: "contrast",
    title: "界面对比度",
    detail: "增强文字、图标与边框的辨识度，保留画面原色。",
    icon: Contrast,
    options: ["标准", "增强"],
  },
  {
    id: "spacing",
    title: "导航间距",
    detail: "紧凑模式可显示更多项目，触屏保留较大点击区。",
    icon: Rows3,
    options: ["标准", "紧凑"],
  },
  {
    id: "motion",
    title: "界面动效",
    detail: "减少界面过渡，保留影片播放和主动运镜。",
    icon: Orbit,
    options: ["跟随系统", "减少"],
  },
] as const;

type Setting = (typeof settings)[number]["id"];
type Pref = Record<Setting, boolean>;
const defaults: Pref = { contrast: false, spacing: false, motion: false };
const storageKey = "ft.interface.v1";
function read(): Pref {
  try {
    const raw = JSON.parse(localStorage.getItem(storageKey) || "{}");
    return {
      contrast: raw.contrast === true,
      spacing: raw.spacing === true,
      motion: raw.motion === true,
    };
  } catch {
    return defaults;
  }
}

const attrs = ["data-ft-contrast", "data-ft-spacing", "data-ft-motion"];
export function mirrorAppearance(target: Document) {
  const source = document.documentElement;
  const copy = () =>
    attrs.forEach((name) =>
      target.documentElement.toggleAttribute(name, source.hasAttribute(name)),
    );
  const observer = new MutationObserver(copy);
  observer.observe(source, { attributes: true, attributeFilter: attrs });
  copy();
  return () => observer.disconnect();
}

export function useAppearance() {
  const [value, set] = useState<Pref>(read);
  const [local, saved] = useState(true);
  useLayoutEffect(() => {
    const sync = (event: StorageEvent) => {
      if (event.key === storageKey || event.key === null) set(read());
    };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);
  useLayoutEffect(() => {
    for (const { id } of settings)
      document.documentElement.toggleAttribute("data-ft-" + id, value[id]);
  }, [value]);
  function update(next: Pref) {
    set(next);
    try {
      localStorage.setItem(storageKey, JSON.stringify(next));
      saved(true);
    } catch {
      saved(false);
    }
  }
  return { value, update, local };
}

export function Appearance({
  value,
  update,
  local,
}: ReturnType<typeof useAppearance>) {
  return (
    <div className="displayPrefs">
      {settings.map(({ id, title, detail, icon: Icon, options }) => (
        <div key={id} className="prefRow">
          <div>
            <Icon />
            <strong id={"pref-" + id}>{title}</strong>
          </div>
          <div
            className="prefSegments"
            role="group"
            aria-labelledby={"pref-" + id}
          >
            {options.map((option, i) => (
              <button
                key={option}
                type="button"
                aria-pressed={value[id] === !!i}
                onClick={() => update({ ...value, [id]: !!i })}
              >
                {value[id] === !!i && <Check />}
                {option}
              </button>
            ))}
          </div>
          <p>{detail}</p>
        </div>
      ))}
      <div className="prefFoot">
        <small role="status">
          {local
            ? "更改立即生效，仅保存在此浏览器。"
            : "存储不可用，本次更改仅在此窗口生效。"}
        </small>
        <button onClick={() => update(defaults)}>
          <RotateCcw />
          恢复默认
        </button>
      </div>
    </div>
  );
}
