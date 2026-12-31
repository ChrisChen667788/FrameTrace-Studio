import { composing, protectComposition } from "./EditKeys";
import { PanelProvider, usePanelGroups, trackFocus } from "./PanelGroups";
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type PointerEvent as ReactPointer,
} from "react";
import { createPortal, flushSync } from "react-dom";
import {
  AppWindow,
  ArrowDownRight,
  Check,
  Dock as DockIcon,
  GripHorizontal,
  Maximize2,
  MonitorUp,
  PanelLeft,
  PanelRight,
  RotateCcw,
  X,
} from "lucide-react";
import { workspaceKey } from "./WorkspaceKeys";
import "./dock.css";
import { mirrorAppearance } from "./Appearance";

import { visibleOnScreen, type ScreenArea as Monitor } from "./PanelLayout";
type ExtendedWindow = Window & {
  getScreenDetails?: () => Promise<
    EventTarget & {
      screens: Monitor[];
      currentScreen: Monitor;
    }
  >;
};

// Screen discovery is opt-in and limited to this open window. Negative
// coordinates are legitimate when the other display is on the left or above.
function screenButton(
  win: ExtendedWindow,
  cap: HTMLElement,
  label: HTMLElement,
  recover: () => void,
) {
  const button = win.document.createElement("button");
  const base = label.textContent;
  button.type = "button";
  button.textContent = "移至下一屏";
  button.title = "按显示器顺序移动窗口，首次使用时浏览器可能询问屏幕权限";
  label.setAttribute("role", "status");
  let detach: (() => void) | undefined;
  let disposed = false;
  const refresh = () => {
    button.hidden =
      !win.getScreenDetails ||
      !(win.screen as Screen & { isExtended?: boolean }).isExtended;
  };
  // screen.change is available without detailed screen coordinates in some
  // browsers. Observe a transition, never interpret initial denial as loss.
  const screen = win.screen as Screen &
    Partial<EventTarget> & { isExtended?: boolean };
  const main = window.screen as Screen &
    Partial<EventTarget> & { isExtended?: boolean };
  let extended = screen.isExtended;
  const changedScreen = () => {
    if (disposed || win.closed) return;
    const wasExtended = extended;
    extended = screen.isExtended;
    if (wasExtended && extended === false) recover();
    else refresh();
  };
  refresh();
  screen.addEventListener?.("change", changedScreen);
  const mainChanged = () => {
    if (disposed || win.closed) return;
    if (extended && main.isExtended === false) recover();
    else changedScreen();
  };
  main.addEventListener?.("change", mainChanged);
  win.addEventListener("focus", changedScreen);
  button.onclick = async () => {
    const hint = () => {
      label.textContent = "请手动拖动窗口";
    };
    button.disabled = true;
    try {
      const info = await win.getScreenDetails!();
      if (win.closed || disposed) return;
      detach?.();
      const changed = () => {
        if (disposed || win.closed) return;
        if (!visibleOnScreen(info.screens, win) || info.screens.length <= 1)
          recover();
        else refresh();
      };
      info.addEventListener?.("screenschange", changed);
      detach = () => info.removeEventListener?.("screenschange", changed);
      const i = info.screens.indexOf(info.currentScreen);
      if (i < 0 || info.screens.length < 2) {
        hint();
        return;
      }
      const next = info.screens[(i + 1) % info.screens.length];
      const width = Math.min(next.availWidth, Math.max(370, win.outerWidth));
      const height = Math.min(next.availHeight, Math.max(440, win.outerHeight));
      win.moveTo(
        next.availLeft + Math.floor((next.availWidth - width) / 2),
        next.availTop + Math.floor((next.availHeight - height) / 2),
      );
      if (width !== win.outerWidth || height !== win.outerHeight)
        win.resizeTo(width, height);
      win.setTimeout(() => {
        if (info.currentScreen !== next) hint();
        else label.textContent = base;
      }, 600);
    } catch {
      hint();
    } finally {
      button.disabled = false;
      if (!win.closed)
        win.setTimeout(() => {
          label.textContent = base;
        }, 3600);
    }
  };
  cap.append(button);
  return () => {
    disposed = true;
    main.removeEventListener?.("change", mainChanged);
    detach?.();
    screen.removeEventListener?.("change", changedScreen);
    win.removeEventListener("focus", changedScreen);
  };
}

