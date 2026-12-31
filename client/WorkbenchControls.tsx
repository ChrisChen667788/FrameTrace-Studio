import { KeyBindings } from "./WorkspaceKeys";
import { useEditKeys } from "./EditKeyBindings";
import { displayKey } from "./EditKeys";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  Columns2,
  Film,
  Command,
  GripVertical,
  MousePointer2,
  Move3d,
  Search,
} from "lucide-react";
import { command } from "./QuickJump";

// One help layer across the workbench, including top-layer dialogs and fullscreen.
export function ToolHints() {
  const [tip, setTip] = useState<{
    node: HTMLElement;
    text: string;
    host: Element;
  } | null>(null);
  const popup = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let current: HTMLElement | null = null,
      timer = 0,
      closeTimer = 0,
      native = "";
    const remove = () => {
      clearTimeout(closeTimer);
      closeTimer = 0;
      clearTimeout(timer);
      if (current && native && !current.hasAttribute("title"))
        current.setAttribute("title", native);
      current = null;
      native = "";
      setTip(null);
    };
    const show = (event: Event) => {
      if (event instanceof PointerEvent && event.pointerType === "touch")
        return;
      const target = event.target;
      if (!(target instanceof Element)) return;
      if (popup.current?.contains(target)) {
        clearTimeout(closeTimer);
        closeTimer = 0;
        return;
      }
      const node = target.closest<HTMLElement>("button,a,[data-tip]");
      if (node && node === current) {
        clearTimeout(closeTimer);
        closeTimer = 0;
        return;
      }
      if (!node) {
        if (current && !closeTimer) closeTimer = window.setTimeout(remove, 140);
        return;
      }
      remove();
      const keyboard = event.type === "focusin";
      if (
        keyboard &&
        (!node.matches(":focus-visible") ||
          node.matches("dialog button[aria-label=关闭]"))
      )
        return;
      const title = node.getAttribute("title") || "";
      const text =
        node.dataset.tip ||
        title ||
        (!node.textContent?.trim() && node.getAttribute("aria-label")) ||
        "";
      if (
        !text ||
        text === node.textContent?.trim() ||
        text.length > 120 ||
        node.matches(".prodTask,.tl8-clip")
      )
        return;
      current = node;
      native = title;
      if (
        title &&
        (node.hasAttribute("aria-label") || node.textContent?.trim())
      )
        node.removeAttribute("title");
      timer = window.setTimeout(
        () => {
          if (
            !node.isConnected ||
            !(node.matches(":hover") || node.matches(":focus-visible"))
          )
            return remove();
          const host =
            node.closest("dialog[open]") ||
            document.fullscreenElement ||
            document.body;
          setTip({ node, text, host });
        },
        keyboard ? 300 : 480,
      );
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && popup.current) {
        remove();
      } else if (e.key !== "Shift") remove();
    };
    const leave = (e: PointerEvent) => {
      if (!e.relatedTarget) remove();
    };
    document.addEventListener("pointerover", show, true);
    document.addEventListener("pointerout", leave, true);
    document.addEventListener("focusin", show, true);
    document.addEventListener("focusout", remove, true);
    document.addEventListener("pointerdown", remove, true);
    document.addEventListener("keydown", key, true);
    document.addEventListener("scroll", remove, true);
    window.addEventListener("blur", remove);
    window.addEventListener("resize", remove);
    return () => {
      document.removeEventListener("pointerover", show, true);
      document.removeEventListener("pointerout", leave, true);
      document.removeEventListener("focusin", show, true);
      document.removeEventListener("focusout", remove, true);
      document.removeEventListener("pointerdown", remove, true);
      document.removeEventListener("keydown", key, true);
      document.removeEventListener("scroll", remove, true);
      window.removeEventListener("blur", remove);
      window.removeEventListener("resize", remove);
      clearTimeout(timer);
      clearTimeout(closeTimer);
    };
  }, []);
  useEffect(() => {
    const layer = popup.current;
    if (!tip || !layer) return;
    const r = tip.node.getBoundingClientRect(),
      pad = 8;
    const left = Math.max(
      pad,
      Math.min(
        innerWidth - pad - layer.offsetWidth,
        r.left + r.width / 2 - layer.offsetWidth / 2,
      ),
    );
    const top =
      r.bottom + layer.offsetHeight + 18 > innerHeight
        ? r.top - layer.offsetHeight - 8
        : r.bottom + 8;
    Object.assign(layer.style, {
      left: left + "px",
      top: Math.max(pad, top) + "px",
      visibility: "visible",
    });
  }, [tip]);
  return tip
    ? createPortal(
        <div ref={popup} role="tooltip" className="ftHint">
          {tip.text}
        </div>,
        tip.host,
      )
    : null;
}

