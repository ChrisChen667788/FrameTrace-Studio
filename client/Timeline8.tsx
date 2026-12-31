import { ReviewPins, useMasterProof } from "./ReviewPins";
import { useEditKeys, EditKeyBindings } from "./EditKeyBindings";
import { composing, editKey, displayKey } from "./EditKeys";
import { useTrackPlace } from "./useTrackPlace";
import { frameStamp } from "./timecode";
import { TimecodeField } from "./CutBrowser";
import type { Stroke } from "./InkDeck";
import {
  useState,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  memo,
} from "react";
import {
  useShuttle,
  ShuttleControls,
  useSourceFrame,
} from "./TimelineTransport";
import { api, Project, Shot, fileURL } from "./model";
import {
  Scissors,
  Keyboard,
  SkipBack,
  SkipForward,
  StepBack,
  StepForward,
  Layers3,
  Clapperboard,
  FileText,
  CircleAlert,
  Lock,
  Undo2,
  Redo2,
  Magnet,
  ArrowLeft,
  ArrowRight,
  RefreshCcw,
  Film,
  Box,
  BookOpen,
  Mic,
  Combine,
  Check,
  ZoomIn,
  ZoomOut,
  Scan,
  Plus,
  Trash2,
} from "lucide-react";
import "./timeline8.css";

import { CurveDeck, update, type Key } from "./CurveDeck";
export type Cut = {
  ink?: Stroke[];
  keys?: Record<string, Key[]>;
  locks?: string[];
  transition?: { kind: string; frames: number };
  memo?: Record<string, string>;
  id: string;
  source: string;
  start: number;
  frames: number;
  offset: number;
  locked: boolean;
  shot: Shot;
  claim: string;
  object: string;
  voices: string[];
};
export type Edit = {
  stroke?: Stroke | null;
  track?: string;
  note?: string;
  state?: boolean;
  channel?: string;
  value?: number | null;
  ease?: string;
  handles?: number[];
  kind?: string;
  frames?: number;
  in?: number;
  out?: number;
  action:
    | "手绘"
    | "关键帧"
    | "批注"
    | "转场"
    | "轨锁"
    | "插镜"
    | "修剪"
    | "移动"
    | "拆镜"
    | "锁定"
    | "合镜"
    | "删除";
  id: string;
  position?: number;
  frame?: number;
};
type Slate = {
  cuts: Cut[];
  frames: number;
  claims: Record<string, { quote: string; source: string }>;
  voices: Record<string, { text: string }>;
  objects: Record<string, { asset: string; motion: string }>;
  independent: boolean;
  goal: string;
  audience: string;
};
type History = {
  signature: string;
  document: Slate;
  token: string;
  head: string;
  ops: Edit[];
};
type Props = { p: Project; locked: boolean; onRun: (rid: string) => void };
const lanes = ["镜头", "对象", "旁白", "知识"];
const glyphs = [Film, Box, Mic, BookOpen];
const clamp = (n: number, lo: number, hi: number) =>
  Math.max(lo, Math.min(hi, n));
const clock = (f: number) => frameStamp(f);
// Linked cuts partition the sequence without gaps. Search sorted start frames.
function findIndex(cuts: Cut[], f: number) {
  let lo = 0,
    hi = cuts.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (cuts[mid].start <= f) lo = mid + 1;
    else hi = mid;
  }
  return Math.max(0, lo - 1);
}

const at = (cuts: Cut[], f: number) => cuts[findIndex(cuts, f)];
function nearestIndex(cuts: Cut[], f: number) {
  const i = findIndex(cuts, f);
  return i + 1 < cuts.length && cuts[i + 1].start - f < f - cuts[i].start
    ? i + 1
    : i;
}

