import { useEffect, useMemo, useRef, useState } from "react";
import {
  Headphones,
  Square,
  Repeat2,
  SkipBack,
  SkipForward,
} from "lucide-react";
import { api } from "./model";
import "./editorTools.css";

type Cue = { id: string; text: string; start: number; end: number };
type Pair = {
  head: string;
  sheet: string;
  choose: Record<string, string>;
  unavailable: string[];
  regions: Record<string, number[]>;
  line: Cue;
  lines: Cue[];
  offset: number;
  samples: number;
  take: string;
  meta?: { samples: number; extra: number; actor: string; until: string };
  options: { 记录编号: string; 超窗帧: number }[];
  a: Float32Array;
  b?: Float32Array;
};
const rate = 48000;
const bound = (n: number, max: number) =>
  Math.max(0, Math.min(max, Math.round(n)));
const secs = (k: number) => (k / rate).toFixed(3) + " s";
async function pcm(url: string) {
  const response = await fetch(url);
  if (!response.ok) throw Error("授权或母带有变化，请重新核对");
  // x406 always emits canonical little-endian 16-bit mono PCM with a 44-byte header.
  const b = await response.arrayBuffer(),
    h = new DataView(b);
  if (
    b.byteLength < 46 ||
    h.getUint16(20, true) !== 1 ||
    h.getUint16(22, true) !== 1 ||
    h.getUint32(24, true) !== rate ||
    h.getUint16(34, true) !== 16 ||
    h.getUint32(40, true) !== b.byteLength - 44
  )
    throw Error("试听文件格式或长度异常");
  return Float32Array.from(new Int16Array(b, 44), (x) => x / 32768);
}

function envelope(
  samples: Float32Array | undefined,
  offset: number,
  n: number,
  y: number,
) {
  if (!samples) return "";
  const count = Math.min(640, n);
  let d = "";
  for (let i = 0; i < count; i++) {
    let lo = 0,
      hi = 0;
    for (
      let k = offset + Math.floor((n * i) / count),
        end = Math.min(
          samples.length,
          offset + Math.floor((n * (i + 1)) / count),
        );
      k < end;
      k++
    ) {
      lo = Math.min(lo, samples[k]);
      hi = Math.max(hi, samples[k]);
    }
    const a = +(y - 26 * Math.min(1, hi * 2)).toFixed(2),
      b = +(y - 26 * Math.max(-1, lo * 2)).toFixed(2);
    d += "M" + i + " " + a + "V" + b;
  }
  return d;
}

