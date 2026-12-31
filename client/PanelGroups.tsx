import {
  createContext,
  useCallback,
  useContext,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { mirrorAppearance } from "./Appearance";
import { workspaceKey } from "./WorkspaceKeys";
import { composing, protectComposition } from "./EditKeys";

import {
  adjacentTab,
  arrange,
  edgeLayout,
  emptyLayout,
  exportPanels,
  importPanels,
  panelBytes,
  placePanel,
  readLayout,
  replacePreset,
  restoreGroup,
  returnGroup,
  savedGroups,
  savePreset,
  type Layout,
  type SavedGroup,
} from "./PanelLayout";

type Panel = {
  reveal?: () => void;
  title: string;
  slot: HTMLDivElement;
  host: HTMLDivElement;
};
type Registry = (panel: Panel) => () => void;
const Register = createContext<Registry | undefined>(undefined);

// Move a stable host, not a second render. This preserves component state,
// file selections, IME fields and the parent project's undo/redo stack.
export function DockPanel({
  title,
  children,
  hidden = false,
  reveal,
}: {
  title: string;
  children: ReactNode;
  hidden?: boolean;
  reveal?: () => void;
}) {
  const register = useContext(Register);
  const show = useRef(reveal);
  show.current = reveal;
  const ref = useRef<HTMLDivElement>(null);
  const [host] = useState(() => document.createElement("div"));
  useLayoutEffect(() => {
    host.className = "panelContents";
    const slot = ref.current!;
    slot.appendChild(host);
    return register?.({ title, slot, host, reveal: () => show.current?.() });
  }, [register, title, host]);
  return (
    <>
      <div className="panelContents" hidden={hidden} ref={ref} />
      {createPortal(children, host)}
    </>
  );
}

export function trackFocus(host: HTMLElement) {
  let input: HTMLElement | null = null;
  const remember = (e: FocusEvent) => {
    const el = e.target as HTMLElement;
    if (
      el.matches(
        "input:not([type=file],[type=password]),textarea,select,[contenteditable=true]",
      )
    )
      input = el;
  };
  host.addEventListener("focusin", remember);
  return {
    dispose: () => host.removeEventListener("focusin", remember),
    snapshot: () => {
      const node = input as HTMLInputElement | null;
      if (!node || !host.contains(node)) return;
      const from = node.selectionStart,
        to = node.selectionEnd,
        direction = node.selectionDirection;
      return () => {
        if (
          !node.isConnected ||
          !host.contains(node) ||
          node.closest("[hidden],[inert]") ||
          node.matches(":disabled")
        )
          return;
        node.focus({ preventScroll: true });
        if (from != null && to != null)
          node.setSelectionRange(from, to, direction || "none");
        node.scrollIntoView({ block: "nearest" });
      };
    },
  };
}

function load(key: string) {
  try {
    return readLayout(localStorage.getItem(key));
  } catch {
    return emptyLayout();
  }
}

function readPreset(key: string) {
  try {
    return localStorage.getItem(key + ".saved");
  } catch {
    return null;
  }
}

type MonitorButton = (
  win: Window,
  cap: HTMLElement,
  label: HTMLElement,
  recover: () => void,
) => () => void;
type StyleCopy = (doc: Document) => () => void;

function Group({
  group,
  members,
  popup,
  returnGroup,
  selection,
  folded,
  fold,
  release,
  move,
  kind,
  screenButton,
  copyStyles,
}: {
  group: string;
  members: Panel[];
  popup?: Window;
  returnGroup: () => void;
  selection?: string;
  folded?: boolean;
  fold: () => void;
  release: (id: string) => void;
  move: (id: string, group: string) => void;
  kind: string;
  screenButton: MonitorButton;
  copyStyles: StyleCopy;
}) {
  const selected = members.find((x) => x.title === selection) || members[0];
  const bar = useRef<HTMLDivElement>(null),
    label = useRef<HTMLElement>(null);
  const close = useRef(returnGroup);
  close.current = returnGroup;
  const [root] = useState(() => document.createElement("div"));
  useLayoutEffect(() => {
    root.className = "shell dockGroup";
    root.dataset.edge = popup ? "window" : group;
    if (!popup) {
      document.body.appendChild(root);
      return () => root.remove();
    }
    if (popup.closed) {
      close.current();
      return;
    }
    const win = popup;
    const doc = win.document;
    doc.documentElement.lang = "zh-CN";
    doc.title = "面板组 · 镜证";
    doc.body.className = "ftAuxBody";
    doc.body.appendChild(root);
    const cleanup = copyStyles(doc),
      appearance = mirrorAppearance(doc);
    let recovered = false;
    const home = () => {
      if (recovered) return;
      recovered = true;
      window.focus();
      close.current();
    };
    const stop = screenButton(win, bar.current!, label.current!, home);
    const stopTyping = protectComposition(win);
    function key(e: KeyboardEvent) {
      if (
        composing(e) ||
        e.defaultPrevented ||
        doc.querySelector("dialog[open]")
      )
        return;
      if (
        workspaceKey(e) === "detach" ||
        (e.key === "Escape" &&
          !(e.target as Element)?.closest?.(
            "input,select,textarea,[contenteditable]",
          ))
      ) {
        e.preventDefault();
        home();
      }
    }
    const end = () => {
      if (!win.closed) win.close();
    };
    const check = setInterval(() => {
      if (win.closed) home();
    }, 200);
    win.addEventListener("pagehide", home);
    bar.current?.querySelector("button")?.focus();
    win.addEventListener("keydown", key);
    window.addEventListener("pagehide", end);
    return () => {
      clearInterval(check);
      window.removeEventListener("pagehide", end);
      appearance();
      cleanup();
      try {
        stop();
        stopTyping();
        win.removeEventListener("pagehide", home);
        win.removeEventListener("keydown", key);
        root.remove();
      } catch {
        /* window navigated */
      }
      end();
    };
  }, [root, popup, group, copyStyles, screenButton]);
  return createPortal(
    <>
      <div className="dockBar" ref={bar}>
        <strong ref={label}>{folded ? selected.title : "面板组"}</strong>
        {!popup && (
          <button aria-expanded={!folded} onClick={fold}>
            {folded ? "展开面板组" : "收起面板组"}
          </button>
        )}
        {!folded && (
          <>
            {!popup && (
              <button onClick={() => move(selected.title, "new")}>
                独立窗口
              </button>
            )}
            <button onClick={() => release(selected.title)}>移出本组</button>
          </>
        )}
        <button onClick={returnGroup}>整组归位</button>
      </div>
      <div
        hidden={folded}
        className="panelTabs"
        role="group"
        aria-label="组内面板"
        onKeyDown={(e) => {
          if (
            composing(e.nativeEvent) ||
            e.altKey ||
            e.ctrlKey ||
            e.metaKey ||
            e.shiftKey
          )
            return;
          const buttons = Array.from(
            e.currentTarget.querySelectorAll("button"),
          );
          const index = adjacentTab(
            e.key,
            buttons.indexOf(e.target as HTMLButtonElement),
            buttons.length,
          );
          if (index === undefined) return;
          e.preventDefault();
          e.stopPropagation();
          buttons[index].focus();
        }}
      >
        {members.map(({ title }) => (
          <button
            key={title}
            aria-pressed={title === selected.title}
            onClick={() => {
              move(title, group);
            }}
          >
            {title}
          </button>
        ))}
      </div>
      <div
        hidden={folded}
        className={"panelBody " + kind}
        ref={(box) => {
          if (!box) return;
          for (const p of members) {
            if (p.host.parentNode !== box) box.appendChild(p.host);
            p.host.hidden = p !== selected;
          }
        }}
      />
    </>,
    root,
  );
}

export function usePanelGroups(
  key: string,
  live: boolean,
  kind: string,
  screenButton: MonitorButton,
  copyStyles: StyleCopy,
  notify: (s: string) => void,
) {
  const [panels, setPanels] = useState<Panel[]>([]);
  const [layout, setLayout] = useState(() => load(key));
  const [saved, setSaved] = useState(() => readPreset(key));
  const chooser = useRef<HTMLInputElement>(null);
  const request = useRef(0);
  const [message, report] = useState("");
  type Transfer = { old: string | null; raw: string };
  const [preview, show] = useState<
    (Transfer & { text: string; details: string }) | null
  >(null);
  const [undo, rememberPreset] = useState<Transfer | null>(null);
  const failure = (err: unknown) =>
    report(
      err instanceof Error && err.name === "Error"
        ? err.message
        : "读写失败，请检查文件和浏览器存储权限。",
    );
  function download() {
    try {
      const blob = new Blob([exportPanels(key, names, current.current)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "frametrace-panels.json";
      try {
        a.click();
      } finally {
        setTimeout(() => URL.revokeObjectURL(url), 30000);
      }
      report("已导出本页面板与分组，未包含草稿和设备位置。");
    } catch (err) {
      failure(err);
    }
  }
  async function inspect(file: File) {
    const id = ++request.current;
    show(null);
    report("正在读取布局…");
    try {
      if (file.size > panelBytes) throw Error("布局文件超过 32 KiB。");
      const text = await file.text();
      if (id !== request.current) return;
      const { raw, next, windows } = importPanels(text, key, names);
      const details = ["left", "right"]
        .map((edge, i) => {
          const listed = names.filter((n) => next.places[n] === edge);
          return listed.length
            ? [
                i ? "右侧" : "左侧",
                next.folded[edge] ? "（折叠）" : "",
                " · ",
                listed.join("、"),
              ].join("")
            : "";
        })
        .filter(Boolean);
      for (const g of windows) details.push("可重开 · " + g.members.join("、"));
      show({
        raw,
        text,
        old: saved,
        details: details.join("\n") || "全部面板归位",
      });
      report("");
    } catch (err) {
      if (id === request.current) failure(err);
    }
  }
  function confirm(rollback: boolean) {
    const transfer = rollback ? undo : preview;
    if (!transfer) return;
    try {
      if (!rollback && preview) importPanels(preview.text, key, names);
      const value = rollback ? transfer.old : transfer.raw;
      replacePreset(
        localStorage,
        key,
        rollback ? transfer.raw : transfer.old,
        value,
      );
      setSaved(value);
      rememberPreset(rollback ? null : transfer);
      report(
        rollback
          ? "已恢复导入前的预设。"
          : "已替换预设。点「应用已存布局」后，可按组重开窗口。",
      );
    } catch (err) {
      failure(err);
    }
    show(null);
  }
  const current = useRef(layout);
  const focus = useRef(new Map<string, ReturnType<typeof trackFocus>>());
  const windows = useRef(new Map<string, Window>());
  const serial = useRef(0);
  const last = useRef("");
  const register = useCallback<Registry>((p) => {
    const listener = trackFocus(p.host);
    const remember = () => {
      last.current = p.title;
    };
    p.host.addEventListener("focusin", remember);
    focus.current.set(p.title, listener);
    setPanels((prev) => [...prev, p]);
    return () => {
      listener.dispose();
      p.host.removeEventListener("focusin", remember);
      focus.current.delete(p.title);
      setPanels((prev) => prev.filter((x) => x !== p));
    };
  }, []);
  const persist = (next: Layout, custom = false) => {
    if (!custom) {
      // Several windows may report a lost display in the same React batch.
      current.current = next;
      setLayout(next);
    }
    try {
      const data = custom ? savePreset(next) : JSON.stringify(edgeLayout(next));
      localStorage.setItem(key + (custom ? ".saved" : ""), data);
      if (custom) {
        rememberPreset(null);
        report("");
        setSaved(data);
        notify("已保存面板布局");
      }
    } catch {
      notify("此浏览器仅临时保留面板分组");
    }
  };
  // A background popup can report pagehide before React commits the move.
  // Restore focus only after the host has reached the destination document.
  const pendingFocus = useRef<(() => void) | undefined>(undefined);
  const restoreFocus = (id: string, home = false) => {
    const panel = panels.find((p) => p.title === id);
    if (!panel) return;
    if (home && panel.slot.hidden) panel.reveal?.();
    pendingFocus.current = focus.current.get(id)?.snapshot();
  };
  function openGroup() {
    let win: Window | null = null;
    try {
      win = window.open(
        "",
        "_blank",
        "popup=yes,width=500,height=720,resizable=yes,scrollbars=yes",
      );
    } catch {
      /* popup permission denied */
    }
    if (win && !win.closed) {
      const dest = "popup" + ++serial.current;
      windows.current.set(dest, win);
      return dest;
    }
    notify("浏览器拦截了新窗口，已停靠在右侧");
    return "right";
  }
  function reopen(group: SavedGroup) {
    const prev = current.current;
    const dest = prev.places[group.selected];
    const existing = windows.current.get(dest);
    const sameGroup =
      existing &&
      !existing.closed &&
      group.members.every((name) => prev.places[name] === dest) &&
      Object.values(prev.places).filter((value) => value === dest).length ===
        group.members.length;
    if (sameGroup) existing.focus();
    persist(restoreGroup(prev, group, sameGroup ? dest : openGroup()));
    restoreFocus(group.selected);
  }
  function move(id: string, dest: string) {
    if (dest === "new") dest = openGroup();
    const previous = current.current;
    const next = placePanel(previous, id, dest);
    // Joining a group should not obscure another unfinished editor.
    const active = previous.selected[dest];
    if (active && names.includes(active) && previous.places[id] !== dest)
      next.selected[dest] = active;
    persist(next);
    if (!dest || id === next.selected[dest]) restoreFocus(id, !dest);
  }
  const names = panels.map((p) => p.title);
  const mounted = JSON.stringify([...names].sort());
  useLayoutEffect(() => {
    ++request.current;
    show(null);
    report("");
  }, [key, mounted]);
  const { places, selected, folded } = layout;
  const groups = live
    ? [...new Set(names.map((name) => places[name]).filter(Boolean))]
    : [];
  function apply(next: Layout) {
    persist(next);
    restoreFocus(last.current, !next.places[last.current]);
  }
  useLayoutEffect(() => {
    const value = load(key);
    current.current = value;
    setLayout(value);
    rememberPreset(null);
    setSaved(readPreset(key));
    const changed = (e: StorageEvent) => {
      if (e.key === key + ".saved" || e.key === null) setSaved(readPreset(key));
    };
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, [key]);
  useLayoutEffect(() => {
    for (const p of panels) {
      if (!live || !places[p.title]) {
        p.host.hidden = false;
        if (p.host.parentNode !== p.slot) p.slot.appendChild(p.host);
      }
    }
    // Drop stale window handles when a conditional page changes or the viewport
    // becomes narrow. React keeps the same input nodes at their original slots.
    let next = current.current;
    for (const [k, w] of windows.current) {
      if (!groups.includes(k)) {
        windows.current.delete(k);
        next = returnGroup(next, k);
        if (!w.closed) w.close();
      }
    }
    if (next !== current.current) persist(next);
  });
  const previous = useRef(live);
  useLayoutEffect(() => {
    if (previous.current && !live) {
      restoreFocus(last.current, true);
    }
    previous.current = live;
  }, [live]);
  useLayoutEffect(() => {
    const back = pendingFocus.current;
    pendingFocus.current = undefined;
    if (back) requestAnimationFrame(back);
  });
  return {
    register,
    allMoved: live && names.length > 0 && names.every((name) => !!places[name]),
    returnPage: () => apply(arrange(layout, names, "")),
    reset: () => apply(emptyLayout()),
    detach: () => {
      const name = names.includes(last.current) ? last.current : names[0];
      if (name) move(name, places[name]?.startsWith("popup") ? "" : "new");
    },
    controls: panels.length > 0 && (
      <details className="groupConfig">
        <summary>面板分组与跨窗</summary>
        <div className="groupPresets" role="group" aria-label="布局预设">
          <button onClick={() => apply(arrange(layout, names, "left"))}>
            合并到左侧
          </button>
          <button onClick={() => apply(arrange(layout, names, "right"))}>
            合并到右侧
          </button>
          {names.length > 1 && (
            <button onClick={() => apply(arrange(layout, names, "split"))}>
              左右分组
            </button>
          )}
          <button onClick={() => apply(arrange(layout, names, ""))}>
            本页归位
          </button>
          <button onClick={() => persist(layout, true)}>保存布局</button>
          <button disabled={!saved} onClick={() => apply(readLayout(saved))}>
            应用已存布局
          </button>
          <button type="button" onClick={download}>
            导出本页布局
          </button>
          <button type="button" onClick={() => chooser.current?.click()}>
            导入布局预览
          </button>
        </div>
        <input
          hidden
          type="file"
          accept=".json,application/json"
          ref={chooser}
          aria-label="选择布局文件"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) void inspect(file);
          }}
        />
        {preview && (
          <section className="groupPreview" aria-label="导入布局预览">
            <strong>仅替换预设，保留当前窗口</strong>
            <p>{preview.details}</p>
            <div className="groupPresets">
              <button type="button" onClick={() => show(null)}>
                取消导入
              </button>
              <button type="button" onClick={() => confirm(false)}>
                确认替换预设
              </button>
            </div>
          </section>
        )}
        {message && (
          <p className="groupNotice" role="status">
            {message}
          </p>
        )}
        {undo && !preview && saved === undo.raw && (
          <button
            className="restoreGroup"
            type="button"
            onClick={() => confirm(true)}
          >
            恢复导入前预设
          </button>
        )}
        {savedGroups(saved, names).map((group) => (
          <button
            type="button"
            className="restoreGroup"
            key={group.selected}
            onClick={() => reopen(group)}
            title={group.members.join("、")}
          >
            <span>重开窗口 · {group.selected}</span>
            <small>{group.members.length} 个面板</small>
          </button>
        ))}
        {names.map((title) => (
          <label key={title}>
            {title}
            <select
              aria-label={title + "停靠位置"}
              value={places[title] || ""}
              onChange={(e) => move(title, e.target.value)}
            >
              <option value="">原位</option>
              <option value="left">左侧组</option>
              <option value="right">右侧组</option>
              {groups
                .filter((k) => k.startsWith("popup"))
                .map((k) => (
                  <option key={k} value={k}>
                    加入窗口 {k.slice(5)}
                  </option>
                ))}
              <option value="new">新建独立窗口</option>
            </select>
          </label>
        ))}
        <small>
          关闭窗口后面板归位。应用布局时窗口先停在右侧，可按组重开。布局不含草稿。
        </small>
      </details>
    ),
    views: groups.map((group) => {
      const members = panels.filter((p) => places[p.title] === group);
      const active =
        members.find((p) => p.title === selected[group]) || members[0];
      return (
        <Group
          key={group}
          group={group}
          members={members}
          selection={active.title}
          folded={folded[group]}
          fold={() => {
            persist({
              ...layout,
              folded: { ...folded, [group]: !folded[group] },
            });
            if (folded[group]) restoreFocus(active.title);
          }}
          kind={kind}
          screenButton={screenButton}
          copyStyles={copyStyles}
          popup={windows.current.get(group)}
          returnGroup={() => {
            persist(returnGroup(current.current, group));
            restoreFocus(active.title, true);
          }}
          release={(id) => move(id, "")}
          move={move}
        />
      );
    }),
  };
}
export const PanelProvider = Register.Provider;