function preview(cuts: Cut[], e: Edit, step: number) {
  const next = cuts.map((c) => ({ ...c })),
    i = next.findIndex((c) => c.id === e.id),
    item = next[i];
  if (!item || item.locked) throw Error("该镜头已锁定，不能编辑");
  if (step > 500) throw Error("每份草剪限 500 条编辑指令");
  update(next, i, e, step);
  if (e.action === "移动") {
    next.splice(i, 1);
    next.splice(e.position! - 1, 0, item);
  }
  if (e.action === "拆镜") {
    const f = e.frame!;
    if (f <= 0 || f >= item.frames || cuts.length >= 240)
      throw Error("请移到镜头内部拆分，最多 240 镜");
    next.splice(i + 1, 0, {
      ...item,
      id: item.id + "-" + step,
      start: item.start + f,
      offset: item.offset + f,
      frames: item.frames - f,
    });
    item.frames = f;
  }
  if (e.action === "锁定") item.locked = true;
  if (e.action === "合镜") {
    const b = next[i + 1];
    if (
      !b ||
      b.locked ||
      b.source !== item.source ||
      b.claim !== item.claim ||
      item.offset + item.frames !== b.offset
    )
      throw Error("只可合并同源相邻且未锁片段");
    item.frames += b.frames;
    next.splice(i + 1, 1);
  }
  if (e.action === "删除") {
    if (next.length === 1) throw Error("请至少保留一个镜头");
    next.splice(i, 1);
  }
  let f = 0;
  for (const x of next) {
    if ((x.locked || x.locks?.length) && x.start !== f)
      throw Error("此操作将移动已锁镜头 " + x.id);
    x.start = f;
    f += x.frames;
  }
  function positions(xs: Cut[]) {
    let n = 0;
    return new Map(
      xs.map((c) => {
        const start = n;
        n += c.frames - (c.transition?.frames || 0);
        return [c.id, start];
      }),
    );
  }
  const prior = positions(cuts),
    after = positions(next);
  if (
    cuts.some(
      (c) =>
        (c.locked || c.locks?.length) && prior.get(c.id) !== after.get(c.id),
    )
  )
    throw Error("转场或波纹影响锁定轨道");
  return next;
}
export default function Timeline8({ p, locked, onRun }: Props) {
  const keys = useEditKeys();
  const prevKey = displayKey(keys.ArrowLeft),
    nextKey = displayKey(keys.ArrowRight);
  const path = "studio/" + p.pid + "/" + p.v + "/";
  const [data, setData] = useState<History>(),
    [busy, setBusy] = useState(true),
    [loaded, setLoaded] = useState(false),
    [writing, setWriting] = useState(false),
    [error, fail] = useState(""),
    [note, tell] = useState("");
  const [undo, setUndo] = useState<Cut[][]>([]),
    [redo, setRedo] = useState<{ cuts: Cut[]; edit: Edit }[]>([]),
    [changes, setChanges] = useState<Edit[]>([]);
  const [frame, jump] = useState(0),
    [lane, inspect] = useState(0),
    [zoom, scale] = useState(1),
    [snap, toggle] = useState(true),
    [help, showHelp] = useState(false),
    [width, measure] = useState(340);
  const [left, scrollFrom] = useState(0);
  const [ghost, drop] = useState<number>(),
    [goal, setGoal] = useState("观众应能从原文复核演示结论"),
    [target, setTarget] = useState(0),
    [draft, setDraft] = useState(""),
    [audience, choose] = useState("内部审片");
  const viewport = useRef<HTMLDivElement>(null),
    strip = useRef<HTMLDivElement>(null),
    video = useRef<HTMLVideoElement>(null);
  const drag = useRef<{ id: string; start: number; moving: boolean } | null>(
    null,
  );
  const timeline = useRef<HTMLDivElement>(null);
  const ticket = useRef(0);
  const recent = async (k: string) =>
    (await api(path + "history?op=" + k))[0]?.rid;
  async function reload() {
    shuttle.clear();
    const v = ++ticket.current;
    setBusy(true);
    setLoaded(false);
    fail("");
    tell("");
    try {
      const [rid, head] = await Promise.all([recent("n045"), recent("n046")]);
      const [base, alt] = await Promise.all([
        rid && api(path + "runs/" + rid),
        head && api(path + "runs/" + head),
      ]);
      if (v !== ticket.current) return;
      setLoaded(true);
      if (!base) {
        setData(undefined);
        return;
      }
      const token = base.result.data.sha256;
      const valid = alt && alt.inputs.token === token;
      setData({
        document: (valid ? alt : base).result.data.document,
        signature: (valid ? alt : base).result.data.sha256,
        ops: valid ? alt.result.data.ops || alt.inputs.ops : [],
        token,
        head: head || "",
      });
      setChanges([]);
      setUndo([]);
      setRedo([]);
      jump(0);
      if (alt && !valid) tell("旧编辑属于另一草剪，已载入新基线");
    } catch (e) {
      if (v === ticket.current) fail((e as Error).message);
    } finally {
      if (v === ticket.current) setBusy(false);
    }
  }
  useEffect(() => {
    void reload();
    return () => {
      ticket.current++;
    };
  }, [path]);
  const doc = data?.document,
    cuts = doc?.cuts || EMPTY,
    total = doc?.frames || 0;
  const f = clamp(frame, 0, total - 1),
    index = findIndex(cuts, f),
    c = cuts[index];
  const shuttle = useShuttle(f, total, jump);
  const { start: inPoint, end: outPoint } = shuttle.marks;
  function dragTo(n?: number) {
    drop(n == null ? undefined : at(cuts, n).start);
  }
  function reorder(id: string, n: number) {
    const to = findIndex(cuts, n);
    if (cuts[to].id !== id) apply({ action: "移动", id, position: to + 1 });
  }
  const controller = useRef({ go, reorder, pos, inspect, drop: dragTo, drag });
  useLayoutEffect(() => {
    controller.current = { go, reorder, pos, inspect, drop: dragTo, drag };
  });
  const prepared = useMemo(() => cuts.map((x) => prepare(x, doc!)), [doc]);
  const off = busy || locked;
  const laneFrame = useTrackPlace(
    data && total ? "ft.track." + path + data.signature : "",
    f,
    lane,
    total,
    zoom,
    snap,
    left,
    (x) => {
      inspect(x.lane);
      jump(x.positions[x.lane]);
      scale(x.zoom);
      toggle(x.snap);
      requestAnimationFrame(() => {
        if (viewport.current && x.left <= viewport.current.scrollWidth) {
          viewport.current.scrollLeft = x.left;
          scrollFrom(viewport.current.scrollLeft);
        }
      });
    },
    back,
    changes.length > 0,
    tell,
  );
  const lastZoom = useRef(zoom);
  const orig = p.report?.shots?.find((s: { id: string }) => s.id === c?.source);
  const sourceFrame = orig && c ? orig.start_frame + c.offset + f - c.start : 0;
  const seekPreview = useSourceFrame(video, sourceFrame);
  const hasOriginal = !!orig && !doc?.independent;
  const proof = useMasterProof(p, hasOriginal, "movie.mp4", "rough");
  useLayoutEffect(() => {
    const el = viewport.current;
    if (!el) return;
    const observer = new ResizeObserver(() => measure(el.clientWidth));
    observer.observe(el);
    return () => observer.disconnect();
  }, [!!c]);
  useLayoutEffect(() => {
    const el = viewport.current;
    if (!el || !strip.current || !total) return;
    const x = (strip.current.offsetWidth * f) / total;
    if (
      lastZoom.current !== zoom ||
      x < el.scrollLeft ||
      x > el.scrollLeft + el.clientWidth - 2
    ) {
      el.scrollLeft = x - el.clientWidth / 2;
      scrollFrom(el.scrollLeft);
    }
    lastZoom.current = zoom;
  }, [f, total, zoom, width]);
  function go(n: number) {
    shuttle.stop();
    jump(clamp(n, 0, total - 1));
  }
  function setCuts(xs: Cut[]) {
    shuttle.clear();
    const last = xs.at(-1)!;
    setData(
      (prev) =>
        prev && {
          ...prev,
          document: {
            ...prev.document,
            cuts: xs,
            frames: last.start + last.frames,
          },
        },
    );
  }
  function apply(e: Edit) {
    if (!data || off) return;
    shuttle.stop();
    fail("");
    tell("");
    try {
      const xs = preview(cuts, e, data.ops.length + changes.length + 1);
      setUndo([...undo, cuts]);
      setRedo([]);
      setChanges([...changes, e]);
      setCuts(xs);
      if (!["手绘", "轨锁", "批注", "关键帧", "转场"].includes(e.action))
        jump(
          xs.find((x) => x.id === e.id)?.start ??
            xs[Math.min(index, xs.length - 1)].start,
        );
    } catch (ex) {
      fail((ex as Error).message);
    }
  }
  function back(forward = false) {
    if (off) return;
    fail("");
    tell("");
    if (forward && redo.length) {
      const r = redo.at(-1)!;
      setUndo([...undo, cuts]);
      setRedo(redo.slice(0, -1));
      setChanges([...changes, r.edit]);
      setCuts(r.cuts);
    } else if (!forward && undo.length) {
      setRedo([...redo, { edit: changes.at(-1)!, cuts }]);
      setUndo(undo.slice(0, -1));
      setChanges(changes.slice(0, -1));
      setCuts(undo.at(-1)!);
    }
  }
  async function save() {
    if (off || !loaded) return;
    shuttle.stop();
    setWriting(true);
    setBusy(true);
    fail("");
    tell("");
    try {
      if (data && ((await recent("n046")) || "") !== data.head)
        throw Error("另一窗口已保存新剪辑，请重新载入后编辑");
      const r = data
        ? await api(path + "run/n046", "POST", {
            token: data.token,
            head: data.head || "-",
            ops: [...data.ops, ...changes],
          })
        : await api(path + "run/n045", "POST", {
            brief: draft,
            audience,
            goal,
            target,
          });
      await reload();
      tell(data ? "已写入波纹编辑，原片保留" : "已创建草剪");
      onRun(r.rid);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setWriting(false);
      setBusy(false);
    }
  }
  const info = (
    <div className="tl8-feedback" role={error ? "alert" : "status"}>
      {error && <CircleAlert aria-hidden="true" />}
      {error ||
        note ||
        (busy
          ? writing
            ? "正在写入剪辑…"
            : "正在读取时间线…"
          : locked
            ? "当前仅可查阅"
            : changes.length
              ? "预览中 · " + changes.length + " 条修改尚未写入"
              : `拖动标尺定位 · ${prevKey} ${nextKey} 逐帧 · 加 Shift 切镜`)}
    </div>
  );
  const refresh = (
    <button
      type="button"
      disabled={busy}
      aria-label="重新载入时间线"
      title="重新载入时间线"
      onClick={() => {
        if (!changes.length || confirm("放弃未保存的编辑并重新载入？"))
          void reload();
      }}
    >
      <RefreshCcw />
    </button>
  );
  if (!doc || !c) {
    const fromBrief = !!draft.trim();
    const sourceCount = p.report?.shots?.length;
    const validDuration =
      Number.isInteger(target) && target >= 0 && target <= 1800;
    return (
      <div className="tl8">
        <div className="tl8-row">
          <b className="tl8-title">
            <Layers3 />
            四轨草剪
          </b>
          {refresh}
        </div>
        {busy || error || locked ? info : null}
        {!busy && loaded && (
          <div className="tl8-setup">
            <div className="tl8-intro">
              <strong>
                {fromBrief ? <FileText /> : <Clapperboard />}
                {fromBrief ? "从讲义建立草剪" : "沿用当前工程"}
              </strong>
              <p>
                {fromBrief
                  ? "将讲义拆成独立镜头。清空讲义可改用当前工程。"
                  : (sourceCount
                      ? "当前工程含 " + sourceCount + " 个镜头。"
                      : "") +
                    "保留原片，关联镜头、对象、旁白和知识。也可以输入讲义，另建独立草剪。"}
              </p>
              <div className="tl8-chipset" aria-label="四轨草剪轨道">
                {lanes.map((l, j) => {
                  const Icon = glyphs[j];
                  return (
                    <span className={"tl8-l" + j} key={l}>
                      <Icon />
                      {l}
                      <small>
                        {
                          [
                            "镜序与转场",
                            "对象与标注",
                            "录音与波形",
                            "原文与依据",
                          ][j]
                        }
                      </small>
                    </span>
                  );
                })}
              </div>
            </div>
            <div className="tl8-fields">
              <label>
                快速讲义 <small>选填</small>
                <textarea
                  rows={3}
                  aria-label="快速讲义"
                  placeholder="输入讲义，或留空使用本项目镜头"
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                />
              </label>
              <label>
                交付目标
                <input
                  aria-label="交付目标"
                  maxLength={260}
                  aria-invalid={!goal.trim()}
                  value={goal}
                  onChange={(e) => setGoal(e.target.value)}
                />
              </label>
              {!goal.trim() && (
                <small role="alert">请填写本片的交付目标。</small>
              )}
              <div className="tl8-row tl8-goal">
                <label>
                  受众
                  <select
                    aria-label="受众"
                    value={audience}
                    onChange={(e) => choose(e.target.value)}
                  >
                    {["内部审片", "学员", "工程师"].map((s) => (
                      <option key={s}>{s}</option>
                    ))}
                  </select>
                </label>
                <label>
                  目标秒数
                  <input
                    aria-label="目标秒数"
                    min={0}
                    max={1800}
                    type="number"
                    aria-invalid={!validDuration}
                    value={target}
                    onChange={(e) => setTarget(+e.target.value)}
                  />
                </label>
                <small>填 0 不限时长</small>
              </div>
              {!validDuration && (
                <small role="alert">目标秒数应为 0 到 1800 之间的整数。</small>
              )}
              <div className="tl8-row tl8-create">
                <small>{fromBrief ? "独立草剪" : "当前工程"} · 24 fps</small>
                <button
                  type="button"
                  className="tl8-commit"
                  disabled={off || !goal.trim() || !validDuration}
                  onClick={save}
                >
                  <Plus />
                  建立四轨
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    );
  }
  function pos(clientX: number, invert = false) {
    const r = strip.current!.getBoundingClientRect();
    const raw = clamp(
      Math.floor(((clientX - r.left) * total) / r.width),
      0,
      total - 1,
    );
    if (snap === invert) return raw;
    const nearest = cuts[nearestIndex(cuts, raw)];
    return (Math.abs(raw - nearest.start) * r.width) / total < 5
      ? nearest.start
      : raw;
  }
  const move = (i: number) => {
    if (i !== index && i >= 0 && i < cuts.length)
      apply({ id: c.id, action: "移动", position: i + 1 });
  };
  const split = () => apply({ id: c.id, action: "拆镜", frame: f - c.start });
  const zoomSelection = () => {
    const span = shuttle.extent || c.frames;
    const next = clamp(2 ** Math.floor(Math.log2((0.8 * total) / span)), 1, 64);
    const middle = (shuttle.extent ? inPoint! : c.start) + span / 2;
    scale(next);
    if (shuttle.extent && (f < inPoint! || f > outPoint!)) go(inPoint!);
    requestAnimationFrame(() => {
      const el = viewport.current;
      if (el) {
        el.scrollLeft = (middle / total) * el.scrollWidth - el.clientWidth / 2;
        scrollFrom(el.scrollLeft);
      }
    });
  };
  const ctrl = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (
      e.defaultPrevented ||
      composing(e.nativeEvent) ||
      (e.target as HTMLElement).closest(
        "input,select,textarea,video,audio,[contenteditable]",
      )
    )
      return;
    const key = editKey(e.nativeEvent, keys);
    const handled = () => {
      // An End/Home jump or shuttle may recycle the focused tile immediately.
      // Retain keyboard navigation on the stable region across window changes.
      if ((e.target as HTMLElement).closest(".tl8-lane button"))
        e.currentTarget.focus({ preventScroll: true });
      e.preventDefault();
      e.stopPropagation();
    };
    // Preserve native Space activation on commands, links and disclosure controls.
    const onTrack =
      e.target === e.currentTarget ||
      (e.target as Element).closest(".tl8-view, .tl8-heads");
    if (onTrack && !e.altKey && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
      if (key === " " && !(e.target as Element).closest(".tl8-heads")) {
        if (!e.repeat) shuttle.playPause();
        return handled();
      }
      if (key === "ArrowUp" || key === "ArrowDown") {
        inspect(
          clamp(lane + (key === "ArrowUp" ? -1 : 1), 0, lanes.length - 1),
        );
        e.currentTarget.focus({ preventScroll: true });
        return handled();
      }
    }
    if (shuttle.shortcut(e, key)) return handled();
    if (e.altKey) return;
    if (key === "?" && !e.metaKey && !e.ctrlKey) showHelp(!help);
    else if (key === "Escape" && help) showHelp(false);
    else if ((e.metaKey || e.ctrlKey) && key.toLowerCase() === "s") {
      if (!e.repeat && changes.length && !off) void save();
    } else if (key === "ArrowLeft" || key === "ArrowRight") {
      const d = key === "ArrowLeft" ? -1 : 1;
      if (e.ctrlKey || e.metaKey) move(index + d);
      else
        go(
          e.shiftKey ? cuts[clamp(index + d, 0, cuts.length - 1)].start : f + d,
        );
    } else if ((e.metaKey || e.ctrlKey) && key.toLowerCase() === "z")
      back(e.shiftKey);
    else if (!e.metaKey && !e.ctrlKey && key.toLowerCase() === "s") {
      if (!e.repeat) split();
    } else if (!e.ctrlKey && !e.metaKey && ["+", "=", "-", "0"].includes(key))
      scale((z) =>
        key === "0" ? 1 : clamp(z * (key === "-" ? 0.5 : 2), 1, 64),
      );
    else if (
      !e.ctrlKey &&
      !e.metaKey &&
      !e.shiftKey &&
      key.toLowerCase() === "z"
    )
      zoomSelection();
    else if (key === "Home") go(0);
    else if (key === "End") go(total - 1);
    else return;
    handled();
  };
  const spacing =
    [
      12, 24, 48, 120, 240, 480, 1200, 2400, 6000, 12000, 24000, 48000, 96000,
      192000,
    ].find((x) => total / x < Math.max(1, width / 62) * zoom) || 192000;
  const uneditable = off || c.locked;
  // One half viewport on each side covers ordinary scrolling between frames.
  const trackWidth = Math.max(1, width * zoom);
  const from = Math.max(
    0,
    Math.floor(((left - width * 0.5) * total) / trackWidth),
  );
  const to = Math.min(
    total,
    Math.ceil(((left + width * 1.5) * total) / trackWidth),
  );
  const firstTick = Math.max(0, Math.floor(from / spacing));
  const lastTick = Math.min(
    Math.ceil(total / spacing),
    Math.ceil(to / spacing),
  );
  const firstCut = findIndex(cuts, from),
    lastCut = findIndex(cuts, to);
  const canTrim =
    !uneditable &&
    !c.locks?.length &&
    !c.ink?.length &&
    !Object.keys(c.keys || {}).length &&
    !c.transition?.frames &&
    !cuts[index - 1]?.transition?.frames &&
    inPoint != null &&
    outPoint != null &&
    inPoint >= c.start &&
    outPoint < c.start + c.frames &&
    shuttle.extent < c.frames;

  return (
    <div
      className="tl8"
      ref={timeline}
      role="region"
      aria-label="四轨时间线"
      tabIndex={0}
      onKeyDown={ctrl}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) shuttle.stop();
      }}
      onPointerDownCapture={(e) => {
        if (!(e.target as Element).closest(".tl8-shuttle")) shuttle.stop();
      }}
    >
      <div className="tl8-row tl8-titlebar">
        <b className="tl8-title">
          <Layers3 />
          四轨剪辑
        </b>
        <small title="总时长 · 分 : 秒 : 帧">
          {cuts.length} 镜 · {clock(total)} · 24 fps
        </small>
        <div className="tl8-actions">
          <button
            type="button"
            aria-label="剪辑快捷键"
            title="剪辑快捷键 · ?"
            aria-expanded={help}
            onClick={() => showHelp(!help)}
          >
            <Keyboard />
          </button>
          {refresh}
        </div>
      </div>
      {help && (
        <div className="tl8-help">
          {[
            ["空格", "在轨道区播放 / 暂停静音草剪"],
            ["↑ / ↓", "在轨道区切换检查轨道"],
            [
              [keys.j, keys.k, keys.l].map(displayKey).join(" / "),
              "反向 / 暂停 / 正向巡帧，连按提速",
            ],
            [
              [keys.i, keys.o].map(displayKey).join(" / "),
              "标记入点 / 出点，含首尾帧",
            ],
            [
              "Shift + " + [keys.i, keys.o].map(displayKey).join(" / "),
              "跳到入点 / 出点",
            ],
            ["Shift + 空格", "循环巡帧"],
            ["Alt + X", "清除选区"],
            [prevKey + " / " + nextKey, "前后逐帧"],
            ["Shift + " + prevKey + " / " + nextKey, "切换镜头"],
            ["⌘ / Ctrl + ← / →", "调整镜序"],
            ["Home / End", "首帧 / 末帧"],
            [displayKey(keys.z), "适配选区或当前镜头"],
            ["+ / − / 0", "放大 / 缩小 / 适配全部"],
            ["输入时码 + Enter", "按时码或帧号定位"],
            ["Shift + 拖标尺", "临时切换磁吸"],
            ["Alt + 单击轨道名", "恢复该轨上次位置"],
            [displayKey(keys.s), "在播放头拆镜"],
            ["⌘ / Ctrl + Z", "撤销 · 加 Shift 重做"],
            ["⌘ / Ctrl + S", "写入剪辑"],
            ["Esc", "收起快捷键"],
          ].map(([k, t]) => (
            <div key={k}>
              <kbd>{k}</kbd>
              {t}
            </div>
          ))}
          <EditKeyBindings />
          <small>
            聚焦时间线后生效。巡帧按草剪 24
            帧时基静音定位，原片解码可能跳帧。选区为临时标记，编辑后清空。检查转场与音轨请看合成预览。
          </small>
        </div>
      )}
      <div className="tl8-row tl8-tools">
        {changes.length > 0 && (
          <button
            type="button"
            title="导出本地时间线草稿，含批注，不含源媒体"
            onClick={() => {
              const record = {
                format: "ft-edit-preview/1",
                pid: p.pid,
                revision: p.v,
                basis: data?.signature,
                changes,
                frame: f,
                lane,
              };
              const link = document.createElement("a");
              link.href = URL.createObjectURL(
                new Blob([JSON.stringify(record, null, 2)], {
                  type: "application/json",
                }),
              );
              link.download = "Timeline-R" + p.v + ".json";
              link.click();
              window.setTimeout(() => URL.revokeObjectURL(link.href), 2000);
            }}
          >
            导出剪辑草稿
          </button>
        )}
        <button
          type="button"
          aria-label="撤销"
          title="撤销 · ⌘ Z"
          disabled={!undo.length || off}
          onClick={() => back()}
        >
          <Undo2 />
        </button>
        <button
          type="button"
          aria-label="重做"
          title="重做 · ⇧ ⌘ Z"
          disabled={!redo.length || off}
          onClick={() => back(true)}
        >
          <Redo2 />
        </button>
        <button
          type="button"
          className="tl8-snap"
          aria-label="磁吸切点"
          title="磁吸切点 · 按住 Shift 临时切换"
          aria-pressed={snap}
          onClick={() => toggle(!snap)}
        >
          <Magnet />
          <span className="tl8-caption">磁吸</span>
        </button>
        <div className="tl8-zoom" role="group" aria-label="时间线缩放">
          <button
            type="button"
            aria-label="缩小"
            title="缩小时间线"
            disabled={zoom === 1}
            onClick={() => scale(zoom / 2)}
          >
            <ZoomOut />
          </button>
          <button
            type="button"
            className="tl8-fit"
            aria-label="适配全部镜头"
            disabled={zoom === 1}
            title="适配全部镜头"
            onClick={() => scale(1)}
          >
            {zoom}×
          </button>
          <button
            type="button"
            aria-label="放大"
            title="放大时间线"
            disabled={zoom === 64}
            onClick={() => scale(zoom * 2)}
          >
            <ZoomIn />
          </button>
          <button
            type="button"
            aria-label="适配选区或当前镜头"
            title={"适配选区或当前镜头 · " + displayKey(keys.z)}
            onClick={zoomSelection}
          >
            <Scan />
            <span className="tl8-caption">聚焦</span>
          </button>
        </div>
        <small className="tl8-writeState" data-pending={changes.length > 0}>
          {changes.length > 0 ? changes.length + " 项待写入" : "无待写入修改"}
        </small>
        <button
          type="button"
          className="tl8-commit"
          disabled={off || !loaded || !changes.length}
          title="写入剪辑 · ⌘ / Ctrl + S"
          onClick={save}
        >
          <Check />
          {writing ? "写入中…" : "写入剪辑"}
        </button>
      </div>
      <div className="tl8-grid">
        <div className="tl8-heads">
          <small>轨道</small>
          {lanes.map((l, j) => {
            const I = glyphs[j];
            return (
              <button
                key={l}
                type="button"
                aria-pressed={j === lane}
                className={"tl8-l" + j}
                title={
                  ["镜头与运镜", "对象与手绘标注", "旁白与波形", "知识与原文"][
                    j
                  ] + " · 按住 Option / Alt 单击返回此轨上次位置"
                }
                onClick={(e) => {
                  if (e.altKey) go(laneFrame(j));
                  inspect(j);
                }}
              >
                <I />
                {l}
              </button>
            );
          })}
        </div>
        <div
          ref={viewport}
          className="tl8-view"
          onScroll={(e) => scrollFrom(e.currentTarget.scrollLeft)}
        >
          <div
            ref={strip}
            className="tl8-strip"
            data-detail={
              trackWidth / cuts.length < 12
                ? "overview"
                : trackWidth / cuts.length < 54
                  ? "compact"
                  : trackWidth / cuts.length < 94
                    ? "narrow"
                    : "full"
            }
            style={{ width: zoom * 100 + "%" }}
          >
            <div
              className="tl8-ruler"
              style={{
                backgroundSize:
                  (100 * spacing) / (total * (spacing % 5 === 0 ? 5 : 4)) +
                  "% 5px",
              }}
              title="拖动定位播放头 · 按住 Shift 临时切换磁吸"
              onPointerDown={(e) => {
                if (!e.isPrimary || e.button !== 0) return;
                e.currentTarget.setPointerCapture(e.pointerId);
                go(pos(e.clientX, e.shiftKey));
              }}
              onPointerMove={(e) => {
                if (e.currentTarget.hasPointerCapture(e.pointerId))
                  go(pos(e.clientX, e.shiftKey));
              }}
            >
              {Array.from(
                { length: Math.max(0, lastTick - firstTick) },
                (_, offset) => {
                  const i = firstTick + offset;
                  const tick = i * spacing;
                  const label =
                    spacing < 24 ? "F" + tick : clock(tick).slice(0, -3);
                  // Keep the final tick even when a label would wrap onto the track.
                  const room = ((total - tick) * trackWidth) / total;
                  return (
                    <span
                      key={i}
                      style={{ left: ((i * spacing) / total) * 100 + "%" }}
                    >
                      {room >= label.length * 7 + 8 ? label : null}
                    </span>
                  );
                },
              )}
            </div>
            <TrackLanes
              {...{
                prepared,
                lane,
                off,
                total,
                controller,
                index,
                firstCut,
                lastCut,
              }}
            />
            {(inPoint != null || outPoint != null) && (
              <i
                className="tl8-range"
                aria-hidden="true"
                data-open-left={inPoint == null}
                data-open-right={outPoint == null}
                style={{
                  left: (100 * (inPoint ?? 0)) / total + "%",
                  right:
                    (100 * (total - (outPoint ?? total - 1) - 1)) / total + "%",
                }}
              />
            )}
            <i
              className="tl8-needle"
              style={{ left: (100 * f) / total + "%" }}
            />
            {ghost !== undefined && (
              <i
                className="tl8-needle tl8-drop"
                style={{ left: (100 * ghost) / total + "%" }}
              />
            )}
          </div>
        </div>
      </div>
      <ReviewPins
        project={p}
        frames={total}
        fps={24}
        target="rough"
        proof={hasOriginal ? proof : undefined}
        source={hasOriginal ? video : undefined}
        auto
        frame={f}
        binding={changes.length || busy ? "" : data!.signature}
        seek={go}
      />
      <div className="tl8-console">
        <div
          className="tl8-row tl8-transport"
          role="group"
          aria-label="镜头与帧定位"
        >
          <button
            type="button"
            aria-label="上一镜"
            title={"上一镜 · Shift + " + prevKey}
            disabled={!index}
            onClick={() => go(cuts[index - 1].start)}
          >
            <SkipBack />
          </button>
          <button
            type="button"
            aria-label="上一帧"
            title={"上一帧 · " + prevKey}
            disabled={!f}
            onClick={() => go(f - 1)}
          >
            <StepBack />
          </button>
          <TimecodeField
            frame={f}
            frames={total}
            pause={shuttle.stop}
            seek={go}
            name="时间线时码"
            onDone={() => timeline.current?.focus({ preventScroll: true })}
          />
          <button
            type="button"
            aria-label="下一帧"
            title={"下一帧 · " + nextKey}
            disabled={f === total - 1}
            onClick={() => go(f + 1)}
          >
            <StepForward />
          </button>
          <button
            type="button"
            aria-label="下一镜"
            title={"下一镜 · Shift + " + nextKey}
            disabled={index === cuts.length - 1}
            onClick={() => go(cuts[index + 1].start)}
          >
            <SkipForward />
          </button>
        </div>
        <ShuttleControls
          state={shuttle}
          trim={
            canTrim
              ? () =>
                  apply({
                    action: "修剪",
                    id: c.id,
                    in: inPoint - c.start,
                    out: outPoint - c.start + 1,
                  })
              : undefined
          }
        />
      </div>
      <div className="tl8-row tl8-scrub">
        <input
          type="range"
          aria-label="播放头帧号"
          style={{
            backgroundSize:
              (100 * f) / Math.max(1, total - 1) + "% 3px, 100% 3px",
          }}
          aria-valuetext={clock(f) + " · 第 " + f + " 帧"}
          min={0}
          max={total - 1}
          value={f}
          onChange={(e) => go(+e.target.value)}
        />
        <small>F {f}</small>
      </div>
      <div className="tl8-detail">
        {orig && !doc.independent && (
          <video
            aria-label="原片定位预览"
            muted
            playsInline
            preload="metadata"
            ref={video}
            src={proof.src}
            onLoadedMetadata={seekPreview}
            onSeeked={seekPreview}
          />
        )}
        <div className="tl8-inspection">
          <div className="tl8-row">
            <b>
              {c.id} · {lanes[lane]} · {c.frames} 帧{" "}
              {c.locked || c.locks?.includes(lanes[lane]) ? " · 已锁定" : ""}
            </b>
            <small>
              {orig && !doc.independent
                ? "原片 " + c.source + " · " + clock(sourceFrame)
                : "独立草剪"}{" "}
            </small>
          </div>
          <div className="tl8-selection">{prepared[index].labels[lane]}</div>
          {c.memo?.[lanes[lane]] && (
            <small className="tl8-annotation">
              批注 · {c.memo[lanes[lane]]}
            </small>
          )}
          {lane === 0 && !!c.transition?.frames && (
            <small className="tl8-annotation">
              转场 · {c.transition.kind} {c.transition.frames} 帧
            </small>
          )}
          <small>来源 · {doc.claims[c.claim]?.source || "待核"}</small>
          <details>
            <summary>
              定位剪辑步骤与依据 · {c.source} / {c.claim}
            </summary>
            <p>
              R{p.v} · {data?.signature.slice(0, 12)} ·{" "}
              {doc.claims[c.claim]?.quote || "原文待核"}
            </p>
            <div className="tl8-row tl8-tools">
              <button
                type="button"
                onClick={() => {
                  inspect(3);
                  go(c.start);
                }}
              >
                知识轨 · F{c.start}
              </button>
              {data &&
                [...data.ops, ...changes].map((op, i) => {
                  const cut = cuts.find((x) => x.id === op.id);
                  const local = op.frame ?? 0;
                  if (!cut || local < 0 || local >= cut.frames) return null;
                  return (
                    <button
                      type="button"
                      key={i}
                      onClick={() => go(cut.start + local)}
                    >
                      #{i + 1} {op.action} · {cut.id} F{cut.start + local}
                    </button>
                  );
                })}
            </div>
          </details>
          <div className="tl8-row tl8-tools">
            <button
              type="button"
              aria-label="前移一镜"
              title="前移一镜 · ⌘ / Ctrl + ←"
              disabled={uneditable || index === 0}
              onClick={() => move(index - 1)}
            >
              <ArrowLeft />
            </button>
            <button
              type="button"
              aria-label="后移一镜"
              title="后移一镜 · ⌘ / Ctrl + →"
              disabled={uneditable || index === cuts.length - 1}
              onClick={() => move(index + 1)}
            >
              <ArrowRight />
            </button>
            <button
              type="button"
              title={"在当前帧拆镜 · " + displayKey(keys.s)}
              disabled={uneditable || f === c.start}
              onClick={split}
            >
              <Scissors />
              拆镜
            </button>
            <button
              type="button"
              disabled={uneditable || index === cuts.length - 1}
              onClick={() => apply({ action: "合镜", id: c.id })}
            >
              <Combine />
              合镜
            </button>
            <button
              type="button"
              aria-label="锁定四轨镜头"
              title="锁定四轨镜头"
              disabled={uneditable}
              onClick={() => apply({ action: "锁定", id: c.id })}
            >
              <Lock />
            </button>
            <button
              type="button"
              aria-label="移除镜头"
              className="tl8-remove"
              title="从草剪移除"
              disabled={uneditable || cuts.length === 1}
              onClick={() => apply({ action: "删除", id: c.id })}
            >
              <Trash2 />
            </button>
          </div>
          {info}
        </div>
      </div>
      <CurveDeck
        {...{ cuts, index, lane, go, apply, off, path }}
        frame={f - c.start}
        sourceFrame={sourceFrame}
        video={orig && !doc.independent ? fileURL(p, "movie.mp4") : undefined}
        signature={changes.length ? "" : data!.signature}
        independent={doc.independent}
      />
    </div>
  );
}