const choices = [
  ["right", "靠右停放", PanelRight],
  ["left", "靠左停放", PanelLeft],
  ["float", "浮动面板", AppWindow],
  ["window", "移至独立窗口", MonitorUp],
] as const;
type Place = (typeof choices)[number][0];
type Rect = { x: number; y: number; w: number; h: number };
function fit(r: Rect): Rect {
  const w = Math.min(innerWidth - 16, Math.max(348, r.w)),
    h = Math.min(innerHeight - 16, Math.max(310, r.h));
  return {
    x: Math.min(innerWidth - w - 8, Math.max(8, r.x)),
    y: Math.min(innerHeight - h - 8, Math.max(8, r.y)),
    w,
    h,
  };
}
function initial() {
  return fit({ x: innerWidth - 500, y: 94, w: 426, h: innerHeight - 158 });
}
function prefs(key: string) {
  let place: Place = "right",
    rect = initial();
  try {
    const p = JSON.parse(localStorage.getItem(key) || "{}");
    if (p.place === "left" || p.place === "float") place = p.place;
    if (["x", "y", "w", "h"].every((k) => Number.isFinite(p.rect?.[k])))
      rect = fit(p.rect);
  } catch {
    /* invalid layouts use the safe dock */
  }
  return { place, rect };
}
function copyStyles(doc: Document) {
  const tags = new Map<Element, HTMLElement>();
  function sync() {
    const current = new Set(
      document.head.querySelectorAll("style,link[rel=stylesheet]"),
    );
    for (const [node, copy] of tags)
      if (!current.has(node)) {
        copy.remove();
        tags.delete(node);
      }
    for (const n of current) {
      if (tags.has(n)) {
        if (n.tagName === "STYLE") tags.get(n)!.textContent = n.textContent;
        continue;
      }
      // about:blank popup documents can reject cross-document stylesheet
      // requests. Reuse loaded same-origin CSS rules, with an absolute link
      // fallback for styles still in flight.
      let copy = n.cloneNode(true) as HTMLElement;
      if (n instanceof HTMLLinkElement) {
        copy.setAttribute("href", n.href);
        try {
          if (n.sheet) {
            const text = Array.from(
              n.sheet.cssRules,
              (rule) => rule.cssText,
            ).join("\n");
            const style = doc.createElement("style");
            style.textContent = text;
            copy = style;
          }
        } catch {
          /* unreadable sheets retain the original link */
        }
      }
      doc.head.appendChild(copy);
      tags.set(n, copy);
    }
  }
  sync();
  const watch = new MutationObserver(sync);
  watch.observe(document.head, {
    childList: true,
    subtree: true,
    characterData: true,
  });
  return () => watch.disconnect();
}

