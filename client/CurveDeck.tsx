import { ReviewPins, useProof, useReview } from "./ReviewPins";
import { expectedMix } from "./ReviewMedia";
import InkDeck from "./InkDeck";
import WaveDeck from "./WaveDeck";
import ReviewDeck from "./ReviewDeck";
import { useState, useEffect, useRef, useMemo } from "react";
import {
  Lock,
  Unlock,
  Plus,
  Diamond,
  Play,
  Scissors,
  Bookmark,
  Command,
  Download,
  Blend,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import type { Cut, Edit } from "./Timeline8";
import { api } from "./model";
export type Key = {
  frame: number;
  value: number;
  ease: string;
  handles: number[];
};
const channels: Record<string, [string, string, number, number, number]> = {
  zoom: ["镜头", "推拉", 1, 3, 1],
  panX: ["镜头", "水平构图", 0, 1, 0.5],
  panY: ["镜头", "垂直构图", 0, 1, 0.5],
  light: ["对象", "整体亮度", 0, 2, 1],
  gain: ["旁白", "增益", 0, 2, 1],
};
const tracks = ["镜头", "对象", "旁白", "知识"];
const defaults = [0.33, 0, 0.67, 1];
const kinds = ["硬切", "叠化", "推移", "柔边擦除", "圆形揭示", "淡黑"];
export function update(next: Cut[], i: number, e: Edit, step: number) {
  const c = next[i],
    b = next[i + 1],
    locks = c.locks || [],
    track = e.track!;
  const connected = Boolean(
    c.transition?.frames || next[i - 1]?.transition?.frames,
  );
  if (e.action === "手绘") {
    if (locks.includes("对象")) throw Error("对象轨已锁定");
    c.ink = e.stroke
      ? [...(c.ink || []), e.stroke]
      : (c.ink || []).slice(0, -1);
  } else if (e.action === "轨锁") {
    c.locks = e.state ? [...locks, track] : locks.filter((t) => t !== track);
  } else if (e.action === "批注") {
    if (locks.includes(track) || !e.note?.trim())
      throw Error("请解锁该轨道，填写批注");
    c.memo = { ...c.memo, [track]: e.note.trim() };
  } else if (e.action === "关键帧") {
    const k = e.channel!,
      [tr, , min, max] = channels[k];
    if (locks.includes(tr)) throw Error(tr + "轨已锁定");
    const points = (c.keys?.[k] || []).filter((x) => x.frame !== e.frame);
    if (e.value != null) {
      if (
        !Number.isFinite(e.value) ||
        e.value < min ||
        e.value > max ||
        points.length >= 96
      )
        throw Error("检查参数范围，每通道限 96 个关键帧");
      if (e.handles![0] > e.handles![2])
        throw Error("贝塞尔手柄横坐标需顺序递增");
      points.push({
        frame: e.frame!,
        value: e.value,
        ease: e.ease!,
        handles: e.handles!,
      });
    }
    c.keys = { ...c.keys, [k]: points.sort((a, b) => a.frame - b.frame) };
    if (!points.length) delete c.keys[k];
  } else if (e.action === "转场") {
    if (!b || locks.length || b.locks?.length || b.locked)
      throw Error("转场需要相邻两镜均解锁");
    const n = e.kind === "硬切" ? 0 : e.frames!;
    if (e.kind !== "硬切" && (!Number.isInteger(n) || n < 2 || n > 48))
      throw Error("转场手柄为 2–48 帧");
    if (
      n + (next[i - 1]?.transition?.frames || 0) >= c.frames ||
      n + (b.transition?.frames || 0) >= b.frames
    )
      throw Error("手柄过长，请缩短转场");
    c.transition = { kind: e.kind!, frames: n };
  } else {
    if (connected) throw Error("先清除相邻转场");
    if (e.action !== "锁定" && locks.length)
      throw Error("单轨已锁定，请解锁后再改时间位置");
    if (
      e.action === "移动" &&
      next.filter((x) => x !== c)[e.position! - 2]?.transition?.frames
    )
      throw Error("目标切点已设置转场");
    if (
      e.action === "合镜" &&
      (b?.ink?.length ||
        b?.locks?.length ||
        b?.transition?.frames ||
        Object.keys(b?.keys || {}).length ||
        JSON.stringify(c.memo || {}) !== JSON.stringify(b?.memo || {}))
    )
      throw Error("存在层锁、曲线、转场或批注冲突");
    if (
      ["拆镜", "合镜", "修剪"].includes(e.action) &&
      (c.ink?.length || Object.keys(c.keys || {}).length)
    )
      throw Error("请先删除该镜笔迹和关键帧，避免改动曲线");
    if (e.action === "插镜") {
      if (next.length >= 240) throw Error("上限为 240 镜");
      next.splice(i + 1, 0, { ...c, id: c.id + "+" + step });
    }
    if (e.action === "修剪") {
      if (
        !Number.isInteger(e.in) ||
        !Number.isInteger(e.out) ||
        e.in! < 0 ||
        e.out! <= e.in! ||
        e.out! > c.frames
      )
        throw Error("入点应早于出点，且均在本镜内");
      c.offset += e.in!;
      c.frames = e.out! - e.in!;
    }
  }
}
function interpolate(points: Key[], t: number, base: number) {
  if (!points.length) return base;
  const i = points.findIndex((p) => p.frame > t);
  if (i === 0) return points[0].value;
  if (i < 0) return points.at(-1)!.value;
  const a = points[i - 1],
    b = points[i];
  let u = (t - a.frame) / (b.frame - a.frame);
  if (a.ease === "保持") u = 0;
  if (a.ease === "缓入缓出") u = u * u * (3 - 2 * u);
  if (a.ease === "贝塞尔") {
    const [x1, y1, x2, y2] = a.handles,
      bez = (s: number, p: number, q: number) =>
        3 * s * (1 - s) ** 2 * p + 3 * (1 - s) * s * s * q + s ** 3;
    let l = 0,
      r = 1;
    for (let j = 0; j < 20; j++) {
      const m = (l + r) / 2;
      if (bez(m, x1, x2) < u) l = m;
      else r = m;
    }
    u = bez((l + r) / 2, y1, y2);
  }
  return a.value + (b.value - a.value) * u;
}
type Props = {
  sourceFrame: number;
  video?: string;
  cuts: Cut[];
  index: number;
  lane: number;
  frame: number;
  go: (frame: number) => void;
  apply: (e: Edit) => void;
  off: boolean;
  path: string;
  signature: string;
  independent: boolean;
};
export function CurveDeck({
  sourceFrame,
  video,
  cuts,
  index,
  lane,
  frame,
  go,
  apply,
  off,
  path,
  signature,
  independent,
}: Props) {
  const c = cuts[index],
    b = cuts[index + 1],
    block = off || c.locked,
    locked = (tr: string) => Boolean(c.locked || c.locks?.includes(tr));
  const [mix, setMix] = useState("");
  const [channel, setChannel] = useState("zoom"),
    [draft, change] = useState("1"),
    [ease, setEase] = useState("缓入缓出"),
    [handles, setHandles] = useState(defaults);
  const [kind, setKind] = useState("叠化"),
    [n, duration] = useState(8),
    [memo, note] = useState(""),
    [cmd, select] = useState("插镜");
  const [a, markIn] = useState(0),
    [z, markOut] = useState(c.frames);
  const [tr, unit, low, high, base] = channels[channel],
    points = c.keys?.[channel] || [],
    key = points.find((x) => x.frame === frame),
    value = interpolate(points, frame, base);
  const invalidValue =
    !draft || !Number.isFinite(+draft) || +draft < low || +draft > high;
  const invalidHandles = ease === "贝塞尔" && handles[0] > handles[2];
  const maxOverlap = b
    ? Math.min(
        48,
        c.frames - (cuts[index - 1]?.transition?.frames || 0) - 1,
        b.frames - (b.transition?.frames || 0) - 1,
      )
    : 0;
  const invalidOverlap =
    kind !== "硬切" && (!Number.isInteger(n) || n < 2 || n > maxOverlap);
  const last = Math.max(c.frames - 1, 1),
    x = (t: number) => 10 + (300 * t) / last,
    y = (v: number) => 69 - (60 * (v - low)) / (high - low);
  const at = (t: number) =>
    go(c.start + Math.max(0, Math.min(last, Math.round(t))));
  useEffect(() => {
    change(String(+value.toFixed(3)));
    setEase(key?.ease || "缓入缓出");
    setHandles(key?.handles || defaults);
  }, [key, value, frame, c.id, channel]);
  useEffect(() => {
    setKind(c.transition?.kind || "硬切");
    duration(c.transition?.frames || 8);
    markIn(0);
    markOut(c.frames);
  }, [c.id, c.transition, c.frames]);
  useEffect(() => {
    note(c.memo?.[tracks[lane]] || "");
  }, [c.id, lane, c.memo]);
  const N = Math.min(last, 320),
    poly = useMemo(
      () =>
        Array.from({ length: N + 1 }, (_, j) => {
          const t = (j * last) / N;
          return x(t) + "," + y(interpolate(points, t, base));
        }).join(" "),
      [c, channel],
    );
  const position = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    if (c.frames > 1)
      at(((((e.clientX - r.left) / r.width) * 320 - 10) * last) / 300);
  };
  const set = (v: number | null) =>
    apply({
      action: "关键帧",
      id: c.id,
      channel,
      frame,
      value: v,
      ease,
      handles: ease === "贝塞尔" ? handles : defaults,
    });
  return (
    <section className="tl8-curves">
      <div className="tl8-row">
        <b>{c.id} 轨道保护</b>
        <small>
          {c.locked ? "整镜已锁，写入前可撤销" : "仅锁定当前镜头的指定轨道"}
        </small>
      </div>
      <div className="tl8-locks">
        {tracks.map((track) => (
          <button
            type="button"
            key={track}
            aria-label={track + "轨保护"}
            disabled={block}
            aria-pressed={locked(track)}
            title={(locked(track) ? "解锁" : "锁定") + track + "轨"}
            onClick={() =>
              apply({ action: "轨锁", id: c.id, track, state: !locked(track) })
            }
          >
            {locked(track) ? <Lock /> : <Unlock />}
            {track}
          </button>
        ))}
      </div>
      <div className="tl8-row">
        <input
          className="tl8-memo"
          maxLength={240}
          aria-label="轨道批注"
          value={memo}
          placeholder={tracks[lane] + "轨批注"}
          onChange={(e) => note(e.target.value)}
          disabled={off || locked(tracks[lane])}
        />
        <button
          type="button"
          disabled={off || locked(tracks[lane]) || !memo.trim()}
          onClick={() =>
            apply({ action: "批注", track: tracks[lane], id: c.id, note: memo })
          }
        >
          <Bookmark />
          记入
        </button>
      </div>
      <div className="tl8-row">
        <Command />
        <select
          value={cmd}
          aria-label="剪辑指令"
          onChange={(e) => select(e.target.value)}
        >
          {["插镜", "修剪", "拆镜", "合镜", "删除"].map((t) => (
            <option key={t} value={t}>
              {t === "插镜" ? "复制并插镜" : t}
            </option>
          ))}
        </select>
        {cmd === "修剪" && (
          <>
            <input
              aria-label="修剪入点"
              type="number"
              min={0}
              max={z - 1}
              value={a}
              onChange={(e) => markIn(+e.target.value)}
            />
            <input
              aria-label="修剪出点（不含）"
              type="number"
              min={a + 1}
              max={c.frames}
              value={z}
              onChange={(e) => markOut(+e.target.value)}
            />
          </>
        )}
        <button
          type="button"
          disabled={block}
          onClick={() =>
            apply({
              action: cmd as Edit["action"],
              id: c.id,
              frame,
              in: a,
              out: z,
            })
          }
        >
          {cmd === "插镜" ? <Plus /> : <Scissors />}执行
        </button>
      </div>
      <div className="tl8-row tl8-group">
        <b>
          <Diamond />
          关键帧
        </b>
        <select
          aria-label="曲线通道"
          onChange={(e) => setChannel(e.target.value)}
          value={channel}
        >
          {Object.entries(channels).map(([k, d]) => (
            <option key={k} value={k}>
              {d[0]} · {d[1]}
            </option>
          ))}
        </select>
        <output>
          F{frame} · {value.toFixed(2)}
        </output>
      </div>
      <svg
        className="tl8-graph"
        viewBox="0 0 320 80"
        preserveAspectRatio="none"
        tabIndex={0}
        role="slider"
        aria-valuemin={0}
        aria-valuemax={c.frames - 1}
        aria-valuenow={frame}
        aria-valuetext={`第 ${frame} 帧 · ${unit} ${value.toFixed(2)}`}
        aria-label={unit + "曲线 · 点击定位"}
        onKeyDown={(e) => {
          if (e.ctrlKey || e.metaKey || e.altKey) return;
          const d = e.shiftKey ? 10 : 1;
          const steps: Record<string, number> = {
            ArrowRight: frame + d,
            ArrowUp: frame + d,
            ArrowLeft: frame - d,
            ArrowDown: frame - d,
            Home: 0,
            End: c.frames - 1,
          };
          if (!Object.hasOwn(steps, e.key)) return;
          e.preventDefault();
          e.stopPropagation();
          at(Math.min(c.frames - 1, steps[e.key]));
        }}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          position(e);
        }}
        onPointerMove={(e) => {
          if (e.currentTarget.hasPointerCapture(e.pointerId)) position(e);
        }}
      >
        <path
          d="M10 9H310M10 39H310M10 69H310M85 9V69M160 9V69M235 9V69"
          stroke="#314053"
          fill="none"
          strokeDasharray="3 3"
        />
        <polyline
          points={poly}
          stroke="#81e3d1"
          strokeWidth="1.8"
          fill="none"
        />
        <line x1={x(frame)} x2={x(frame)} y1="0" y2="80" stroke="#efb468" />
        {points.map((p) => (
          <circle
            key={p.frame}
            cx={x(p.frame)}
            cy={y(p.value)}
            r="3.7"
            fill={p === key ? "#ffbd63" : "#c6f4e8"}
            stroke="#142226"
            onPointerDown={(e) => {
              e.stopPropagation();
              at(p.frame);
            }}
          />
        ))}
      </svg>
      <div className="tl8-row">
        <button
          type="button"
          disabled={!points.some((p) => p.frame < frame)}
          onClick={() =>
            at(points.filter((p) => p.frame < frame).at(-1)!.frame)
          }
        >
          <ChevronLeft />
          上一点
        </button>
        <small>
          {points.length} 点 · {low}–{high}
        </small>
        <button
          type="button"
          disabled={!points.some((p) => p.frame > frame)}
          onClick={() => at(points.find((p) => p.frame > frame)!.frame)}
        >
          下一点
          <ChevronRight />
        </button>
      </div>
      <div className="tl8-row">
        <input
          aria-label="关键帧数值"
          aria-invalid={invalidValue}
          type="number"
          min={low}
          max={high}
          step={0.01}
          value={draft}
          onChange={(e) => change(e.target.value)}
        />
        <select
          aria-label="向右缓动"
          value={ease}
          onChange={(e) => setEase(e.target.value)}
        >
          {["缓入缓出", "线性", "保持", "贝塞尔"].map((o) => (
            <option key={o}>{o}</option>
          ))}
        </select>
        <button
          type="button"
          disabled={off || locked(tr) || invalidValue || invalidHandles}
          onClick={() => set(+draft)}
        >
          <Diamond />
          {key ? "更新" : "添加"}
        </button>
        {key && (
          <button
            type="button"
            disabled={off || locked(tr)}
            onClick={() => set(null)}
          >
            移除点
          </button>
        )}
      </div>
      {ease === "贝塞尔" && (
        <div className="tl8-handles">
          {handles.map((h, i) => (
            <label key={i}>
              {["X₁", "Y₁", "X₂", "Y₂"][i]} {h.toFixed(2)}
              <input
                aria-label={"控制柄 " + i}
                type="range"
                min={0}
                max={1}
                step={0.01}
                value={h}
                onChange={(e) =>
                  setHandles(
                    handles.map((v, j) => (j === i ? +e.target.value : v)),
                  )
                }
              />
            </label>
          ))}
        </div>
      )}
      {invalidValue && (
        <small role="alert">
          请填写 {low}–{high} 之间的数值。
        </small>
      )}
      {invalidHandles && <small role="alert">请将 X₁ 调至不大于 X₂。</small>}
      <small>
        {channel.startsWith("pan")
          ? "需先设置推拉大于 1，0.5 居中。"
          : "缓动作用到下一点。"}{" "}
        {locked(tr) && tr + "轨已锁。"}
      </small>
      {b && (
        <>
          <div className="tl8-row tl8-group">
            <b>
              <Blend />
              {c.id} → {b.id}
            </b>
            <small>重叠帧 · 声音交叉淡化</small>
          </div>
          <div className="tl8-row">
            <select
              aria-label="跨镜转场"
              value={kind}
              onChange={(e) => setKind(e.target.value)}
            >
              {kinds.map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
            {kind !== "硬切" && (
              <input
                type="number"
                min={2}
                max={Math.max(2, maxOverlap)}
                aria-invalid={invalidOverlap}
                aria-label="转场帧数"
                value={n}
                onChange={(e) => duration(+e.target.value)}
              />
            )}
            <button
              type="button"
              disabled={
                block ||
                invalidOverlap ||
                !!c.locks?.length ||
                b.locked ||
                !!b.locks?.length
              }
              onClick={() =>
                apply({ action: "转场", id: c.id, kind, frames: n })
              }
            >
              应用转场
            </button>
          </div>
          {invalidOverlap && (
            <small role="alert">
              {maxOverlap < 2
                ? "相邻镜头没有足够的重叠帧，请选择硬切或延长镜头。"
                : "可重叠 2–" + maxOverlap + " 帧，请调整转场时长。"}
            </small>
          )}
        </>
      )}
      {lane === 1 && (
        <InkDeck
          key={path + c.id}
          {...{ frame, video, sourceFrame, apply }}
          off={off || locked("对象")}
          cut={c}
          style={{
            transform:
              "scale(" + interpolate(c.keys?.zoom || [], frame, 1) + ")",
            transformOrigin:
              100 * interpolate(c.keys?.panX || [], frame, 0.5) +
              "% " +
              100 * interpolate(c.keys?.panY || [], frame, 0.5) +
              "%",
            filter:
              "brightness(" + interpolate(c.keys?.light || [], frame, 1) + ")",
          }}
        />
      )}
      {lane === 2 && !independent && (
        <WaveDeck
          key={path + c.id}
          path={path}
          source={c.source}
          off={off || !signature}
          saved={setMix}
        />
      )}
      <Program
        {...{ path, signature, off, independent, cuts, go, mix, video }}
      />
    </section>
  );
}

