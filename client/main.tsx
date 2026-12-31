import {pinReview} from "./ReviewPins";
import { composing, protectComposition } from "./EditKeys";
import { DockPanel } from "./PanelGroups";
import {
  forgetSession,
  preference,
  remember,
  targetRun,
} from "./NavigationStorage";
import { workspaceKey } from "./WorkspaceKeys";
import { DockSurface } from "./Dock";
import { NewForm } from "./Starter";
import { ToolHints, Shortcuts } from "./WorkbenchControls";
import Director from "./Director";
const Specialist = React.lazy(() => import("./Specialist"));
import { EntryCases, type CasePreview } from "./EntryCases";
import { Keyboard, Workflow } from "lucide-react";
import type { ProductionView } from "./Production";
import { QuickJump, command, type Destination } from "./QuickJump";
import {
  Search,
  Compass,
  PanelsTopLeft,
  Eye,
  AppWindow,
  Camera,
  Ruler,
  ListChecks,
  Music2,
  PanelLeftOpen,
  ChevronDown as FoldIcon,
} from "lucide-react";
import { Audience, navigateSections } from "./Revision";
import { OutputLink } from "./OutputLink";
import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Archive,
  ArrowDownToLine,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Box,
  Boxes,
  CheckCheck,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  CircleDashed,
  CircleHelp,
  Clapperboard,
  Download,
  FileBox,
  FileCheck2,
  FileInput,
  Film,
  Focus,
  History,
  ImagePlus,
  Layers3,
  LockKeyhole,
  LockKeyholeOpen,
  MonitorPlay,
  MousePointer2,
  PanelLeft,
  Play,
  Plus,
  RefreshCcw,
  RotateCcw,
  Save,
  ScanLine,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Square,
  TriangleAlert,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { Photo } from "./Photo";
import Viewport from "./Viewer";
import {
  Action,
  Data,
  Item,
  Project,
  Shot,
  api,
  fileURL,
  labels,
  states,
  interpret,
} from "./model";
import "./style.css";
import "./workbench.css";
import { Appearance, useAppearance } from "./Appearance";
import { Contrast } from "lucide-react";
import "./finish.css";
import "./entry.css";
import Desk from "./Desk";
import { VERSION } from "./version";
const Production = React.lazy(() => import("./Production"));
const Workshop = React.lazy(() => import("./Workshop"));
import {
  LayoutGrid,
  PackageOpen,
  Wrench,
  Scissors,
  ArrowLeft,
  SaveAll,
} from "lucide-react";
import { lazy, Suspense } from "react";
const Industrial = lazy(() => import("./Industrial"));
const EditFilm = lazy(() => import("./Film"));
const Handoff = lazy(() => import("./Handoff"));
const kinds: Record<string, string> = {
  panel: "仪器面板",
  flange: "连接法兰",
  sleeve: "机械轴套",
  rail: "多孔仪表板",
};