export default function WaveDeck({
  path,
  source,
  off,
  saved,
}: {
  path: string;
  source: string;
  off: boolean;
  saved: (s: string) => void;
}) {
  const [pair, setPair] = useState<Pair>(),
    [busy, setBusy] = useState(false),
    [error, fail] = useState(""),
    [note, tell] = useState("");
  const [actor, setActor] = useState(""),
    [until, setUntil] = useState(""),
    [auth, permit] = useState(false),
    [file, attach] = useState<File>();
  const [choice, choose] = useState<"A" | "B">("A"),
    [lo, left] = useState(0),
    [hi, right] = useState(0),
    [fade, soften] = useState(240),
    [review, agree] = useState(false),
    [loop, repeat] = useState(false);
  const [playing, active] = useState(false),
    [cursor, move] = useState<number>();
  const context = useRef<AudioContext | null>(null),
    transport = useRef<{
      node: AudioBufferSourceNode;
      start: number;
      end: number;
      time: number;
    } | null>(null);
  const ticket = useRef(0),
    drag = useRef<number | null>(null);
  const n = pair?.samples || 1,
    offset = pair?.offset || 0,
    overflow = Boolean(pair?.meta?.extra);
  const a = useMemo(() => envelope(pair?.a, offset, n, 30), [pair]),
    b = useMemo(() => envelope(pair?.b, 0, n, 91), [pair]);
  const index = pair?.lines.findIndex((l) => l.id === pair.line.id) ?? 0;
  const valid =
    lo < hi &&
    lo < (pair?.b?.length || 0) &&
    fade >= 0 &&
    fade <= Math.min(4800, Math.floor((hi - lo) / 2));
  const stop = () => {
    const t = transport.current;
    if (t) {
      t.node.onended = null;
      t.node.stop();
      t.node.disconnect();
      transport.current = null;
    }
    active(false);
    move(undefined);
  };
  useEffect(
    () => () => {
      ticket.current++;
      transport.current?.node.stop();
      void context.current?.close();
      context.current = null;
    },
    [],
  );
  function current() {
    const t = transport.current;
    if (!t || !context.current) return 0;
    const delta = Math.round((context.current.currentTime - t.time) * rate);
    return (
      t.start +
      (t.node.loop
        ? delta % (t.end - t.start)
        : Math.min(delta, t.end - t.start))
    );
  }
  useEffect(() => {
    if (!playing) return;
    let id = 0;
    const step = () => {
      move(current() - offset);
      id = requestAnimationFrame(step);
    };
    step();
    return () => cancelAnimationFrame(id);
  }, [playing, offset]);

  async function load(line = source + "-01", take = "") {
    stop();
    setBusy(true);
    fail("");
    tell("");
    agree(false);
    permit(false);
    attach(undefined);
    const id = ++ticket.current;
    try {
      if (!(await api(path + "history?op=n057")).length)
        await api(path + "run/n057", "POST", {});
      const r = await api(path + "run/x406", "POST", { line, take });
      const base = "/api/" + path + "runs/" + r.rid;
      const job = await api(path + "runs/" + r.rid);
      const d = job.result.data;
      const [a, b] = await Promise.all([
        pcm(base + "/original.wav"),
        d.take ? pcm(base + "/candidate.wav") : undefined,
      ]);
      if (id !== ticket.current) return;
      if (a.length < d.offset + d.samples || b?.length !== d.meta?.samples)
        throw Error("试听样点与清单不符");
      setPair({ ...d, a, b, options: job.result.rows });
      const cut = d.choose[d.line.id] === d.take ? d.regions[d.line.id] : null;
      left(cut?.[0] ?? 0);
      right(cut?.[1] ?? d.samples);
      soften(cut?.[2] ?? Math.min(240, Math.floor(d.samples / 2)));
      choose("A");
    } catch (e) {
      if (id === ticket.current) {
        setPair(undefined);
        fail((e as Error).message);
      }
    } finally {
      if (id === ticket.current) setBusy(false);
    }
  }
  function audition(side: "A" | "B", whole = false, swap = false) {
    if (!pair) return;
    const old = transport.current;
    const start = swap && old ? old.start : whole ? 0 : offset + lo;
    const end = swap && old ? old.end : whole ? pair.a.length : offset + hi;
    const cursor = swap && old ? current() : start;
    stop();
    choose(side);
    fail("");
    if (end <= start) return;
    try {
      const ctx = (context.current ??= new AudioContext({ sampleRate: rate }));
      void ctx.resume().catch(() => fail("浏览器拒绝播放，请检查音频权限"));
      const raw = ctx.createBuffer(1, pair.a.length, rate),
        out = raw.getChannelData(0);
      out.set(pair.a);
      if (side === "B" && pair.b) {
        if (!valid) throw Error("选区缺少录音，或淡化过长");
        for (let i = lo; i < hi; i++) {
          const t = Math.min(
            1,
            (i - lo + 1) / (fade + 1),
            (hi - i) / (fade + 1),
          );
          out[offset + i] = t * (pair.b[i] || 0) + (1 - t) * pair.a[offset + i];
        }
      }
      const node = ctx.createBufferSource();
      node.buffer = raw;
      node.loop = loop;
      node.loopStart = start / rate;
      node.loopEnd = end / rate;
      node.connect(ctx.destination);
      node.onended = () => {
        if (transport.current?.node === node) {
          transport.current = null;
          node.disconnect();
          active(false);
          move(undefined);
        }
      };
      const time = ctx.currentTime;
      node.start(
        time,
        Math.min(end - 1, cursor) / rate,
        loop ? undefined : Math.max(1, end - cursor) / rate,
      );
      transport.current = {
        node,
        start,
        end,
        time: time - (cursor - start) / rate,
      };
      active(true);
    } catch (e) {
      fail((e as Error).message);
    }
  }
  const changed = () => {
    stop();
    agree(false);
    tell("");
  };
  const x = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    return bound(((e.clientX - r.left) / r.width) * n, n);
  };
  const upload = async () => {
    if (!pair || !file || busy || !auth) return;
    stop();
    setBusy(true);
    fail("");
    tell("");
    try {
      const form = new FormData();
      form.append(
        "input",
        JSON.stringify({
          actor,
          first: pair.line.id,
          until,
          sheet: pair.sheet,
          ok: auth,
        }),
      );
      form.append("wav1", file, file.name);
      const r = await api(path + "run/n058", "POST", form);
      await load(pair.line.id, r.rid);
    } catch (e) {
      fail((e as Error).message);
      setBusy(false);
    }
  };
  const commit = async (reset: boolean) => {
    if (!pair || busy || off) return;
    stop();
    setBusy(true);
    fail("");
    tell("");
    const uid = pair.line.id;
    const choices = { ...pair.choose },
      regions = { ...pair.regions };
    delete choices[uid];
    delete regions[uid];
    if (!reset) {
      choices[uid] = pair.take;
      regions[uid] = [lo, hi, fade];
    }
    try {
      const r = await api(path + "run/x402", "POST", {
        choose: choices,
        regions,
        review,
        head: pair.head,
        sheet: pair.sheet,
      });
      const job = await api(path + "runs/" + r.rid);
      setPair({
        ...pair,
        head: r.rid,
        choose: choices,
        regions,
        unavailable: [],
      });
      saved(job.result.data.sha256);
      agree(false);
      tell(
        (reset ? "已恢复原声" : "已写入选区") +
          " · 请重新渲染逐句选录" +
          (job.result.warnings.length
            ? " · " + job.result.warnings.slice(0, 3).join(" / ")
            : ""),
      );
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="tl8-wave" aria-label="逐句选录">
      <div className="tl8-row">
        <b>旁白 · 48 kHz</b>
        <button type="button" disabled={off || busy} onClick={() => load()}>
          <Headphones />
          {busy ? "读取中…" : pair ? "重新读取" : "打开波形"}
        </button>
      </div>
      {!pair && (
        <small>初次打开会建立校音单。可直接收录授权 WAV，再逐句对听。</small>
      )}
      {error && <small role="alert">{error}</small>}
      {pair && (
        <fieldset disabled={busy}>
          <div className="tl8-row">
            <button
              type="button"
              disabled={!index}
              title="上一句"
              aria-label="上一句"
              onClick={() => load(pair.lines[index - 1].id)}
            >
              <SkipBack />
            </button>
            <select
              aria-label="试听句号"
              value={pair.line.id}
              onChange={(e) => load(e.target.value)}
            >
              {pair.lines.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.id}
                  {pair.choose[l.id] ? " · 已选录" : ""}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={index + 1 >= pair.lines.length}
              title="下一句"
              aria-label="下一句"
              onClick={() => load(pair.lines[index + 1].id)}
            >
              <SkipForward />
            </button>
            <small>
              {index + 1} / {pair.lines.length}
            </small>
          </div>
          <div>{pair.line.text}</div>
          <details key={pair.line.id + pair.take}>
            <summary>加入本句 WAV · 48 kHz 单声道 16 位</summary>
            <div className="tl8-upload">
              <input
                type="file"
                accept=".wav"
                aria-label="本句 WAV 文件"
                onChange={(e) => {
                  permit(false);
                  attach(e.target.files?.[0]);
                }}
              />
              <input
                aria-label="授权凭证编号"
                placeholder="授权凭证编号"
                maxLength={80}
                value={actor}
                onChange={(e) => {
                  setActor(e.target.value);
                  permit(false);
                }}
              />
              <label>
                授权截止
                <input
                  aria-label="本句授权截止"
                  type="date"
                  value={until}
                  onChange={(e) => {
                    setUntil(e.target.value);
                    permit(false);
                  }}
                />
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={auth}
                  onChange={(e) => permit(e.target.checked)}
                />
                已获本次录音内部使用许可
              </label>
              <button
                type="button"
                disabled={off || !auth || !actor.trim() || !file || !until}
                onClick={upload}
              >
                保存为候选
              </button>
            </div>
          </details>
          <select
            aria-label="录音候选"
            value={pair.take}
            disabled={!pair.options.length}
            onChange={(e) => load(pair.line.id, e.target.value)}
          >
            {!pair.options.length && (
              <option value="">本句仅原声 · 在 n058 收录</option>
            )}
            {pair.options.map((o) => {
              const id = o["记录编号"];
              return (
                <option value={id} key={id}>
                  {id.slice(0, 8)} ·{" "}
                  {o["超窗帧"] ? "超窗 " + o["超窗帧"] + " 帧" : "窗内"}
                  {pair.choose[pair.line.id] === id ? " · 已采用" : ""}
                </option>
              );
            })}
          </select>
          {pair.meta && (
            <small>
              {pair.meta.actor} · 至 {pair.meta.until} ·{" "}
              {secs(pair.meta.samples)}
            </small>
          )}
          {overflow && (
            <small role="alert">
              超窗 {pair.meta?.extra} 帧，B 只听窗内部分。请延镜或重录。
            </small>
          )}
          <div className="tl8-row tl8-legend">
            <small>A · 原声</small>
            <small>B · {pair.b ? "补录" : "暂无补录"}</small>
            <small>{playing ? "试听中" : "拖动选区"}</small>
          </div>
          <svg
            viewBox="0 0 640 120"
            preserveAspectRatio="none"
            className="tl8-audio"
            aria-label="A 原声 B 补录，拖选样点"
            role="img"
            onPointerDown={(e) => {
              if (e.button || busy) return;
              changed();
              e.currentTarget.setPointerCapture(e.pointerId);
              drag.current = x(e);
            }}
            onPointerMove={(e) => {
              if (
                !e.currentTarget.hasPointerCapture(e.pointerId) ||
                drag.current === null
              )
                return;
              const k = x(e);
              if (drag.current === k) return;
              left(Math.min(k, drag.current));
              right(Math.max(k, drag.current));
            }}
            onPointerUp={() => (drag.current = null)}
            onPointerCancel={() => (drag.current = null)}
          >
            <path
              d="M0 30H640M0 91H640M160 0V120M320 0V120M480 0V120"
              stroke="#364252"
              fill="none"
            />
            <path d={a} stroke="#8ebee9" />
            <path d={b} stroke="#85e5cc" />
            <rect
              x={(640 * lo) / n}
              y="1"
              width={(640 * Math.max(0, hi - lo)) / n}
              height="118"
              fill="#97d6ff22"
              stroke="#f6c186"
              strokeWidth="2"
            />
            {cursor !== undefined && (
              <path
                d={`M${(640 * cursor) / n} 0V120`}
                stroke="#fff"
                strokeWidth="3"
              />
            )}
          </svg>
          <div className="tl8-row">
            <output>
              {secs(lo)} – {secs(hi)}
            </output>
            <small>
              选区 {secs(Math.max(0, hi - lo))} · 整句 {secs(n)}
            </small>
            <button
              type="button"
              onClick={() => {
                changed();
                left(0);
                right(n);
              }}
            >
              全选
            </button>
          </div>
          <div className="tl8-points">
            {[
              ["入点", lo, left],
              ["出点", hi, right],
              ["淡化", fade, soften],
            ].map(([name, value, set], i) => (
              <label key={String(name)}>
                {String(name)}
                <input
                  type="number"
                  min="0"
                  aria-label={name + "样点"}
                  max={i === 2 ? 4800 : n}
                  value={Number(value)}
                  onChange={(e) => {
                    changed();
                    (set as (n: number) => void)(
                      bound(+e.target.value, i === 2 ? 4800 : n),
                    );
                  }}
                />
              </label>
            ))}
          </div>
          <small>
            单位为样点，出点不含。B 按选区与淡化混音，短录音尾端补静音。
          </small>
          {pair.b && !valid && (
            <small role="alert">
              检查选区和淡化长度，淡化不能超过选区一半。
            </small>
          )}
          <div className="tl8-row">
            {(["A", "B"] as const).map((side) => (
              <button
                type="button"
                key={side}
                aria-pressed={choice === side}
                disabled={side === "B" && !valid}
                onClick={() => audition(side, false, playing)}
              >
                {side === "A" ? "A 原声" : "B 选区"}
              </button>
            ))}
            <button type="button" onClick={() => audition(choice, true)}>
              连听前后句
            </button>
            <button
              type="button"
              title="循环试听"
              aria-label="循环试听"
              aria-pressed={loop}
              onClick={() => {
                stop();
                repeat(!loop);
              }}
            >
              <Repeat2 />
            </button>
            <button
              type="button"
              title="停止试听"
              aria-label="停止试听"
              disabled={!playing}
              onClick={stop}
            >
              <Square />
            </button>
          </div>
          {(pair.b || pair.unavailable.length > 0) && (
            <>
              {pair.unavailable.length > 0 && (
                <small role="alert">
                  以下选录已失效，写入时将恢复原声或采用本次新选择。
                  {pair.unavailable.join("、")}
                </small>
              )}
              <label>
                <input
                  type="checkbox"
                  checked={review}
                  onChange={(e) => agree(e.target.checked)}
                />
                已核对本次选录的许可、讲者与读法
                {pair.unavailable.length > 0 ? "，同意移除上述失效选录" : ""}
              </label>
              <div className="tl8-row">
                {(pair.choose[pair.line.id] ||
                  pair.unavailable.includes(pair.line.id)) && (
                  <button
                    type="button"
                    disabled={!review || off}
                    onClick={() => commit(true)}
                  >
                    恢复本句原声
                  </button>
                )}
                <button
                  type="button"
                  className="tl8-commit"
                  disabled={!valid || overflow || off || !review}
                  onClick={() => commit(false)}
                >
                  写入选区
                </button>
              </div>
            </>
          )}
          {note && <small role="status">{note}</small>}
        </fieldset>
      )}
    </section>
  );
}