type ProgramProps = Pick<
  Props,
  "path" | "signature" | "off" | "independent" | "cuts" | "go" | "video"
> & { mix: string };
function Program({
  video,
  mix,
  path,
  signature,
  off,
  independent,
  cuts,
  go,
}: ProgramProps) {
  const [job, setJob] = useState<any>(),
    [busy, setBusy] = useState(false),
    [error, fail] = useState(""),
    [checking, setChecking] = useState(false),
    [size, setSize] = useState("640"),
    [audio, setAudio] = useState("原声"),
    [estimate, show] = useState(""),
    [strict, setStrict] = useState(false);
  useEffect(() => {
    if (mix) setAudio("逐句选录");
  }, [mix]);
  const player = useRef<HTMLVideoElement>(null);
  const frames = cuts.reduce(
    (acc, c) => acc + c.frames - (c.transition?.frames || 0),
    0,
  );
  useEffect(() => {
    let stale = false;
    if (signature)
      void api(path + "history?op=x401")
        .then((xs) => xs[0] && api(path + "runs/" + xs[0].rid))
        .then((r) => {
          if (!stale) {
            setJob(r);
            if (r?.result.data.timeline === signature && !mix)
              setAudio(r.result.data.audio);
          }
        })
        .catch((e) => {
          if (!stale) fail(e.message);
        });
    return () => {
      stale = true;
    };
  }, [path, signature]);
  const render = async () => {
    try {
      setBusy(true);
      fail("");
      const r = await api(path + "run/x401", "POST", {
        timeline: signature,
        size,
        audio: independent ? "原声" : audio,
        mix: !independent && audio === "逐句选录" ? mix : "",
        strict,
      });
      setJob(await api(path + "runs/" + r.rid));
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const ready =
      signature &&
      job?.result?.data?.timeline === signature &&
      !(mix && audio === "逐句选录" && job.result.data.mix !== mix),
    url = ready ? "/api/" + path + "runs/" + job.rid + "/" : "";
  const review = useReview(path);
  const proof = useProof(
    !!ready && review?.target === "mix",
    url + "program.mp4",
    expectedMix(job),
  );
  const seekFrame = (frame: number) => {
    const i = job.result.data.nodes.findLastIndex
      ? job.result.data.nodes.findLastIndex((n: any) => n.start <= frame)
      : job.result.data.nodes.filter((n: any) => n.start <= frame).length - 1;
    if (i < 0) return;
    go(cuts[i].start + frame - job.result.data.nodes[i].start);
    if (player.current) {
      player.current.pause();
      player.current.currentTime = (frame + 0.5) / 24;
    }
  };
  const preflight = async () => {
    try {
      setChecking(true);
      setBusy(true);
      fail("");
      const r = await api(path + "run/x404", "POST", {
        size,
        timeline: signature,
      });
      show((await api(path + "runs/" + r.rid)).result.summary);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setChecking(false);
      setBusy(false);
    }
  };
  useEffect(() => show(""), [signature, size]);
  const seek = (i: number) => {
    const n = job.result.data.nodes[i];
    go(cuts[i].start);
    if (player.current) {
      player.current.pause();
      player.current.currentTime = (n.start + 0.5) / 24;
    }
  };
  return (
    <div className="tl8-program">
      <div className="tl8-row">
        <b>成片 · {frames} 帧</b>
        <small>{independent ? "静音样卡" : "24 fps · 48 kHz"}</small>
      </div>
      <div className="tl8-row">
        <select
          aria-label="合成分辨率"
          value={size}
          onChange={(e) => setSize(e.target.value)}
        >
          {["640", "1280", "1920"].map((s) => (
            <option key={s} value={s}>
              {(+s * 9) / 16}p
            </option>
          ))}
        </select>
        <label>
          <input
            type="checkbox"
            checked={strict}
            onChange={(e) => setStrict(e.target.checked)}
          />{" "}
          严格检音
        </label>
        <button
          type="button"
          className="tl8-commit"
          disabled={!signature || busy || off}
          onClick={render}
        >
          <Play />
          {busy && !checking ? "合成中…" : "渲染预览"}
        </button>
      </div>
      <div className="tl8-row">
        {!independent && (
          <select
            aria-label="预览音轨"
            value={audio}
            onChange={(e) => setAudio(e.target.value)}
          >
            {["原声", "已定剪补录", "逐句选录"].map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        )}
        <button
          type="button"
          disabled={off || busy || !signature}
          onClick={preflight}
        >
          {checking ? "估算中…" : "预估重建范围"}
        </button>
      </div>
      {estimate && <small>{estimate} · 按 48 帧/秒、零机时单价估算</small>}
      {!signature && <small>先写入剪辑再合成，原片保持不变。</small>}
      {error && <small role="alert">{error}</small>}
      {ready && (
        <>
          <video
            key={"clip" + job.rid}
            controls
            playsInline
            preload="metadata"
            aria-label="合成预览"
            ref={player}
            src={proof.src}
          />
          <small>
            {job.result.summary} · {job.result.data.audio} ·{" "}
            {job.result.data.probe.height}p
          </small>
          {job.result.warnings.map((s: string, i: number) => (
            <small key={i} className="tl8-flag">
              {s}
            </small>
          ))}
          <div className="tl8-row tl8-tools tl8-chapter">
            {cuts.map((c, i) => (
              <button
                type="button"
                key={c.id}
                title="并排定位原片与成片"
                onClick={() => seek(i)}
              >
                {c.id}
              </button>
            ))}
          </div>
          <div className="tl8-row tl8-exports">
            {["mp4", "wav", "srt", "json"].map((ext) => (
              <a key={ext} download href={url + "program." + ext}>
                <Download />
                {ext.toUpperCase()}
              </a>
            ))}
          </div>
          <ReviewPins
            proof={proof}
            project={path}
            frames={frames}
            fps={24}
            target="mix"
            auto
            media={player}
            view="合成"
            binding={job.rid}
            seek={seekFrame}
          />
          <ReviewDeck
            key={job.rid}
            {...{ path, job, off, cuts }}
            source={video}
            position={() =>
              Math.min(
                frames - 1,
                Math.floor((player.current?.currentTime || 0) * 24),
              )
            }
            seek={seekFrame}
          />
        </>
      )}
    </div>
  );
}