function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    const launcher = document.activeElement;
    dialog.showModal();
    dialog
      .querySelector<HTMLElement>(
        '[role="combobox"], .templates button[aria-pressed="true"]',
      )
      ?.focus({ preventScroll: true });
    return () => {
      dialog.close();
      if (
        launcher instanceof HTMLElement &&
        launcher.isConnected &&
        launcher !== document.body &&
        !document.querySelector("dialog[open]")
      )
        launcher.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      className="shellDialog"
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <section>
        <h2>
          {title}
          <button aria-label="关闭" onClick={close}>
            <X />
          </button>
        </h2>
        {children}
      </section>
    </dialog>
  );
}
function Quality({ p, go }: { p: Project; go: (n: number) => void }) {
  const r = p.report;
  return (
    <div
      className="quality"
      tabIndex={0}
      role="region"
      aria-label={p.data.params ? "几何回读结果" : "成片检查结果"}
    >
      <h2>
        <ShieldCheck />
        {p.data.params ? "几何回读" : "成片检查"} <small>R{p.v}</small>
      </h2>
      {p.flags.map((x) => (
        <p key={x} className="warning">
          {x}
        </p>
      ))}
      {!r ? (
        <p>先生成这一版，再查看检查记录。</p>
      ) : p.data.params ? (
        <>
          <div className="facts">
            <span>
              有效实体<b>{r.solid_count}</b>
            </span>
            <span>
              最大尺寸偏差<b>{r.max_error_mm.toExponential(2)} mm</b>
            </span>
            <span>
              体积相对偏差<b>{r.relative_volume_error.toExponential(2)}</b>
            </span>
          </div>
          <table
            className="dimensionReport"
            aria-label="圆柱面回读结果，单位毫米"
          >
            <thead>
              <tr>
                <th scope="col">回读特征</th>
                <th scope="col">直径 / mm</th>
                <th scope="col">中心位置 / mm</th>
              </tr>
            </thead>
            <tbody>
              {r.cylinders.map((c: any) => (
                <tr key={c.feature}>
                  <th scope="row">
                    {c.feature === "centre"
                      ? "中心孔"
                      : c.feature === "shell"
                        ? "外圆"
                        : "安装孔 " + c.feature.split("-")[1]}
                  </th>
                  <td>{c.diameter_mm.toFixed(3)}</td>
                  <td>
                    {c.centre_mm.map((n: number) => n.toFixed(2)).join(", ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>{r.scope}</p>
        </>
      ) : (
        <>
          <div className="facts">
            <span>
              帧时间戳<b>{r.checks.verified_pts} 帧</b>
            </span>
            <span>
              检查采样<b>{r.checks.sample_frames.length} 帧</b>
            </span>
            <span>
              疑似黑场<b>{r.checks.black_intervals_seconds.length} 段</b>
            </span>
          </div>
          {r.shots.map((s: any, i: number) => (
            <button key={i} className="row" onClick={() => go(i)}>
              <span>
                {s.id} · {p.data.shots[i].title}
              </span>
              <span>
                {s.start_frame} – {s.end_frame - 1} 帧
              </span>
              <span>
                {s.cached ? "画面复用" : "重新绘制"} <ChevronRight />
              </span>
            </button>
          ))}
          {r.warnings.map((t: string) => (
            <p className="warning" key={t}>
              {t}
            </p>
          ))}
          <p>
            检查时间轴、模板文字框和黑场。原文语义、素材内部遮挡、读音及画面含义请逐镜复核。
          </p>
        </>
      )}
    </div>
  );
}

import { DraftBar, Compare, type Snap as BaseSnap } from "./Revision";
import {
  canTransfer,
  compareRequests,
  rememberPlace,
  restorePlace,
  currentAdvice,
  stopped,
  dispatchHistory,
  type Place,
} from "./EditingPlace";
import { RequestReview } from "./RequestReview";
type Snap = BaseSnap & { place?: Place };

function App() {
  const [audience, setAudience] = useState("internal");
  const [proposal, preview] = useState<any>(null);
  const stack = useRef<{ past: Snap[]; future: Snap[] }>({
    past: [],
    future: [],
  });
  const [resumeDraft, recover] = useState<Snap>();
  const revisionKey = (p: Project) => "frametrace.draft." + p.pid + "." + p.v;
  const recentField = useRef<Place | undefined>(undefined);
  function snapshot(): Snap {
    const el = document.activeElement as HTMLInputElement;
    const place = rememberPlace(fold, collapsed);
    if (recentField.current && !el?.matches("textarea,input,select")) {
      const prev = recentField.current;
      Object.assign(place, prev, {
        groups: collapsed,
        folded: fold,
        attachments: Math.max(prev.attachments, place.attachments),
      });
    }
    return {
      data: d!,
      tab,
      idx,
      feature,
      zoom,
      time: player.current?.currentTime || 0,
      focus: el?.id || "",
      caret: el?.selectionStart ?? null,
      place,
    };
  }
  function restoreAt(x: Snap) {
    routes.current = [];
    edit(x.data);
    tabTo(x.tab);
    select(x.idx);
    point(x.feature);
    scale(x.zoom);
    stop();
    const epoch = generation.current;
    if (x.place) {
      if (typeof x.place.folded === "boolean") collapse(x.place.folded);
      if (x.place.groups && typeof x.place.groups === "object")
        setCollapsed(x.place.groups);
      if (x.place.attachments) tell("附件权限不可恢复，请重新选择所需文件");
    }
    requestAnimationFrame(() => {
      if (epoch !== generation.current) return;
      if (player.current) player.current.currentTime = x.time;
      if (x.place) return restorePlace(x.place);
      const el = document.getElementById(x.focus) as HTMLInputElement;
      el?.focus();
      if (el && x.caret !== null && el.selectionStart !== null)
        el.setSelectionRange(x.caret, x.caret);
    });
  }
  function move(n: number) {
    if (!p || !d || busy || review || proposal) return;
    if (dispatchHistory(window, n)) return;
    const { past, future } = stack.current;
    const x = (n === -1 ? past : future).pop();
    if (x) {
      (n === -1 ? future : past).push(snapshot());
      restoreAt(x);
    }
  }
  function downloadDraft() {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(
      new Blob(
        [
          JSON.stringify(
            { pid: p?.pid, revision: p?.v, ...snapshot() },
            null,
            2,
          ),
        ],
        { type: "application/json" },
      ),
    );
    a.download = "Draft-R" + p!.v + ".json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
  const [items, list] = useState<Item[]>([]),
    [p, set] = useState<Project>(),
    [d, edit] = useState<Data>();
  const [feature, point] = useState(""),
    [zoom, scale] = useState(1);
  const [busy, wait] = useState(false),
    [modal, show] = useState(""),
    [error, warn] = useState(""),
    [note, tell] = useState("");
  const [casePreview, setCasePreview] = useState<CasePreview>();
  function showDirector(sample?: CasePreview) {
    setCasePreview(sample);
    show("director");
  }
  const appearance = useAppearance();
  const [tab, tabTo] = useState("production"),
    [mode, level] = useState(() => preference("ftMode") || "工作室"),
    [idx, select] = useState(0);
  const productionView = useRef<ProductionView | null>(null);
  const routes = useRef<string[]>([]);
  const [toolEpoch, remount] = useState(0);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const [advisorSeed, setAdvisorSeed] = useState("");
  const [cmd, type] = useState(""),
    [intent, plan] = useState<Action>(),
    [target, mark] = useState(""),
    [fold, collapse] = useState(false);
  const player = useRef<HTMLVideoElement>(null),
    prompt = useRef<HTMLInputElement>(null),
    saved = useRef(""),
    pending = useRef<() => void>(() => {});
  const dirty = !!p && JSON.stringify(p.data) !== JSON.stringify(d);
  const pro = mode === "工作室",
    review = mode === "审阅";
  const loading = p?.status === "running" || p?.status === "queued";
  const generation = useRef(0);
  const [choices, suggest] = useState<{ title: string; id: string }[]>([]);
  useEffect(() => {
    function record() {
      const el = document.activeElement;
      if (
        el?.matches("input,textarea,select") &&
        !el.closest(".assistant,dialog,.toast") &&
        el.closest(".shell")
      ) {
        recentField.current = rememberPlace(fold, collapsed);
      }
    }
    function leaveAdvice(e: FocusEvent) {
      if ((e.target as Element)?.closest?.(".assistant")) return;
      generation.current++;
      plan(undefined);
      mark("");
      suggest([]);
    }
    document.addEventListener("selectionchange", record);
    document.addEventListener("focusin", record);
    document.addEventListener("focusin", leaveAdvice);
    return () => {
      document.removeEventListener("selectionchange", record);
      document.removeEventListener("focusin", record);
      document.removeEventListener("focusin", leaveAdvice);
    };
  }, [fold, collapsed, tab]);
  function hush() {
    generation.current++;
    window.speechSynthesis?.cancel();
    document
      .querySelectorAll<HTMLMediaElement>("audio,video")
      .forEach((x) => x.pause());
  }
  useEffect(() => {
    const dismiss = () => {
      hush();
      plan(undefined);
      suggest([]);
      mark("");
    };
    const hide = () => {
      if (document.hidden) dismiss();
    };
    window.addEventListener("blur", dismiss);
    document.addEventListener("visibilitychange", hide);
    return () => {
      window.removeEventListener("blur", dismiss);
      document.removeEventListener("visibilitychange", hide);
    };
  }, []);
  function stop() {
    generation.current++;
    suggest([]);
    window.speechSynthesis?.cancel();
    type("");
    plan(undefined);
    mark("");
  }
  function reset() {
    routes.current = [];
    productionView.current = null;
    setAdvisorSeed("");
    point("");
    scale(1);
    stop();
    show("");
    warn("");
    select(0);
    tabTo("production");
  }
  function load(v: Project) {
    recentField.current = undefined;
    if (p && p.pid === v.pid && v.v > p.v && !resumeDraft)
      forgetSession(revisionKey(p));
    stack.current = { past: [], future: [] };
    recover(undefined);
    try {
      const stored = sessionStorage.getItem(revisionKey(v));
      if (stored) {
        const snap = JSON.parse(stored);
        if (
          snap.data?.kind === v.data.kind &&
          Array.isArray(snap.data.shots) &&
          snap.data.shots.length === v.data.shots.length
        )
          recover(snap);
      }
    } catch {}
    setAudience("internal");
    saved.current = v.pid;
    set(v);
    edit(v.data);
    remember("ftLast", v.pid);
    stop();
  }
  async function run(job: () => Promise<void>) {
    wait(true);
    warn("");
    tell("");
    try {
      await job();
    } catch (e: any) {
      warn(e.message);
    } finally {
      wait(false);
    }
  }
  function protect(cb: () => void) {
    if (!dirty) {
      cb();
      return;
    }
    pending.current = cb;
    show("discard");
  }
  async function refresh() {
    const all: Item[] = await api("projects");
    list(all);
    return all;
  }
  function open(id: string) {
    protect(() =>
      run(async () => {
        await refresh();
        const project = await api("p/" + id);
        reset();
        load(project);
      }),
    );
  }
  const [emptyLibrary, setEmptyLibrary] = useState(false);
  function openLibrary() {
    run(async () => {
      const all = await refresh();
      setEmptyLibrary(!all.length);
      if (!all.length) return;
      const last = preference("ftLast");
      const current =
        all.find((x) => !x.archived && x.pid === last) ??
        all.find((x) => !x.archived) ??
        all[0];
      load(await api("p/" + current.pid));
    });
  }
  useEffect(openLibrary, []);
  useEffect(() => {
    if (!loading || !p) return;
    let active = true;
    const t = setInterval(async () => {
      try {
        const v = await api("p/" + p.pid);
        if (!active || saved.current !== p.pid) return;
        if (v.v > p.v) {
          clearInterval(t);
          if (!dirty) {
            load(v);
            tell("其他窗口已保存，当前已打开 R" + v.v);
            refresh().catch(() => warn("项目列表刷新失败"));
          } else {
            set((old) =>
              old && old.pid === p.pid && old.v === p.v
                ? { ...old, status: "draft" }
                : old,
            );
            warn("已有更新，请保留草稿再重新打开项目");
          }
          return;
        }
        if (saved.current === p.pid && v.v === p.v)
          set((old) => (old && old.v === v.v && old.pid === v.pid ? v : old));
      } catch {
        warn("服务连接中断，请确认本地服务仍在运行");
      }
    }, 800);
    return () => {
      active = false;
      clearInterval(t);
    };
  }, [loading, p?.pid, p?.v, dirty]);
  useEffect(() => {
    if (!note) return;
    const t = setTimeout(() => tell(""), 3600);
    return () => clearTimeout(t);
  }, [note]);
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        !p ||
        modal ||
        proposal ||
        document.fullscreenElement ||
        composing(e) ||
        e.defaultPrevented ||
        document.querySelector("dialog[open]")
      )
        return;
      const action = workspaceKey(e);
      if (action) {
        e.preventDefault();
        if (["dock", "detach", "reset"].includes(action)) {
          if (!document.querySelector("#dockTarget button"))
            tell("请使用宽屏，在有可停靠面板的页面调整布局。");
          else
            window.dispatchEvent(
              new CustomEvent("ft-layout", { detail: action }),
            );
        } else if (d && !busy)
          go(action === "edit" ? (d.params ? "engineering" : "film") : action);
        return;
      }
      if (
        (e.metaKey || e.ctrlKey) &&
        e.shiftKey &&
        e.key.toLowerCase() === "k"
      ) {
        e.preventDefault();
        show("jump");
        return;
      }
      if (
        (e.metaKey || e.ctrlKey) &&
        (e.key.toLowerCase() === "z" ||
          (e.ctrlKey && !e.metaKey && e.key.toLowerCase() === "y")) &&
        !busy &&
        !review
      ) {
        const node = e.target as HTMLElement;
        if (
          (node.isContentEditable || node.matches("input,textarea,select")) &&
          !node.closest(".inspector")
        )
          return;
        e.preventDefault();
        move(e.shiftKey || e.key.toLowerCase() === "y" ? 1 : -1);
        return;
      }
      if (
        e.key === "?" &&
        !e.metaKey &&
        !e.ctrlKey &&
        !e.altKey &&
        !(e.target as HTMLElement).closest(
          "textarea,input,select,[contenteditable=true]",
        )
      ) {
        e.preventDefault();
        show("keys");
        return;
      }
      if (e.key === "Escape") {
        stop();
        warn("");
        prompt.current?.blur();
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        prompt.current?.focus();
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "s") {
        e.preventDefault();
        if (!busy && !review && dirty) save(false);
      }
    }
    function leave(e: BeforeUnloadEvent) {
      if (dirty) {
        e.preventDefault();
        e.returnValue = true;
      }
    }
    window.addEventListener("keydown", key);
    window.addEventListener("beforeunload", leave);
    return () => {
      window.removeEventListener("keydown", key);
      window.removeEventListener("beforeunload", leave);
    };
  });
  useEffect(() => {
    if (!target) return;
    const el = document.getElementById(target);
    if (!el) {
      stop();
      return;
    }
    el.classList.add("spot");
    el.scrollIntoView({ block: "nearest" });
    const timeout = setTimeout(() => {
      plan(undefined);
      mark("");
    }, 30000);
    return () => {
      el.classList.remove("spot");
      clearTimeout(timeout);
    };
  }, [target]);
  useEffect(() => {
    if (!p || !d || resumeDraft) return;
    try {
      if (dirty)
        sessionStorage.setItem(revisionKey(p), JSON.stringify(snapshot()));
      else sessionStorage.removeItem(revisionKey(p));
    } catch {
      if (dirty) tell("本标签页暂存不足，请导出草稿");
    }
  }, [
    p?.pid,
    p?.v,
    d,
    dirty,
    idx,
    feature,
    tab,
    resumeDraft,
    zoom,
    fold,
    collapsed,
  ]);
  if (!p || !d)
    return (
      <main className="splash entryBoot">
        <img
          src={new URL("./mark.svg", import.meta.url).href}
          width={44}
          height={44}
          alt=""
        />
        {emptyLibrary ? (
          <>
            <h1>创建第一个项目</h1>
            <p>从零件模板、参数图纸或讲解原文开始。项目保存在本机。</p>
            <button
              className="primary"
              disabled={busy}
              onClick={() => {
                warn("");
                show("new");
              }}
            >
              <Plus />
              新建项目
            </button>
            {modal === "new" && (
              <Modal
                title="新建项目"
                close={() => {
                  show("");
                  warn("");
                }}
              >
                {error && <p role="alert">{error}</p>}
                <NewForm busy={busy} create={newItem} />
              </Modal>
            )}
          </>
        ) : error ? (
          <>
            <h1>未能打开工作区</h1>
            <p role="alert">
              {error === "Failed to fetch"
                ? "无法连接到本机服务，请确认服务正在运行。"
                : error}
            </p>
            <button className="primary" disabled={busy} onClick={openLibrary}>
              <RefreshCcw />
              重新连接
            </button>
          </>
        ) : (
          <p role="status">正在打开本机工作区…</p>
        )}
      </main>
    );
  const cad = !!d.params,
    s = d.shots[idx],
    base = "p/" + p.pid,
    endpoint = base + "/" + p.v,
    ready = p.status === "ready",
    r = p.report;
  const lock = busy || loading || review;
  const file = (name: string, v = p.v) => fileURL(p, name, v);
  const kind = cad ? "工业资产" : "技术视频";
  function patch(change: Partial<Data>) {
    stop();
    stack.current = {
      past: [...stack.current.past.slice(-79), snapshot()],
      future: [],
    };
    recover(undefined);
    edit({ ...d!, ...change });
  }
  function modify(change: Partial<Shot>) {
    patch({
      shots: d!.shots.map((x, n) => (n === idx ? { ...x, ...change } : x)),
    });
  }
  function field(key: string, val: any) {
    const pins = { ...d!.pins };
    delete pins[key];
    point(key);
    patch({ params: { ...d!.params, [key]: val }, pins });
  }
  async function addDrawing(f?: File) {
    if (!f) return;
    run(async () => {
      const form = new FormData();
      form.set("file", f);
      const a = await api(base + "/asset", "POST", form);
      if (!a.key.endsWith(".png")) throw Error("请上传静态图纸");
      patch({ reference: a.key, pins: {} });
      point("");
      scale(1);
    });
  }
  const dimensions = Object.keys(d.params || {}).filter((k) => labels[k]);
  const chosen = dimensions.includes(feature) ? feature : dimensions[0];
  const remaining = dimensions.filter((k) => !d.pins[k]);
  function pin(e: React.MouseEvent<HTMLImageElement>) {
    if (lock || !d!.params[chosen]) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const pins = {
      ...d!.pins,
      [chosen]: {
        x: (e.clientX - rect.x) / rect.width,
        y: (e.clientY - rect.y) / rect.height,
        value: d!.params[chosen],
      },
    };
    patch({ pins });
    point(remaining.find((k) => k !== chosen) || chosen);
  }
  const reference = (
    <div className="reference">
      <div className="refTools">
        <label className="upload">
          <ImagePlus />
          {d.reference ? "换图并清空点位" : "选择图纸图片"}
          <input
            type="file"
            disabled={lock}
            accept=".jpg,.png,.webp"
            onChange={(e) => {
              addDrawing(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </label>
        {d.reference && (
          <>
            <button disabled={zoom === 1} onClick={() => scale(zoom - 1)}>
              −
            </button>
            {zoom}×
            <button disabled={zoom === 4} onClick={() => scale(zoom + 1)}>
              +
            </button>
            <button
              disabled={lock}
              onClick={() => patch({ reference: "", pins: {} })}
            >
              移除
            </button>
          </>
        )}
      </div>
      {d.reference ? (
        <>
          <div className="refTools">
            <select
              aria-label="标注尺寸"
              value={chosen}
              onChange={(e) => point(e.target.value)}
            >
              {dimensions.map((k) => (
                <option key={k} value={k}>
                  {labels[k]} {d.params[k]} {d.pins[k] ? "✓" : ""}
                </option>
              ))}
            </select>
            <span>
              {lock ? "只读查看" : "点击图中对应标注"} ·{" "}
              {Object.keys(d.pins).length}/{dimensions.length}
            </span>
          </div>
          <div className="refScroll">
            <div style={{ position: "relative", width: zoom * 100 + "%" }}>
              <img
                src={"/api/" + base + "/ref/" + d.reference}
                alt="原图对照代理"
                onClick={pin}
                draggable="false"
              />
              {Object.entries(d.pins).map(([key, row]) => (
                <button
                  key={key}
                  className="anchor"
                  aria-pressed={chosen === key}
                  title={labels[key] + " " + row.value}
                  aria-label={labels[key] + "定位"}
                  style={{ left: row.x * 100 + "%", top: row.y * 100 + "%" }}
                  onClick={() => point(key)}
                >
                  {dimensions.indexOf(key) + 1}
                </button>
              ))}
            </div>
          </div>
          <p>
            本机保存缩略代理。点位只证明人工指认，尺寸随编辑退回待核。工程包不含对照图片。
          </p>
        </>
      ) : (
        <div className="refEmpty">
          <FileInput />
          <h2>对照原图，逐项录入</h2>
          <p>
            仅支持
            PNG、JPG、WebP。先选法兰或面板工程，依据原图输入毫米值，再点选图纸上的尺寸标注。此处不自动识别数值。
          </p>
        </div>
      )}
    </div>
  );
  function go(key: string, n?: number, remember = true) {
    if (remember && key !== tab) {
      routes.current = routes.current.slice(-11).concat(tab);
    }
    if (key !== tab && window.innerWidth <= 760) {
      requestAnimationFrame(() => window.scrollTo(0, 0));
    }
    stop();
    tabTo(key);
    if (n !== undefined) {
      select(n);
      if (player.current && r)
        player.current.currentTime = r.shots[n].start_frame / r.fps;
    }
  }
  const changesUrl = "changes/" + p.pid + "/" + p.v;
  function save(build: boolean) {
    if (proposal || busy || review) return;
    run(async () => {
      if (dirty) {
        preview({
          ...(await api(
            changesUrl + "/preview?mode=" + encodeURIComponent(mode),
            "POST",
            d,
          )),
          build,
        });
        return;
      }
      if (build) {
        load(await api(endpoint + "/build", "POST"));
        tabTo("main");
      }
    });
  }
  function decide(yes: boolean) {
    if (busy || !proposal) return;
    run(async () => {
      let next;
      try {
        next = await api(changesUrl + "/finish", "POST", {
          token: proposal.token,
          action: yes ? "accept" : "cancel",
          mode,
        });
      } finally {
        preview(null);
      }
      if (yes) {
        load(next);
        await refresh();
        tell("已保存为 R" + next.v);
        if (proposal.build) {
          load(await api(base + "/" + next.v + "/build", "POST"));
          tabTo("main");
        }
      }
    });
  }
  function operation(path: string) {
    run(async () => {
      load(await api(endpoint + "/" + path, "POST"));
      await refresh();
      show("");
      tabTo("main");
      tell("已保存新版本，生成后可检查结果");
    });
  }
  function newItem(form: FormData) {
    run(async () => {
      const v = await api("new", "POST", form);
      reset();
      load(v);
      await refresh();
    });
  }
  function send(img: Blob) {
    protect(() =>
      run(async () => {
        const form = new FormData();
        form.set("file", img, "view.png");
        const v = await api(endpoint + "/explain", "POST", form);
        reset();
        load(v);
        await refresh();
        tell("已新建讲解工程并附上当前视角");
      }),
    );
  }
  function addAsset(f?: File) {
    if (!f) return;
    run(async () => {
      const form = new FormData();
      form.set("file", f);
      const a = await api(base + "/asset", "POST", form);
      modify({ asset: a.key, in_frame: 0, motion: "auto" });
      tell("已加入草稿，保存后生效");
    });
  }
  function transferCamera(q: string, item: Item) {
    if (
      !p ||
      !d ||
      lock ||
      resumeDraft ||
      proposal ||
      item.kind !== "cad" ||
      item.archived
    )
      return;
    const request = { from: p.pid, to: item.pid, revision: item.v };
    const epoch = generation.current;
    const origin = p;
    run(async () => {
      if (dirty) {
        try {
          sessionStorage.setItem(
            revisionKey(origin),
            JSON.stringify(snapshot()),
          );
        } catch {
          throw Error("未能保留当前草稿，本次切换已取消。");
        }
      }
      const next: Project = await api("p/" + item.pid);
      if (
        !currentAdvice(
          epoch,
          generation.current,
          !document.hidden,
          origin.pid,
          saved.current,
        )
      )
        return;
      if (!canTransfer(request, next))
        throw Error("目标工程或修订已变化，请刷新列表重新选择。");
      const review = await api(
        "changes/" + next.pid + "/" + next.v + "/suggest",
        "POST",
        { text: q },
      );
      if (
        !currentAdvice(
          epoch,
          generation.current,
          !document.hidden,
          origin.pid,
          saved.current,
        )
      )
        return;
      reset();
      load(next);
      tabTo("main");
      type(q);
      plan({
        title:
          "请复核目标 · " + next.data.title + " · R" + next.v + " · 仅预览",
      });
      suggest(review.choices);
    });
  }
  async function ask(q: string) {
    stop();
    if (!q.trim()) return;
    if (stopped(q)) {
      hush();
      tell("已停止播放，未执行修改");
      return;
    }
    const ticket = generation.current;
    const rows = compareRequests(q, d!, interpret);
    if (rows.length > 1 || (rows[0]?.camera && !d!.params)) {
      type(q);
      plan({
        title:
          rows.length > 1 ? "逐项核对，未执行任何操作" : "请先选择摄影目标",
      });
      return;
    }
    const a = interpret(q, d!);
    if (a.go) {
      go(a.go === "stop" ? tab : a.go, a.shot);
      return;
    }
    if (a.title.startsWith("未识别")) {
      try {
        if (p && !lock && !dirty && q.length <= 700 && !rows[0]?.camera) {
          const match = await api(
            "advisor/" + p.pid + "/" + p.v + "/plan",
            "POST",
            { task: q },
          );
          if (ticket !== generation.current) return;
          if (
            match.status === "needs_input" ||
            (match.status === "ask" &&
              match.options.some((x: any) => x.matched || x.similarity))
          ) {
            setAdvisorSeed(q);
            go("production");
            return;
          }
          if (match.status === "blocked") {
            tell(match.reason);
            return;
          }
        }
        const x = await api(changesUrl + "/suggest", "POST", { text: q });
        if (ticket !== generation.current) return;
        suggest(x.choices);
        plan({ title: x.summary });
        type(q);
        return;
      } catch (e: any) {
        if (ticket === generation.current) warn(e.message);
        return;
      }
    }
    if (a.hole) {
      tabTo("main");
      if (dirty) {
        plan({ title: "请先保存并生成最新模型，再定位单孔" });
        return;
      }
      point("hole-" + a.hole);
    }
    type(q);
    plan(a);
    mark(a.target || "");
  }
  function speak() {
    if (!window.speechSynthesis) {
      tell("当前浏览器没有朗读功能");
      return;
    }
    const voices = speechSynthesis.getVoices(),
      v = voices.find((v) => v.localService && v.lang.startsWith("zh"));
    if (!v) {
      tell("未找到本地中文语音");
      return;
    }
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(intent?.title || "");
    u.voice = v;
    speechSynthesis.speak(u);
  }
  function apply() {
    if (intent?.set) field(...intent.set);
    if (intent?.heat && !dirty) operation("heat/" + (3 - d!.heat!));
    stop();
  }
  const exportButton = (name: string, label: string, v = p.v) => (
    <OutputLink
      key={v + ":" + name + ":" + audience}
      name={name}
      label={label}
      warn={warn}
      url={file(name, v) + "?audience=" + audience}
      filename={p.data.title + "-R" + v + "-" + name}
    />
  );
  const help = cad
    ? [
        "带我看尺寸",
        d.params.kind === "flange" ? "孔数改为 6" : "厚度改为 8",
        "打开工程",
        "打开图纸",
        "打开交接",
        "查看质检",
      ]
    : [
        "带我看原文",
        d.heat ? "冷侧改为 " + (3 - d.heat) : "第 1 镜",
        "打开精剪",
        "打开交接",
        "查看质检",
      ];
  const projects = (
    <>
      <h2 className="listHeading">
        我的项目 <small>{items.filter((x) => !x.archived).length}</small>
        <button
          className="findProject"
          title={"快速前往 · " + command + " ⇧ K"}
          aria-label="快速前往"
          onClick={() => show("jump")}
        >
          <Search />
        </button>
      </h2>
      {["cad", "film"].map((k) => (
        <div key={k}>
          <h3 className="listGroup">
            <button
              aria-expanded={!collapsed[k]}
              onClick={() => setCollapsed((old) => ({ ...old, [k]: !old[k] }))}
            >
              <FoldIcon />
              {k === "cad" ? "工业资产" : "技术视频"}
            </button>
          </h3>
          {!collapsed[k] &&
            items
              .filter((x) => x.kind === k && !x.archived)
              .map((x) => (
                <button
                  key={x.pid}
                  className="item"
                  aria-pressed={x.pid === p.pid}
                  onClick={() => open(x.pid)}
                  disabled={busy}
                >
                  {k === "cad" ? (
                    <Box className="partIcon" />
                  ) : (
                    <Clapperboard className="reelIcon" />
                  )}
                  <span title={x.title}>{x.title}</span>
                  <small>R{x.v}</small>
                </button>
              ))}
        </div>
      ))}
    </>
  );
  const history = (
    <div className="ftRevisions">
      <p>选择已生成的工程下载，恢复历史版本会保留当前修订。</p>
      {p.history.map((h) => (
        <div key={h.v} className="revision">
          <div>
            <b>
              R{h.v} · {h.reason}
            </b>
            <p>
              {new Date(h.saved.replace(" ", "T") + "Z").toLocaleString()} ·{" "}
              {states[h.status || "draft"]}
            </p>
          </div>
          {h.status === "ready" && exportButton("bundle.zip", "工程", h.v)}
          {h.v === p.v ? (
            <small>当前</small>
          ) : (
            <button
              disabled={lock || dirty}
              onClick={() => show("restore" + h.v)}
            >
              <RotateCcw />
              恢复
            </button>
          )}
        </div>
      ))}
    </div>
  );
  const extended = [
    "production",
    "engineering",
    "film",
    "desk",
    "handoff",
    "workshop",
  ].includes(tab);
  const workspaceTabs = [
    ["production", "制作中心", PanelsTopLeft],
    [
      cad ? "engineering" : "film",
      cad ? "工业工程" : "精剪制作",
      cad ? Wrench : Scissors,
    ],
    ["workshop", "专业工坊", Layers3],
    ["handoff", "复核交接", PackageOpen],
    ["desk", "项目台", LayoutGrid],
  ] as const;
  const tabs = cad
    ? [
        ["main", "三维视图"],
        ["drawing", "尺寸图"],
        ["ref", "对照"],
        ["photo", "棚拍"],
        ["check", "检查"],
      ]
    : [
        ["main", "成片"],
        ["clip", "单镜"],
        ["check", "检查"],
      ];
  const destinations: Destination[] = [
    { title:"专项复核 · 装配、镜头、电力与金融",icon:ListChecks,scope:"工程",run:()=>show("specialist") },
    {
      title: "制作管线 · 三家同题与分镜",
      icon: Workflow,
      scope: "工程",
      run: () => showDirector(),
    },
    {
      title: "ACE Music v1 Flash BF16 · 本地配乐",
      icon: Music2,
      scope: "工程",
      run: () => show("aceMusic"),
    },
    ...workspaceTabs.map(([key, title, icon]) => ({
      title,
      icon,
      scope: "工作区",
      run: () => {
        show("");
        go(key);
      },
    })),
    ...tabs.map(([key, title]) => ({
      title,
      icon:
        key === "check"
          ? ListChecks
          : key === "photo"
            ? Camera
            : cad
              ? Ruler
              : MonitorPlay,
      scope: kind,
      run: () => {
        show("");
        go(key);
      },
    })),
    ...items
      .filter((x) => !x.archived && !busy)
      .map((x) => ({
        title: x.title,
        icon: x.kind === "cad" ? Box : Clapperboard,
        scope: "项目 · R" + x.v,
        run: () => {
          show("");
          if (x.pid !== p.pid) open(x.pid);
          else go("production");
        },
      })),
    {
      title: "修订记录",
      icon: History,
      scope: "本项目",
      run: () => show("history"),
    },
    ...(!busy
      ? [
          {
            title: "导出",
            icon: Download,
            scope: "本项目",
            run: () => show("exports"),
          },
        ]
      : []),
    ...(!review && !busy
      ? [
          {
            title: "新建项目",
            icon: Plus,
            scope: "工作区",
            run: () => {
              show("");
              protect(() => show("new"));
            },
          },
        ]
      : []),
    {
      title: "界面偏好",
      icon: Contrast,
      scope: "工作区",
      run: () => show("appearance"),
    },
    {
      title: "键盘快捷键",
      icon: Keyboard,
      scope: "帮助",
      run: () => show("keys"),
    },
    {
      title: "使用说明",
      icon: CircleHelp,
      scope: "帮助",
      run: () => show("help"),
    },
  ];
  const missing = (
    <div className="missing">
      {loading ? <RefreshCcw className="spin" /> : cad ? <Box /> : <Film />}
      <h2>
        {loading
          ? cad
            ? "正在生成实体并回读"
            : "正在渲染和检查分镜"
          : "R" + p.v + " 尚未生成"}
      </h2>
      <p>
        {loading
          ? "在本机执行，可以切换项目。"
          : cad
            ? "请先确认所有尺寸和孔位。"
            : "检查右侧原文、画面和送读稿。"}
      </p>
    </div>
  );
  const modalError = error && (
    <button className="warnbar" onClick={() => warn("")}>
      <TriangleAlert />
      {error}
      <X />
    </button>
  );

  return (
    <div
      data-page={tab}
      className={
        "shell " +
        (extended ? "expanded " : "") +
        (fold ? "fold" : "") +
        (review ? " reviewing" : "")
      }
    >
      <ToolHints />
      {proposal && (
        <Compare v={p.v} busy={busy} proposal={proposal} decide={decide} />
      )}
      {resumeDraft && !review && (
        <div className="toast" role="status">
          发现 R{p.v} 的暂存草稿　
          <button
            onClick={() => {
              stack.current.past.push(snapshot());
              restoreAt(resumeDraft);
              recover(undefined);
            }}
          >
            恢复草稿
          </button>
          <button
            onClick={() => {
              if (!forgetSession(revisionKey(p))) {
                tell("无法移除暂存草稿，原稿仍保留");
                return;
              }
              recover(undefined);
            }}
          >
            丢弃
          </button>
        </div>
      )}
      <header>
        <h1 className="brand">
          <img
            src={new URL("./mark.svg", import.meta.url).href}
            width="30"
            height="30"
            alt=""
          />
          FrameTrace <span>镜证</span>
        </h1>
        <button
          title={fold ? "展开项目导航" : "项目导航"}
          aria-label="项目导航"
          className="toggle"
          onClick={() =>
            window.innerWidth <= 1080 ? show("list") : collapse(!fold)
          }
        >
          {fold ? <PanelLeftOpen /> : <PanelLeft />}
        </button>
        <button className="crumb" onClick={() => show("list")}>
          <span>{kind}</span>
          <ChevronRight />
          {d.title}
          <ChevronDown />
        </button>
        <button
          className="commandSearch"
          onClick={() => show("jump")}
          aria-label="全局搜索"
          data-tip={"快速前往 · " + command + " ⇧ K"}
        >
          <Search />
          <span>搜索项目和工具</span>
          <kbd>{command} ⇧ K</kbd>
        </button>
        <div
          className="modes"
          onKeyDown={navigateSections}
          role="group"
          aria-label="工作模式"
        >
          {["引导", "工作室", "审阅"].map((m) => (
            <button
              aria-pressed={mode === m}
              title={
                m === "引导"
                  ? "分步提示与示例"
                  : m === "工作室"
                    ? "使用完整编辑功能"
                    : "只读查看项目"
              }
              key={m}
              onClick={() => {
                stop();
                level(m);
                remember("ftMode", m);
              }}
            >
              {m === "引导" ? (
                <Compass />
              ) : m === "工作室" ? (
                <AppWindow />
              ) : (
                <Eye />
              )}
              {m}
            </button>
          ))}
        </div>
        <div id="dockTarget" />
        <button
          className="history"
          onClick={() => show("history")}
          aria-label="修订记录"
          title="修订记录"
        >
          <History />
        </button>
        <button
          className="primary"
          disabled={busy}
          onClick={() => show("exports")}
        >
          <ArrowDownToLine />
          导出
        </button>
      </header>
      <aside aria-label="项目与工作区">
        <button
          className="new"
          disabled={busy || review}
          onClick={() => protect(() => show("new"))}
        >
          <Plus />
          新建项目
        </button>
        <nav
          className="studio-switch"
          onKeyDown={navigateSections}
          aria-label="工作区"
        >
          <button aria-pressed={!extended} onClick={() => go("main")}>
            {cad ? <Box /> : <Clapperboard />}
            {cad ? "模型视图" : "视频视图"}
          </button>
          {workspaceTabs.map(([k, n, I]) => (
            <button key={k} aria-pressed={tab === k} onClick={() => go(k)}>
              <I />
              {n}
            </button>
          ))}
        </nav>
        <div className="library">{projects}</div>
        <div className="asideFooter">
          <button onClick={()=>show("specialist")}>
            <ListChecks />专项复核<ChevronRight />
          </button>
          <button onClick={() => showDirector()}>
            <Workflow />
            制作管线
            <ChevronRight />
          </button>
          <button onClick={() => show("appearance")}>
            <Contrast />
            界面偏好
            <ChevronRight />
          </button>
          <button onClick={() => show("keys")}>
            <Keyboard />
            键盘快捷键 <kbd>?</kbd>
          </button>
          <button onClick={() => show("history")}>
            <History />
            修订记录
            <ChevronRight />
          </button>
          <button onClick={() => show("help")}>
            <CircleHelp />
            使用说明
            <ChevronRight />
          </button>
        </div>
      </aside>
      <main aria-label="制作工作区">
        <div className="workspace">
          <div
            className="compactNav"
            onKeyDown={navigateSections}
            role="navigation"
            aria-label="工作区"
          >
            <button aria-pressed={!extended} onClick={() => go("main")}>
              {cad ? <Box /> : <Clapperboard />}
              {cad ? "模型" : "视频"}
            </button>
            {workspaceTabs.map(([k, n, I]) => (
              <button
                key={k}
                data-short={
                  {
                    production: "制作",
                    engineering: "工程",
                    film: "精剪",
                    workshop: "工坊",
                    handoff: "交接",
                    desk: "项目",
                  }[k]
                }
                aria-label={n}
                aria-pressed={tab === k}
                onClick={() => go(k)}
              >
                <I />
                <span>{n}</span>
              </button>
            ))}
          </div>
          <div className="bar" hidden={tab === "production" && !dirty}>
            {extended ? (
              <div className="extendedBar">
                <button
                  onClick={() =>
                    go(routes.current.pop() || "main", undefined, false)
                  }
                  title="返回上一视图"
                >
                  <ArrowLeft />
                  返回
                </button>
                <b>{workspaceTabs.find((x) => x[0] === tab)?.[1]}</b>
                {!review &&
                (tab === "film" || tab === "engineering") &&
                (dirty || !ready) ? (
                  <button
                    className="primary"
                    disabled={lock}
                    onClick={() => save(true)}
                  >
                    {loading ? <RefreshCcw className="spin" /> : <Play />}
                    {loading
                      ? "本机处理中"
                      : (dirty ? "保存并" : "") +
                        (cad ? "生成模型" : "生成视频")}
                  </button>
                ) : (
                  dirty &&
                  !review && (
                    <button
                      className="primary"
                      disabled={lock}
                      onClick={() => save(false)}
                    >
                      <Save />
                      保存修改
                    </button>
                  )
                )}
              </div>
            ) : (
              <div
                className="tabs"
                onKeyDown={navigateSections}
                role="group"
                aria-label="项目视图"
              >
                {tabs.map(([k, n]) => (
                  <button
                    aria-pressed={k === tab}
                    onClick={() => go(k)}
                    key={k}
                  >
                    {k === "main" ? (
                      cad ? (
                        <Box />
                      ) : (
                        <MonitorPlay />
                      )
                    ) : k === "check" ? (
                      <ListChecks />
                    ) : k === "photo" ? (
                      <Camera />
                    ) : k === "ref" ? (
                      <Focus />
                    ) : cad ? (
                      <FileBox />
                    ) : (
                      <Film />
                    )}
                    {n}
                  </button>
                ))}
              </div>
            )}
            <span className="right">
              <small>R{p.v}</small>
              <span className={"state " + (ready && !dirty ? "good" : "")}>
                {loading ? (
                  <RefreshCcw className="spin" />
                ) : ready && !dirty ? (
                  <CheckCheck />
                ) : (
                  <CircleDashed />
                )}
                {dirty ? "有更改" : states[p.status]}
              </span>
            </span>
          </div>
          {tab === "production" && <EntryCases preview={showDirector} />}
          {mode === "引导" && (
            <nav className="entryGuide" aria-label="项目引导">
              <span>
                <Compass /> {cad ? "工业资产" : "技术视频"}
              </span>
              {[
                cad ? ["engineering", "核对尺寸"] : ["film", "编辑分镜"],
                [
                  "main",
                  ready && !dirty
                    ? cad
                      ? "查看模型"
                      : "查看成片"
                    : "生成设置",
                ],
                ["check", cad ? "几何回读" : "成片检查"],
                ["handoff", "复核交接"],
              ].map(([key, label], i) => (
                <React.Fragment key={key}>
                  {i > 0 && <ChevronRight />}
                  <button
                    aria-current={tab === key ? "step" : undefined}
                    onClick={() => go(key)}
                  >
                    <b aria-hidden="true">0{i + 1}</b>
                    {label}
                  </button>
                </React.Fragment>
              ))}
            </nav>
          )}
          {!extended && !pro && !review && (
            <div className="guide">
              <MousePointer2 />
              {ready && !dirty
                ? "已生成。请打开检查页，核对" +
                  (cad ? "孔位与单位" : "原文与配音") +
                  "，再导出。"
                : cad
                  ? "对照原图录入尺寸，点击生成模型。示例尺寸可以替换。"
                  : "选择一镜，改写画面文字或送读稿，再生成视频。"}
              <button onClick={() => ask(help[0])}>
                带我看
                <ArrowRight />
              </button>
            </div>
          )}
          <div className="scene" id="scene">
            {extended ? (
              <Suspense
                fallback={<div className="missing">正在打开工作区…</div>}
              >
                {tab === "production" ? (
                  <Production
                    previous={productionView}
                    seed={advisorSeed}
                    clearSeed={() => setAdvisorSeed("")}
                    reload={() => open(p.pid)}
                    p={p}
                    mode={mode}
                    key={p.pid + ":" + p.v + ":" + mode}
                    dirty={dirty}
                    go={go}
                    send={send}
                  />
                ) : tab === "workshop" ? (
                  <Workshop
                    key={p.pid + ":" + p.v + ":" + toolEpoch}
                    p={p}
                    dirty={dirty}
                    locked={lock}
                    open={open}
                    apply={(obj) => {
                      if (!lock && cad) {
                        patch({ params: { ...d.params, ...obj }, pins: {} });
                        go("main");
                      }
                    }}
                    resume={(pos) => {
                      go("main");
                      if (cad) {
                        point(pos.target);
                        window.setTimeout(
                          () =>
                            document
                              .getElementById(pos.target)
                              ?.querySelector("input")
                              ?.focus(),
                          150,
                        );
                      } else {
                        select(
                          Math.max(
                            0,
                            d.shots.findIndex((x) => x.id === pos.target),
                          ),
                        );
                        window.setTimeout(() => {
                          if (player.current)
                            player.current.currentTime = pos.seconds;
                        }, 180);
                      }
                      tell(pos.todo);
                    }}
                  />
                ) : tab === "desk" ? (
                  <Desk
                    key={p.pid + ":" + p.v}
                    p={p}
                    d={d}
                    locked={lock}
                    dirty={dirty}
                    open={open}
                    archived={!!items.find((x) => x.pid === p.pid)?.archived}
                    refresh={refresh}
                    onSubmit={async () => {
                      const v = await api("p/" + p.pid);
                      if (saved.current !== p.pid) return;
                      if (v.v === p.v)
                        set((old) =>
                          old && old.pid === v.pid && old.v === v.v ? v : old,
                        );
                      else warn("已有新修订，请重新打开项目核对");
                    }}
                    apply={(x) => {
                      patch(x);
                      go("main");
                    }}
                  />
                ) : tab === "handoff" ? (
                  <DockSurface name="workspace" title="交接面板" scope={"handoff." + d.kind}>
                    <DockPanel title="交接复核">
                      <Handoff
                        key={p.pid + ":" + p.v}
                        p={p}
                        d={d}
                        locked={lock || dirty}
                        open={open}
                      />
                    </DockPanel>
                  </DockSurface>
                ) : tab === "film" ? (
                  <EditFilm
                    key={p.pid + ":" + p.v}
                    p={p}
                    d={d}
                    idx={idx}
                    locked={lock}
                    apply={patch}
                    open={open}
                    select={(n) => {
                      stop();
                      select(n);
                    }}
                  />
                ) : (
                  <Industrial
                    key={p.pid + ":" + p.v}
                    p={p}
                    d={d}
                    locked={lock}
                    apply={(x) => {
                      patch(x);
                      go("main");
                    }}
                  />
                )}
              </Suspense>
            ) : cad && tab === "ref" ? (
              reference
            ) : tab === "check" ? (
              <Quality p={p} go={(n) => go("main", n)} />
            ) : !ready ? (
              missing
            ) : cad && tab === "photo" ? (
              <Photo
                key={p.pid + p.v}
                p={p}
                locked={lock || dirty}
                onUse={send}
              />
            ) : cad ? (
              tab === "drawing" ? (
                <img
                  className="drawing"
                  src={file("drawing.svg")}
                  alt="标称尺寸图"
                />
              ) : (
                <Viewport
                  selected={
                    feature.startsWith("hole-")
                      ? Number(feature.slice(5))
                      : undefined
                  }
                  key={p.pid + p.v}
                  url={file("model.glb")}
                  report={r}
                  send={(img) => {
                    if (!review && !dirty) send(img);
                    else warn("请切换工作室并先保存和生成更改");
                  }}
                />
              )
            ) : (
              <div className="screen">
                <video
                  ref={player}
                  key={file(tab === "clip" ? s.id : "movie")}
                  src={file(tab === "clip" ? s.id + ".mp4" : "movie.mp4")}
                  controls
                  playsInline
                  preload="auto"
                  poster={tab === "main" ? file("poster.jpg") : undefined}
                  onLoadedMetadata={(e) => {
                    if (tab === "main" && idx)
                      e.currentTarget.currentTime =
                        r.shots[idx].start_frame / r.fps;
                  }}
                  onTimeUpdate={(e) => {
                    if (
                      tab !== "main" ||
                      e.currentTarget.paused ||
                      dirty ||
                      intent
                    )
                      return;
                    const n = r.shots.findIndex(
                      (x: any) =>
                        e.currentTarget.currentTime * r.fps < x.end_frame,
                    );
                    if (n >= 0 && n !== idx) {
                      select(n);
                      stop();
                    }
                  }}
                />
              </div>
            )}
            {!extended &&
              dirty &&
              tab !== "check" &&
              tab !== "ref" &&
              ready && <span className="old">预览 R{p.v} · 未含草稿</span>}
          </div>
          {extended ? null : cad ? (
            <div className="metrics">
              {r ? (
                <>
                  <div>
                    <Layers3 />{" "}
                    <span>
                      实体尺寸 · mm<b>{r.dimensions_mm.join(" × ")}</b>
                    </span>
                  </div>
                  <div>
                    <Boxes />
                    <span>
                      体积 · cm³<b>{(r.volume_mm3 / 1000).toFixed(3)}</b>
                    </span>
                  </div>
                  <div>
                    <CircleCheck />
                    <span>
                      STEP 回读<b>标称几何一致</b>
                    </span>
                  </div>
                  <button className="more" onClick={() => go("check")}>
                    查看报告
                    <ArrowUpRight />
                  </button>
                </>
              ) : (
                <p>单位 mm · 仅用于几何核查与外观展示</p>
              )}
            </div>
          ) : (
            <div className="timeline">
              <div className="subline">
                <b>
                  <Layers3 />
                  分镜序列
                </b>
                <span>
                  {d.shots.length} 镜{" "}
                  {r ? " / " + r.seconds.toFixed(2) + " s · 24 fps" : ""}
                </span>
                {r && (
                  <span>
                    {r.audio ? "本地旁白" : "无声"} · 复用 {r.reused.length} 镜
                  </span>
                )}
              </div>
              <div className="clips">
                {d.shots.map((s, n) => (
                  <button
                    aria-pressed={idx === n}
                    key={s.id}
                    onClick={() => go(tab === "clip" ? "clip" : "main", n)}
                  >
                    <small>
                      {s.id} {s.locked && <LockKeyhole />}
                      <span>
                        {r ? (r.shots[n].frames / 24).toFixed(2) + "s" : ""}
                      </span>
                    </small>
                    <span>{s.title}</span>
                    <i />
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
        <div className="assistant">
          {intent && (
            <div className="suggest">
              <div className="line">
                <Sparkles />
                <strong>{intent.title}</strong>
                <button aria-label="朗读" onClick={speak}>
                  <Volume2 />
                </button>
                {(intent.set || intent.heat) && (
                  <button
                    className="primary"
                    disabled={lock || !!(intent.heat && dirty)}
                    onClick={apply}
                  >
                    {intent.set ? "填入草稿" : "确认修订"}
                  </button>
                )}
                <button
                  aria-label="停止"
                  onClick={() => {
                    hush();
                    stop();
                  }}
                >
                  <Square />
                </button>
              </div>
              <RequestReview
                text={cmd}
                data={d}
                items={items}
                busy={lock || !!resumeDraft || !!proposal}
                select={ask}
                transfer={transferCamera}
              />
              <div className="samples">
                {choices.map((x) => (
                  <button
                    key={x.id}
                    onClick={() => {
                      remember(`ws.${d.kind}`, x.id);
                      targetRun(p.pid, null);
                      window.history.replaceState(null, "", location.pathname);
                      if (tab === "workshop") tabTo("production");
                      const epoch = generation.current;
                      window.setTimeout(() => {
                        if (
                          currentAdvice(
                            epoch,
                            generation.current,
                            !document.hidden,
                            p.pid,
                            saved.current,
                          )
                        )
                          go("workshop");
                      }, 25);
                    }}
                  >
                    {x.title} <ArrowUpRight />
                  </button>
                ))}
                {!choices.length && cad && /棚拍|产品摄影/.test(cmd) && (
                  <button onClick={() => go("photo")}>前往棚拍预览</button>
                )}
                {!choices.length &&
                  help.map((q) => (
                    <button key={q} onClick={() => ask(q)}>
                      {q}
                    </button>
                  ))}
              </div>
            </div>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              ask(cmd);
            }}
          >
            <button
              type="button"
              title="查看可用指令"
              aria-label="指令示例"
              onClick={() => ask(help[0])}
            >
              <Sparkles />
            </button>
            <input
              aria-label="镜证助手"
              ref={prompt}
              value={cmd}
              placeholder={"问镜证助手，试试「" + help[1] + "」"}
              onChange={(e) => {
                generation.current++;
                suggest([]);
                type(e.target.value);
                plan(undefined);
                mark("");
              }}
            />
            <kbd>{command} K</kbd>
            <button aria-label="发送指令" type="submit" disabled={!cmd.trim()}>
              <ArrowRight />
            </button>
          </form>
        </div>
      </main>
      <DockSurface
        name="inspector"
        scope={d.kind}
        active={!extended}
        title={cad ? "零件属性" : "分镜属性"}
      >
        <section className="inspector" aria-label="属性检查器">
          <div className="bar">
            <b>
              <SlidersHorizontal />
              {cad ? "零件属性" : "分镜属性"}
            </b>
            {review ? (
              <small>只读</small>
            ) : (
              <button
                title="保存版本 ⌘S"
                disabled={!dirty || busy || loading}
                onClick={() => save(false)}
              >
                <Save />
                保存
              </button>
            )}
          </div>
          <DockPanel title="编辑参数"><div className="scroll" id="inspect">
            <fieldset disabled={lock}>
              {pro && (
                <label className="titleField">
                  项目名称
                  <input
                    value={d.title}
                    maxLength={18}
                    onChange={(e) => patch({ title: e.target.value })}
                  />
                </label>
              )}
              {cad ? (
                <>
                  <h3>
                    标称尺寸 <small>mm</small>
                  </h3>
                  {Object.keys(d.params)
                    .filter((k) => labels[k])
                    .map((k) => (
                      <label key={k} id={k} className="dim">
                        <span>
                          {tab === "ref" ? (d.pins[k] ? "✓ " : "○ ") : ""}
                          {labels[k]}
                        </span>
                        <span className="number">
                          <input
                            id={"value-" + k}
                            type="number"
                            step={
                              ["hole_count", "rows"].includes(k) ? "1" : ".001"
                            }
                            value={d.params[k] ?? ""}
                            onFocus={() => point(k)}
                            onChange={(e) =>
                              field(
                                k,
                                e.target.value === ""
                                  ? null
                                  : Number(e.target.value),
                              )
                            }
                          />
                          <small>
                            {["hole_count", "rows"].includes(k) ? "个" : "mm"}
                          </small>
                        </span>
                      </label>
                    ))}
                  <button
                    type="button"
                    className="compare full"
                    onClick={() => go("ref")}
                  >
                    <Focus />
                    对照原图
                    {d.reference
                      ? " · " +
                        Object.keys(d.pins).length +
                        "/" +
                        dimensions.length
                      : ""}
                  </button>
                  <div className="hint">
                    <FileCheck2 />
                    <div>
                      <b>直通孔 · {kinds[d.params.kind]}</b>
                      <p>回读只验证输入尺寸。请另行核对原图、公差与材料。</p>
                    </div>
                  </div>
                </>
              ) : (
                <>
                  <div className="subline">
                    <b>
                      {s.id} · {s.locked ? "内容已锁定" : "编辑分镜"}
                    </b>
                    <button
                      disabled={dirty}
                      onClick={() => modify({ locked: !s.locked })}
                    >
                      {s.locked ? <LockKeyhole /> : <LockKeyholeOpen />}
                      {s.locked ? "解锁" : "锁定"}
                    </button>
                  </div>
                  <blockquote>
                    <b>
                      <BookOpen />
                      {s.source}
                    </b>
                    {s.quote}
                  </blockquote>
                  <fieldset disabled={s.locked || p.data.shots[idx].locked}>
                    <label>
                      小标题
                      <input
                        maxLength={18}
                        value={s.title}
                        onChange={(e) => modify({ title: e.target.value })}
                      />
                    </label>
                    <label>
                      画面文字
                      <textarea
                        rows={3}
                        maxLength={80}
                        value={s.text}
                        onChange={(e) => modify({ text: e.target.value })}
                      />
                    </label>
                    <label>
                      送读稿
                      <textarea
                        rows={3}
                        maxLength={100}
                        value={s.narration}
                        onChange={(e) => modify({ narration: e.target.value })}
                      />
                    </label>
                    {s.asset ? (
                      <button
                        onClick={() =>
                          modify({ asset: "", in_frame: 0, motion: "auto" })
                        }
                      >
                        <X />
                        移除插片 · {s.asset.slice(0, 8)}
                      </button>
                    ) : (
                      <label className="upload">
                        <ImagePlus />
                        加入图片或 MP4 插片
                        <input
                          type="file"
                          accept=".png,.jpg,.jpeg,.webp,.mp4"
                          onChange={(e) => addAsset(e.target.files?.[0])}
                        />
                      </label>
                    )}
                  </fieldset>
                </>
              )}
            </fieldset>
          </div>
          </DockPanel>
          {!cad && (
            <DockPanel title="全片设置">
              <fieldset disabled={lock} className="filmOptions">
                  {d.heat && (
                    <div className="heat" id="heat">
                      <h3>
                        冷侧热容流率 <small>kW/K</small>
                      </h3>
                      <div className="choose">
                        {[1, 2].map((num) => (
                          <button
                            key={num}
                            disabled={dirty || d.heat === num}
                            aria-pressed={num === d.heat}
                            onClick={() => show("heat")}
                          >
                            {num} · 出口 {30 + 20 / num} °C
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                  <h3>全片设置</h3>
                  <div className="choose">
                    {["graphite", "paper"].map((key, i) => (
                      <button
                        key={key}
                        aria-pressed={key === d.theme}
                        onClick={() => patch({ theme: key })}
                      >
                        {i ? "浅纸" : "深石墨"}
                      </button>
                    ))}
                  </div>
                  <button
                    className="full"
                    onClick={() => patch({ voice: !d.voice })}
                  >
                    {d.voice ? <Volume2 /> : <VolumeX />}
                    {d.voice ? "使用本地中文旁白" : "无声预演"}
                  </button>
              </fieldset>
            </DockPanel>
          )}
          <DockPanel title="草稿与交付">
          <div className="cta">
            {!review && (
              <DraftBar
                undo={stack.current.past.length > 0 && !busy}
                redo={stack.current.future.length > 0 && !busy}
                move={move}
                save={downloadDraft}
              />
            )}
            {p.error && <p className="warning">{p.error}</p>}
            {p.flags.length > 0 && (
              <button className="warning" onClick={() => go("check")}>
                <TriangleAlert />
                {p.flags.length} 处待复核
              </button>
            )}
            {review ? (
              <button className="primary full" onClick={() => go("check")}>
                检查本版
              </button>
            ) : ready && !dirty ? (
              <button className="primary full" onClick={() => show("exports")}>
                <Archive />
                下载{cad ? "资产" : "视频"}工程
              </button>
            ) : (
              <button
                className="primary full"
                disabled={lock}
                onClick={() => save(true)}
              >
                {loading ? <RefreshCcw className="spin" /> : <Play />}
                {loading
                  ? "本机处理中"
                  : (dirty ? "保存并" : "") + (cad ? "生成模型" : "生成视频")}
              </button>
            )}
          </div>
          </DockPanel>
        </section>
      </DockSurface>
      <footer>
        <span>
          <i />
          本地工作区
        </span>
        <span>{cad ? "Open CASCADE · STEP / GLB" : "FFmpeg · 1280 × 720"}</span>
        <span>仅供审阅</span>
        <span>FrameTrace {VERSION}</span>
      </footer>
      {!modal && modalError}
      {note && (
        <div className="toast" role="status">
          {note}
        </div>
      )}
      {modal && (
        <Modal
          key={modal}
          title={
            (
              {
                director: "制作管线",
                specialist: "专项复核",
                reviewEvidence: "专项复核 · 审片依据",
                aceMusic: "专项复核",
                keys: "键盘快捷键",
                appearance: "界面偏好",
                jump: "快速前往",
                new: "新建项目",
                history: "修订记录",
                list: "项目库",
                discard: "离开未保存的草稿？",
                heat: "确认关联修改",
                exports: "导出 · R" + p.v,
                help: "本地工作区指南",
              } as any
            )[modal] || "恢复旧版本"
          }
          close={() => {
            show("");
            warn("");
          }}
        >
          {modalError}
          {(modal === "specialist" || modal === "reviewEvidence" || modal === "aceMusic") && <React.Suspense fallback={<p role="status">正在打开专项复核…</p>}>
            <Specialist
              locate={cad || dirty ? undefined : (group) => {
                pinReview(p, group, () => show("reviewEvidence"));
                show("");
                go("film");
              }}
              key={p.pid + "-" + p.v}
              pid={p.pid}
              v={p.v}
              dirty={dirty}
              startAtMusic={modal === "aceMusic"}
              startAtReview={modal === "reviewEvidence"}
            />
          </React.Suspense>}
          {modal === "director" && (
            <Director
              initialBrief={casePreview}
              p={p}
              blocked={!!(dirty || busy || review)}
              accept={(v) => {
                reset();
                load(v);
                void refresh();
              }}
            />
          )}
          {modal === "keys" && <Shortcuts />}
          {modal === "appearance" && <Appearance {...appearance} />}
          {modal === "jump" && (
            <QuickJump
              items={destinations}
              kind={p.data.kind}
              openTool={(id) => {
                remember(`ws.${p.data.kind}`, id);
                if (location.hash)
                  window.history.replaceState(null, "", location.pathname);
                targetRun(p.pid, null);
                show("");
                remount((n) => n + 1);
                go("workshop");
              }}
            />
          )}
          {modal === "new" && <NewForm busy={busy} create={newItem} />}
          {modal === "list" && (
            <>
              <button
                className="primary"
                disabled={review}
                onClick={() => protect(() => show("new"))}
              >
                <Plus />
                新建项目
              </button>
              {projects}
              <button onClick={() => showDirector()}>
                <Workflow />
                制作管线
              </button>
              <button
                onClick={() => {
                  show("");
                  go("desk");
                }}
              >
                项目台
              </button>
              <button onClick={() => show("appearance")}>
                <Contrast />
                界面偏好
              </button>
              <button onClick={() => show("help")}>使用说明</button>
              <button onClick={() => show("keys")}>快捷键</button>
            </>
          )}
          {modal === "history" && history}
          {modal === "exports" && (
            <>
              {!ready ? (
                <p>此版尚无输出。请先生成或从修订记录取回之前的工程。</p>
              ) : (
                <>
                  <p>
                    {dirty
                      ? "草稿尚未保存，这里下载的是已生成的版本。"
                      : "文件保存在本机。工程内含原文摘录、素材或零件参数，外发前请检查授权。"}
                  </p>
                  <Audience value={audience} set={setAudience} />
                  <div className="exports">
                    {exportButton("bundle.zip", "完整工程 · ZIP")}
                    {(cad
                      ? [
                          ["model.step", "STEP 实体"],
                          ["model.glb", "GLB 模型"],
                          ["drawing.svg", "SVG 尺寸图"],
                          ["parameters.json", "参数 JSON"],
                          ["inspection.json", "检查报告"],
                        ]
                      : [
                          ["movie.mp4", "MP4 成片"],
                          ...(r?.deliverables || []).map((id: string) => [
                            id,
                            (
                              {
                                "cuts.csv": "场记单",
                                "contact.jpg": "接触表",
                                "narration.wav": "旁白 WAV",
                                "chapters.vtt": "章节索引",
                                "captions.vtt": "网页字幕",
                              } as Record<string, string>
                            )[id] || id,
                          ]),
                          ["captions.srt", "字幕 SRT"],
                          ["script.md", "原文与脚本"],
                          ["quality.json", "检查报告"],
                        ]
                    ).map(([n, label]) => (
                      <React.Fragment key={n}>
                        {exportButton(n, label)}
                      </React.Fragment>
                    ))}
                  </div>
                </>
              )}
              <button onClick={() => show("history")}>
                <History />
                查看其他版本
              </button>
            </>
          )}
          {modal === "heat" && (
            <>
              <p>
                维持换热量 20 kW 和入口 30 °C。热容流率由 {d.heat} 变为{" "}
                {3 - d.heat!} kW/K。将更新 S03 和 S04
                的画面、旁白、字幕与推导。前两镜保持不变。
              </p>
              <button
                disabled={lock}
                className="primary"
                onClick={() => operation("heat/" + (3 - d.heat!))}
              >
                创建修订
              </button>
            </>
          )}
          {modal.startsWith("restore") && (
            <>
              <p>
                从 R{modal.slice(7)}{" "}
                复制一份新修订，保留当前版本及全部文件。生成后可重新核验。
              </p>
              <button
                className="primary"
                onClick={() => operation("restore/" + modal.slice(7))}
              >
                确认恢复
              </button>
            </>
          )}
          {modal === "discard" && (
            <>
              <p>丢弃后无法找回这次输入。已保存的修订不受影响。</p>
              <button onClick={() => show("")}>继续编辑</button>
              <button
                onClick={() => {
                  if (!forgetSession(revisionKey(p)))
                    tell("无法清除浏览器暂存，重新打开时请核对旧草稿");
                  stack.current = { past: [], future: [] };
                  edit(p.data);
                  show("");
                  pending.current();
                }}
              >
                丢弃草稿并继续
              </button>
            </>
          )}
          {modal === "help" && (
            <>
              <h3>工业资产</h3>
              <p>
                先选零件类型。按原图输入毫米尺寸，生成后拖动或缩放模型，检查孔位。相机保存当前视角，「用于讲解」会创建独立的图文工程。可手工录入参数，或导入镜证原始
                SVG 和尺寸 JSON。
              </p>
              <h3>技术视频</h3>
              <p>
                导入短讲义，逐镜编辑。锁定只保护内容字段，标题与母版会影响全片。改动解锁状态后先保存。插片使用无声代理，限
                40 MB，最长取前 120 秒。
              </p>
              <h3>镜证助手</h3>
              <p>
                {command} ⇧ K 快速前往项目或功能。制作中心按 / 搜索工具。
                {command} K 聚焦助手。试试孔数改为 6、查看质检、第 4 镜。Esc
                停止提示和朗读。支持有限中英文命令，未启用麦克风或外部模型。
                {command} S 保存。审阅模式只读查看。
              </p>
              <h3>项目台与制作</h3>
              <p>
                使用左栏的工业工程、精剪制作或复核交接，也可以输入「工程」「精剪」「交接」「项目台」。项目台的版本与草稿支持暂存后跨窗口三方合并。保存到较新的版本前，请先核对影响。
              </p>
              <p>
                工作区备份只用于可信的私人资料，先停服，使用 python -m
                frametrace.vault 命令，详细操作见源码说明。
              </p>
            </>
          )}
        </Modal>
      )}
    </div>
  );
}
protectComposition(window);
createRoot(document.getElementById("root")!).render(<App />);