const EMPTY: Cut[] = [];
function prepare(x: Cut, doc: Slate) {
  const labels = [
    x.shot.title,
    doc.objects[x.object]?.asset?.slice(0, 10) ||
      (
        {
          auto: "场景 · " + x.source,
          steps: "步骤动效",
          indexer: "分度动效",
        } as Record<string, string>
      )[doc.objects[x.object]?.motion] ||
      "内置对象",
    x.voices.map((k) => doc.voices[k]?.text).join(" "),
    doc.claims[x.claim]?.quote || "待核",
  ];

  return {
    x,
    labels,
    stamp: clock(x.start) + " – " + clock(x.start + x.frames - 1),
  };
}
type Control = {
  go: (n: number) => void;
  pos: (clientX: number, invert?: boolean) => number;
  reorder: (id: string, n: number) => void;
  inspect: (lane: number) => void;
  drop: (n?: number) => void;
  drag: { current: { id: string; start: number; moving: boolean } | null };
};
type TrackProps = {
  prepared: ReturnType<typeof prepare>[];
  lane: number;
  off: boolean;
  total: number;
  controller: { current: Control };
  index: number;
  firstCut: number;
  lastCut: number;
};

// Keep the selected tile mounted during pointer capture. Markers and the cursor
// move separately from the four linked lanes, so one frame is not a 960-button diff.
const TrackLanes = memo(function TrackLanes({
  prepared,
  lane,
  off,
  total,
  controller,
  index,
  firstCut,
  lastCut,
}: TrackProps) {
  const shown = prepared.slice(firstCut, lastCut + 1);
  if (index < firstCut) shown.unshift(prepared[index]);
  if (index > lastCut) shown.push(prepared[index]);
  return (
    <>
      {lanes.map((l, j) => (
        <div className={"tl8-lane tl8-l" + j} key={l}>
          {shown.map((row) => (
            <TrackClip
              key={row.x.id}
              row={row}
              lane={j}
              active={lane === j && row === prepared[index]}
              picked={row === prepared[index]}
              off={off}
              total={total}
              controller={controller}
            />
          ))}
        </div>
      ))}
    </>
  );
});