// A stable portal host moves with the real inputs. React keeps the same form and
// listeners, even when the destination is another same-origin document.
export function DockSurface({
  name,
  title,
  active = true,
  scope,
  before,
  groupClass,
  children,
  restore,
}: {
  name: "production" | "inspector" | "shot" | "workspace";
  before?: ReactNode;
  groupClass?: string;
  title: string;
  active?: boolean;
  scope: string;
  children: ReactNode;
  restore?: () => void;
}) {
  const key = "ft.dock." + name + "." + scope;
  const [state, set] = useState(() => prefs(key));
  const [mount] = useState(() => {
    const el = document.createElement("div");
    el.className = "dockMount";
    return el;
  });
  const home = useRef<HTMLDivElement>(null),
    popup = useRef<Window | null>(null);
  const [target, slot] = useState<HTMLElement | null>(null);
  const [wide, size] = useState(() => innerWidth > 800);
  const [menu, toggle] = useState(false),
    [notice, note] = useState("");
  const [hover, hint] = useState<"left" | "right" | null>(null);
  const launcher = useRef<HTMLButtonElement>(null),
    list = useRef<HTMLDivElement>(null);
  const drag = useRef<{
    x: number;
    y: number;
    rect: Rect;
    resize: boolean;
  } | null>(null);
  const live = active && wide;
  const panelsOnly = name === "workspace";
  const panelKind = {
    workspace: groupClass || "",
    production: "prod",
    inspector: "inspector",
    shot: "ft6-edit ft6-inspect",
  }[name];
  const groups = usePanelGroups(
    key + ".groups",
    live,
    panelKind,
    screenButton,
    copyStyles,
    note,
  );
  const focus = useRef<ReturnType<typeof trackFocus> | null>(null);
  useLayoutEffect(() => {
    const f = trackFocus(mount);
    focus.current = f;
    return f.dispose;
  }, [mount]);
  const place = live ? state.place : "right";
  const put = (pos: Place, rect = state.rect) => {
    if (pos !== place) {
      const back = focus.current?.snapshot();
      if (back) requestAnimationFrame(back);
    }
    const next = { place: pos, rect: fit(rect) };
    set(next);
    try {
      localStorage.setItem(
        key,
        JSON.stringify({ ...next, place: pos === "window" ? "right" : pos }),
      );
    } catch {
      note("此浏览器仅临时保留布局");
    }
  };
  const dock = (pos: Place) => {
    toggle(false);
    note("");
    restore?.();
    if (pos === "window") {
      if (popup.current && !popup.current.closed) {
        popup.current.focus();
        return;
      }
      let win: Window | null = null;
      try {
        win = window.open(
          "",
          "_blank",
          "popup=yes,width=494,height=798,resizable=yes,scrollbars=yes",
        );
      } catch {
        /* popup permission denied */
      }
      if (!win || win.closed) {
        put("float");
        note("浏览器拦截了新窗口，已改用浮动面板");
        return;
      }
      popup.current = win;
    }
    put(pos);
    if (pos !== "window") launcher.current?.focus();
  };
  useLayoutEffect(() => {
    slot(document.getElementById("dockTarget"));
    set(prefs(key));
  }, [key]);
  useEffect(() => {
    const change = () => {
      size(innerWidth > 800);
      set((s) => ({ ...s, rect: fit(s.rect) }));
    };
    window.addEventListener("resize", change);
    return () => window.removeEventListener("resize", change);
  }, []);
  useLayoutEffect(() => {
    if (!live) {
      toggle(false);
      if (state.place === "window") set((s) => ({ ...s, place: "right" }));
    }
  }, [live, state.place]);
  useEffect(() => {
    if (!notice) return;
    const id = setTimeout(() => note(""), 3500);
    return () => clearTimeout(id);
  }, [notice]);
  useLayoutEffect(() => {
    if (panelsOnly) return;
    const box = home.current!;
    const win = popup.current;
    if (place !== "window" || !win || win.closed) {
      box.appendChild(mount);
      if (place === "float" && typeof box.showPopover === "function") {
        box.setAttribute("popover", "manual");
        box.showPopover();
        return () => {
          if (box.matches(":popover-open")) box.hidePopover();
          box.removeAttribute("popover");
        };
      }
      if (place === "window") set((s) => ({ ...s, place: "right" }));
      return;
    }
    const doc = win.document;
    doc.documentElement.lang = "zh-CN";
    const syncTitle = () => {
      const t =
        doc.querySelector("title") ||
        doc.head.appendChild(doc.createElement("title"));
      t.textContent = title + " · 镜证";
    };
    syncTitle();
    win.addEventListener("load", syncTitle, { once: true });
    const stop = copyStyles(doc);
    const stopTyping = protectComposition(win);
    const stopAppearance = mirrorAppearance(doc);
    doc.body.className = "ftAuxBody";
    const outer = doc.createElement("div");
    outer.className = "shell dockSatellite";
    const content = doc.createElement("div");
    content.className =
      "dockAuxContent " +
      { production: "prod", inspector: "inspectorHost", shot: "ft6-edit" }[
        name
      ];
    content.dataset.density =
      box.closest<HTMLElement>(".prod")?.dataset.density || "标准";
    const cap = doc.createElement("div");
    cap.className = "dockBar";
    const label = doc.createElement("strong");
    label.textContent = title;
    const done = doc.createElement("button");
    done.textContent = "返回主窗口";
    done.type = "button";
    done.className = "dockReturn";
    cap.append(label);
    const stopScreen = screenButton(win, cap, label, () => done.click());
    cap.append(done);
    outer.append(cap, content);
    doc.body.append(outer);
    content.appendChild(mount);
    let recovered = false;
    const close = () => {
      if (recovered) return;
      recovered = true;
      const back = focus.current?.snapshot();
      box.appendChild(mount);
      if (back) requestAnimationFrame(back);
      set((s) => ({ ...s, place: "right" }));
    };
    done.onclick = () => {
      close();
      window.focus();
      launcher.current?.focus();
    };
    const keydown = (e: KeyboardEvent) => {
      if (
        composing(e) ||
        e.defaultPrevented ||
        doc.querySelector("dialog[open]")
      )
        return;
      if (
        (e.key === "Escape" || workspaceKey(e) === "detach") &&
        !/INPUT|TEXTAREA|SELECT/.test(doc.activeElement?.tagName || "")
      ) {
        e.preventDefault();
        done.click();
      }
      if (
        e.key === "/" &&
        name === "production" &&
        !/INPUT|TEXTAREA|SELECT/.test(doc.activeElement?.tagName || "")
      ) {
        e.preventDefault();
        doc.querySelector<HTMLInputElement>(".prodFind input")?.focus();
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        done.click();
        window.dispatchEvent(
          new KeyboardEvent("keydown", {
            key: "s",
            ctrlKey: true,
            cancelable: true,
          }),
        );
      }
    };
    const end = () => {
      if (!win.closed) win.close();
    };
    win.addEventListener("pagehide", close);
    done.focus();
    win.addEventListener("keydown", keydown);
    window.addEventListener("pagehide", end);
    const poll = setInterval(() => {
      if (win.closed) close();
    }, 500);
    return () => {
      clearInterval(poll);
      stopAppearance();
      stop();
      window.removeEventListener("pagehide", end);
      try {
        stopScreen();
        stopTyping();
        if (!win.closed) {
          win.removeEventListener("load", syncTitle);
          win.removeEventListener("pagehide", close);
          win.removeEventListener("keydown", keydown);
        }
      } catch {
        /* navigated */
      }
      box.appendChild(mount);
      popup.current = null;
      end();
    };
  }, [place, mount, name, title, panelsOnly]);
  useLayoutEffect(() => {
    if (!live) return;
    const shortcut = (e: Event) => {
      const next = (e as CustomEvent).detail;
      if (next === "reset") {
        groups.reset();
        put("right", initial());
        restore?.();
        toggle(false);
      } else if (next === "dock") flushSync(() => toggle((v) => !v));
      else if (next === "detach") {
        if (panelsOnly) groups.detach();
        else dock(place === "window" ? "right" : "window");
      }
    };
    window.addEventListener("ft-layout", shortcut);
    return () => window.removeEventListener("ft-layout", shortcut);
  });
  useLayoutEffect(() => {
    if (!menu || !list.current || !launcher.current) return;
    const rect = launcher.current.getBoundingClientRect(),
      el = list.current;
    if (typeof el.showPopover === "function") {
      el.setAttribute("popover", "manual");
      el.showPopover();
    }
    el.style.left =
      Math.max(
        8,
        Math.min(innerWidth - el.offsetWidth - 8, rect.right - el.offsetWidth),
      ) + "px";
    el.style.top = rect.bottom + 7 + "px";
    el.querySelector<HTMLElement>(
      "[aria-pressed=true], summary, .dockReset",
    )?.focus();
    function away(e: Event) {
      const node = e.target as Node;
      if (!el.contains(node) && !launcher.current?.contains(node))
        toggle(false);
    }
    document.addEventListener("pointerdown", away, true);
    document.addEventListener("focusin", away, true);
    return () => {
      document.removeEventListener("pointerdown", away, true);
      document.removeEventListener("focusin", away, true);
    };
  }, [menu]);
  function start(e: ReactPointer<HTMLElement>, resize: boolean) {
    if (e.button !== 0 || !e.isPrimary) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { x: e.clientX, y: e.clientY, rect: state.rect, resize };
  }
  function dragged(e: ReactPointer<HTMLElement>) {
    const d = drag.current!;
    const dx = e.clientX - d.x,
      dy = e.clientY - d.y,
      r = d.rect;
    const rect = fit(
      d.resize
        ? {
            ...r,
            w: Math.min(innerWidth - r.x - 8, r.w + dx),
            h: Math.min(innerHeight - r.y - 8, r.h + dy),
          }
        : { ...r, x: r.x + dx, y: r.y + dy },
    );
    const edge: "left" | "right" | null = d.resize
      ? null
      : e.clientX < 56
        ? "left"
        : e.clientX > innerWidth - 56
          ? "right"
          : null;
    return { rect, edge };
  }
  function move(e: ReactPointer<HTMLElement>) {
    if (!drag.current || !e.currentTarget.hasPointerCapture(e.pointerId))
      return;
    const { rect, edge } = dragged(e);
    hint(edge);
    set((s) => ({ ...s, rect }));
  }
  function finish(e: ReactPointer<HTMLElement>) {
    if (!drag.current) return;
    const { rect, edge } = dragged(e);
    if (e.type === "pointercancel") put("float", drag.current.rect);
    else put(edge || "float", rect);
    drag.current = null;
    hint(null);
  }
  const r = state.rect;
  return (
    <>
      {live &&
        (!panelsOnly || groups.controls) &&
        target &&
        createPortal(
          <>
            <button
              ref={launcher}
              className="dockLauncher"
              aria-label={title + "布局"}
              aria-expanded={menu}
              data-tip={title + "布局"}
              onClick={() => toggle(!menu)}
            >
              {place === "window" ? (
                <MonitorUp />
              ) : place === "float" ? (
                <AppWindow />
              ) : (
                <DockIcon />
              )}
            </button>
            {menu && (
              <div
                ref={list}
                className="dockPicker"
                role="group"
                aria-label="调整面板"
                onKeyDown={(e) => {
                  if (e.key === "Escape") {
                    e.preventDefault();
                    e.stopPropagation();
                    toggle(false);
                    launcher.current?.focus();
                  }
                  if ((e.target as HTMLElement).closest(".groupConfig")) return;
                  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                    e.preventDefault();
                    const btn = Array.from(
                      e.currentTarget.querySelectorAll<HTMLButtonElement>(":scope > button"),
                    );
                    btn[
                      (btn.indexOf(e.target as HTMLButtonElement) +
                        (e.key === "ArrowUp" ? -1 : 1) +
                        btn.length) %
                        btn.length
                    ].focus();
                  }
                }}
              >
                <strong>{title}</strong>
                {!panelsOnly &&
                  choices.map(([k, label, Icon]) => (
                    <button
                      aria-pressed={place === k}
                      key={k}
                      onClick={() => dock(k)}
                    >
                      <Icon />
                      {label}
                      {k === place && <Check />}
                    </button>
                  ))}
                {groups.controls}
                <button
                  className="dockReset"
                  onClick={() => {
                    toggle(false);
                    restore?.();
                    groups.reset();
                    put("right", initial());
                    launcher.current?.focus();
                  }}
                >
                  <RotateCcw />
                  恢复默认位置
                </button>
                <small>
                  可将独立窗口拖到其他显示器。关闭窗口后面板自动归位。
                </small>
              </div>
            )}
            {notice && (
              <span role="status" className="dockNotice">
                {notice}
              </span>
            )}
          </>,
          target,
        )}
      {hover && (
        <div className="dockPreview" data-zone={hover}>
          <span>松开停靠</span>
        </div>
      )}
      {before && (
        <PanelProvider value={groups.register}>{before}</PanelProvider>
      )}
      {panelsOnly ? (
        <PanelProvider value={groups.register}>{children}</PanelProvider>
      ) : (
        <>
          <div
            className="dockSlot"
            data-slot={name}
            data-position={place}
            ref={home}
            style={
              place === "float"
                ? { width: r.w, height: r.h, left: r.x, top: r.y }
                : undefined
            }
          >
            {place === "float" && (
              <div className="dockBar">
                <button
                  className="dockGrip"
                  aria-label={"移动" + title}
                  title="拖到左右边缘停靠，方向键移动，Shift 加方向键调整大小"
                  onPointerDown={(e) => start(e, false)}
                  onPointerMove={move}
                  onPointerUp={finish}
                  onPointerCancel={finish}
                  onDoubleClick={() => dock("right")}
                  onKeyDown={(e) => {
                    if (!e.key.startsWith("Arrow")) return;
                    e.preventDefault();
                    e.stopPropagation();
                    const dx =
                        e.key === "ArrowRight"
                          ? 16
                          : e.key === "ArrowLeft"
                            ? -16
                            : 0,
                      dy =
                        e.key === "ArrowDown"
                          ? 16
                          : e.key === "ArrowUp"
                            ? -16
                            : 0;
                    put(
                      "float",
                      e.shiftKey
                        ? { ...r, w: r.w + dx, h: r.h + dy }
                        : { ...r, x: r.x + dx, y: r.y + dy },
                    );
                  }}
                >
                  <GripHorizontal />
                  {title}
                </button>
                <button
                  aria-label="独立窗口打开"
                  onClick={() => dock("window")}
                >
                  <Maximize2 />
                </button>
                <button aria-label="放回右侧" onClick={() => dock("right")}>
                  <X />
                </button>
              </div>
            )}
            {place === "float" && (
              <span
                className="dockResize"
                aria-hidden="true"
                onPointerDown={(e) => start(e, true)}
                onPointerMove={move}
                onPointerUp={finish}
                onPointerCancel={finish}
              >
                <ArrowDownRight />
              </span>
            )}
          </div>
          {createPortal(
            <PanelProvider value={groups.register}>{children}</PanelProvider>,
            mount,
          )}
        </>
      )}
      {panelsOnly && groups.allMoved && (
        <button className="returnPanels" onClick={groups.returnPage}>
          <RotateCcw /> 取回本页全部面板
        </button>
      )}
      {groups.views}
    </>
  );
}