export function Shortcuts() {
  const edit = useEditKeys();
  const marks = [edit.i, edit.o].map(displayKey).join(" / ");
  const groups = [
    [
      Command,
      "全局",
      [
        ["快速前往", command, "⇧", "K"],
        ["镜证助手", command, "K"],
        ["保存草稿为修订", command, "S"],
        ["撤销 / 重做", command, "Z / ⇧ Z"],
        ["快捷键一览", "?"],
      ],
    ],
    [
      Search,
      "制作中心",
      [
        ["查找工具", "/"],
        ["选择并打开", "↑ ↓", "Enter"],
        ["收藏当前检索项", "Alt", "Enter"],
        ["清空检索或退出", "Esc"],
      ],
    ],
    [
      Move3d,
      "三维画布",
      [
        ["旋转视角", "← ↑ ↓ →"],
        ["缩放", "+", "−"],
        ["从正轴观察", "X", "Y", "Z"],
        ["从负轴观察", "Shift", "X / Y / Z"],
        ["复位视角", "Home"],
        ["切换标注", "D"],
        ["恢复已存机位", "R"],
      ],
    ],
    [
      Columns2,
      "面板分隔线",
      [
        ["调整宽度", "← →"],
        ["小幅调整", "⇧", "← →"],
        ["最窄 / 最宽", "Home", "End"],
        ["恢复默认比例", "Enter"],
      ],
    ],
    [
      Film,
      "四轨时间线",
      [
        ["上一帧 / 下一帧", displayKey(edit.ArrowLeft), displayKey(edit.ArrowRight)],
        ["反向 / 暂停 / 正向", [edit.j, edit.k, edit.l].map(displayKey).join(" ")],
        ["设入点 / 出点", marks],
        ["跳到标记", "⇧", marks],
        ["区间循环", "⇧", "空格"],
        ["清除选区", "Alt", "X"],
        ["适配选区 / 全片", displayKey(edit.z) + " / 0"],
        ["拆镜", displayKey(edit.s)],
      ],
    ],
  ] as const;
  return (
    <div className="keysHelp">
      <p>
        <MousePointer2 /> 用 Tab 聚焦控件，再使用所在区域的快捷键。
      </p>
      {groups.map(([Icon, name, actions]) => (
        <div key={name}>
          <h3>
            <Icon />
            {name}
          </h3>
          {actions.map(([label, ...keys]) => (
            <div key={label}>
              <span>{label}</span>
              {keys.map((k) => (
                <kbd key={k}>{k}</kbd>
              ))}
            </div>
          ))}
        </div>
      ))}
      <KeyBindings />
    </div>
  );
}

export function SplitHandle({ kind }: { kind: "cad" | "film" }) {
  const name = "ft.width." + kind,
    handle = useRef<HTMLDivElement>(null);
  const [span, measure] = useState(0),
    [width, set] = useState(0);
  const start = useRef<{ x: number; w: number } | null>(null);
  const direction = () =>
    handle.current?.parentElement?.querySelector('[data-position="left"]')
      ? -1
      : 1;
  const min = 344,
    max = Math.max(min, Math.min(620, span - 456));
  const clamp = (n: number) => Math.round(Math.min(max, Math.max(min, n)));
  const current = clamp(width || Math.max(350, Math.min(485, span * 0.34)));
  useEffect(() => {
    const panel = handle.current!.parentElement!;
    const observer = new ResizeObserver(() => measure(panel.clientWidth));
    observer.observe(panel);
    measure(panel.clientWidth);
    try {
      set(Number(localStorage.getItem(name)) || 0);
    } catch {
      set(0);
    }
    return () => observer.disconnect();
  }, [name]);
  useEffect(() => {
    const panel = handle.current!.parentElement!;
    panel.style.setProperty("--toolWidth", current + "px");
    return () => {
      panel.style.removeProperty("--toolWidth");
    };
  }, [current]);
  const remember = (n: number) => {
    set(n);
    try {
      if (n) localStorage.setItem(name, String(n));
      else localStorage.removeItem(name);
    } catch {
      /* session only */
    }
  };
  return (
    <div
      ref={handle}
      className="studioSplit"
      role="separator"
      tabIndex={0}
      aria-label="制作面板宽度"
      aria-orientation="vertical"
      aria-controls="productionTools"
      aria-valuenow={current}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuetext={current + " 像素"}
      data-tip="拖动调整面板 · 双击复原"
      onKeyDown={(e) => {
        if (e.metaKey || e.ctrlKey || e.altKey) return;
        const step = (e.shiftKey ? 2 : 16) * direction();
        const value = (
          {
            ArrowLeft: clamp(current + step),
            ArrowRight: clamp(current - step),
            Home: min,
            End: max,
            Enter: 0,
          } as Record<string, number>
        )[e.key];
        if (value === undefined) return;
        e.preventDefault();
        e.stopPropagation();
        remember(value);
      }}
      onDoubleClick={() => remember(0)}
      onPointerDown={(e) => {
        if (e.button !== 0 || !e.isPrimary) return;
        start.current = { x: e.clientX, w: current };
        e.currentTarget.setPointerCapture(e.pointerId);
        e.currentTarget.dataset.dragging = "true";
      }}
      onPointerMove={(e) => {
        if (!start.current || !e.currentTarget.hasPointerCapture(e.pointerId))
          return;
        set(
          clamp(start.current.w + direction() * (start.current.x - e.clientX)),
        );
      }}
      onPointerUp={(e) => {
        if (start.current && e.currentTarget.hasPointerCapture(e.pointerId)) {
          if (e.clientX !== start.current.x)
            remember(
              clamp(
                start.current.w + direction() * (start.current.x - e.clientX),
              ),
            );
          start.current = null;
          e.currentTarget.releasePointerCapture(e.pointerId);
        }
      }}
      onLostPointerCapture={(e) => {
        if (start.current) set(start.current.w);
        start.current = null;
        delete e.currentTarget.dataset.dragging;
      }}
    >
      <GripVertical />
    </div>
  );
}