const TrackClip = memo(function TrackClip({
  row,
  lane,
  active,
  picked,
  off,
  total,
  controller,
}: Pick<TrackProps, "lane" | "off" | "total" | "controller"> & {
  row: ReturnType<typeof prepare>;
  active: boolean;
  picked: boolean;
}) {
  const { x, labels, stamp } = row,
    l = lanes[lane];
  const locked = x.locked || x.locks?.includes(l),
    frozen = off || x.locked || !!x.locks?.length;
  function cancel() {
    controller.current.drag.current = null;
    controller.current.drop(undefined);
  }
  return (
    <button
      type="button"
      aria-label={l + " " + x.id + " " + labels[lane]}
      aria-pressed={picked}
      title={[
        x.id,
        labels[lane],
        stamp,
        x.memo?.[l],
        lane === 0 && x.transition?.frames
          ? x.transition.kind + " " + x.transition.frames + " 帧"
          : "",
        locked ? "已锁定" : "",
      ]
        .filter(Boolean)
        .join(" · ")}
      data-active={active}
      data-frozen={frozen}
      tabIndex={active ? 0 : -1}
      style={{
        left: (x.start / total) * 100 + "%",
        width: (x.frames / total) * 100 + "%",
      }}
      onClick={(e) => {
        if (!e.detail) {
          controller.current.inspect(lane);
          controller.current.go(x.start);
        }
      }}
      onPointerDown={(e) => {
        if (!e.isPrimary || e.button !== 0) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        const { inspect, go, pos, drag } = controller.current;
        inspect(lane);
        go(clamp(pos(e.clientX, e.shiftKey), x.start, x.start + x.frames - 1));
        drag.current = { id: x.id, start: e.clientX, moving: false };
      }}
      onPointerMove={(e) => {
        const { drag, drop, pos } = controller.current;
        const g = drag.current;
        if (!g || frozen || !e.currentTarget.hasPointerCapture(e.pointerId))
          return;
        if (Math.abs(e.clientX - g.start) > 5) g.moving = true;
        if (g.moving) drop(pos(e.clientX, e.shiftKey));
      }}
      onPointerCancel={cancel}
      onLostPointerCapture={cancel}
      onPointerUp={(e) => {
        const { drag, pos, reorder } = controller.current;
        if (drag.current?.moving && !frozen)
          reorder(x.id, pos(e.clientX, e.shiftKey));
        cancel();
      }}
    >
      {locked && <Lock />}
      {x.memo?.[l] && <i className="tl8-note" aria-hidden="true" />}
      {lane === 0 && !!x.transition?.frames && (
        <i
          className="tl8-transition"
          aria-hidden="true"
          style={{ width: (x.transition.frames / x.frames) * 100 + "%" }}
        />
      )}
      <span
        data-compact={lane === 0 ? x.id.replace(/^C0*/, "") : ""}
        data-shot={lane === 0 ? x.id : undefined}
      >
        {lane === 0 ? x.id + "  " : ""}
        {labels[lane]}
      </span>
    </button>
  );
});
