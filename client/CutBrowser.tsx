import { ReviewPins, useMasterProof } from "./ReviewPins";
import { useEditKeys } from "./EditKeyBindings";
import { composing, editKey, displayKey } from "./EditKeys";
import { frameStamp } from "./timecode";
import { useEffect, useLayoutEffect, useId, useRef, useState } from "react";
import {
  Aperture,
  Camera,
  ChevronRight,
  Clapperboard,
  LockKeyhole,
  Pause,
  Play,
  Repeat2,
  Scan,
  StepBack,
  StepForward,
  Volume2,
  VolumeX,
  Film,
  RotateCcw,
} from "lucide-react";
import "./film.css";
import { fileURL, type Project } from "./model";

type Segment = { id: string; start_frame: number; end_frame: number };
export function CutBrowser({
  p,
  initial,
  inspect,
}: {
  p: Project;
  initial: number;
  inspect: (i: number, local: number) => void;
}) {
  const keys = useEditKeys();
  const ref = useRef<HTMLVideoElement>(null);
  const [pos, step] = useState(initial);
  const [frame, locate] = useState(0);
  const [error, fail] = useState(false);
  const [ready, loaded] = useState(false);
  const refList = useRef<HTMLDivElement>(null);
  const original = p.data.shots;
  const report = p.report;
  const rows: Segment[] = report?.shots || [];
  const fps = report?.fps;
  const timed =
    p.status === "ready" &&
    fps > 0 &&
    rows.length === original.length &&
    rows.every((r, i) => r.id === original[i].id);
  const row = original[pos];
  const proof = useMasterProof(p, timed);
  const stamp = (f: number) => frameStamp(f, fps);
  const total = rows.at(-1)?.end_frame || 0;
  function sync(n: number) {
    const q = Math.min(total - 1, Math.max(0, n));
    const index = rows.findIndex((r) => r.start_frame <= q && q < r.end_frame);
    if (index !== -1) {
      step(index);
      locate(q);
    }
  }
  function seekFrame(n: number) {
    const el = ref.current;
    if (!el || !timed) return;
    el.pause();
    el.currentTime = (n + 0.5) / fps;
    sync(n);
  }
  const seek = (n: number) => {
    if (timed && ref.current) seekFrame(rows[n].start_frame);
    else step(n);
  };
  useEffect(() => {
    const list = refList.current,
      button = list?.children[pos] as HTMLElement;
    if (
      list &&
      button &&
      (button.offsetTop < list.scrollTop ||
        button.offsetTop + button.offsetHeight >
          list.scrollTop + list.clientHeight)
    )
      list.scrollTop = button.offsetTop;
  }, [pos]);
  return (
    <section
      className="cutBrowser"
      aria-label="已保存版本的镜头"
      tabIndex={0}
      onKeyDown={(e) => {
        if (
          !ready ||
          error ||
          e.altKey ||
          e.ctrlKey ||
          e.metaKey ||
          e.defaultPrevented ||
          (e.target as Element).closest(
            "input,select,textarea,video,[contenteditable]",
          )
        )
          return;
        const key = editKey(e.nativeEvent, keys);
        if (key !== "ArrowLeft" && key !== "ArrowRight") return;
        e.preventDefault();
        e.stopPropagation();
        const d = key === "ArrowRight" ? 1 : -1;
        if (e.shiftKey) seek(Math.max(0, Math.min(rows.length - 1, pos + d)));
        else seekFrame(Math.max(0, Math.min(total - 1, frame + d)));
      }}
    >
      <div className="cutHeading">
        <Clapperboard />
        <b>原片 · R{p.v}</b>
        <small>
          {timed ? rows.length + " 镜  /  " + fps + " fps" : "原始分镜"}
        </small>
      </div>
      <div className="cutBody">
        <div className="cutPlayer">
          {timed && !error ? (
            <video
              ref={ref}
              src={proof.src}
              poster={fileURL(p, "poster.jpg")}
              controls
              playsInline
              preload="auto"
              aria-label="原片播放"
              onLoadedMetadata={() => {
                seek(initial);
                loaded(true);
              }}
              onError={() => fail(true)}
              onTimeUpdate={(e) => {
                if (ready)
                  sync(Math.floor(e.currentTarget.currentTime * fps + 0.0001));
              }}
            />
          ) : (
            <p>
              {error
                ? "无法读取原片。仍可选择镜头核对原文。"
                : "本版还未生成成片，选择镜头可核对原文。"}
            </p>
          )}
        </div>
        <div className="cutIndex" ref={refList}>
          {original.map((shot, i) => (
            <button
              key={shot.id}
              aria-pressed={i === pos}
              onClick={() => seek(i)}
            >
              <span>{shot.id}</span>
              <b>{shot.title}</b>
              {shot.locked && <LockKeyhole aria-label="锁定" />}
              <small>
                {timed
                  ? stamp(rows[i].start_frame) +
                    "　·　" +
                    ((rows[i].end_frame - rows[i].start_frame) / fps).toFixed(
                      2,
                    ) +
                    " 秒"
                  : shot.source}
              </small>
            </button>
          ))}
        </div>
      </div>
      {ready && !error && (
        <div className="cutStepper">
          <button
            aria-label="原片上一帧"
            disabled={frame === 0}
            onClick={() => seekFrame(frame - 1)}
          >
            <StepBack />
          </button>
          <TimecodeField
            frame={frame}
            frames={total}
            fps={fps}
            name="编排原片时码"
            seek={seekFrame}
            pause={() => ref.current?.pause()}
          />
          <button
            aria-label="原片下一帧"
            disabled={frame >= total - 1}
            onClick={() => seekFrame(frame + 1)}
          >
            <StepForward />
          </button>
          <small>
            {row.id} · 本镜 F{frame - rows[pos].start_frame}
          </small>
        </div>
      )}
      {timed && !error && (
        <ReviewPins
          proof={proof}
          project={p}
          frames={total}
          fps={fps}
          target="master"
          auto
          media={ref}
          view="原片"
          seek={seekFrame}
        />
      )}
      <div className="cutSource">
        <div>
          <small>{row.source}</small>
          <p>{row.quote || row.narration}</p>
        </div>
        <button
          onClick={() => {
            const f =
              ready && ref.current
                ? Math.min(
                    total - 1,
                    Math.floor(ref.current.currentTime * fps + 0.0001),
                  )
                : 0;
            const target =
              ready && ref.current
                ? rows.findIndex(
                    (row) => row.start_frame <= f && f < row.end_frame,
                  )
                : -1;
            inspect(
              target >= 0 ? target : pos,
              target >= 0 ? f - rows[target].start_frame : 0,
            );
          }}
        >
          镜头设置
          <ChevronRight />
        </button>
      </div>
    </section>
  );
}

export function TimecodeField({
  frame,
  frames,
  fps = 24,
  seek,
  name,
  pause,
  onDone,
}: {
  frame: number;
  frames: number;
  fps?: number;
  seek: (frame: number) => void;
  name: string;
  pause?: () => void;
  onDone?: () => void;
}) {
  const [text, edit] = useState<string | null>(null);
  const [invalid, warn] = useState(false);
  const errorId = useId();
  function reset() {
    edit(null);
    warn(false);
  }
  return (
    <span className="ftTimecode">
      <input
        aria-label={name}
        aria-invalid={invalid}
        aria-describedby={invalid ? errorId : undefined}
        title="输入分:秒:帧或帧号，按 Enter 定位，Esc 取消"
        value={text ?? frameStamp(frame, fps)}
        onFocus={(e) => {
          pause?.();
          e.currentTarget.select();
        }}
        onChange={(e) => {
          edit(e.target.value);
          warn(false);
        }}
        onBlur={reset}
        onKeyDown={(e) => {
          if (composing(e.nativeEvent) || !["Enter", "Escape"].includes(e.key))
            return;
          e.preventDefault();
          e.stopPropagation();
          const v = e.currentTarget;
          if (e.key === "Escape") {
            v.blur();
            onDone?.();
            return;
          }
          const input = v.value.trim().replaceAll("：", ":");
          const parts = input.match(/^(\d{1,4}):([0-5]?\d):(\d{1,2})$/);
          const n =
            parts && +parts[3] < fps
              ? (+parts[1] * 60 + +parts[2]) * fps + +parts[3]
              : /^[fF]?\d+$/.test(input)
                ? Number(input.replace(/^[fF]/, ""))
                : NaN;
          if (!Number.isInteger(n) || n < 0 || n >= frames) {
            warn(true);
            v.select();
            return;
          }
          seek(n);
          v.blur();
          onDone?.();
        }}
      />
      {invalid && (
        <span id={errorId} role="alert">
          输入 0–{frames - 1} 的帧号，或分:秒:帧
        </span>
      )}
    </span>
  );
}

export function ShotMonitor({
  p,
  initialFrame,
  idx,
  changed,
  select,
}: {
  p: Project;
  idx: number;
  initialFrame: number;
  changed: boolean;
  select: (n: number) => void;
}) {
  const shot = p.data.shots[idx];
  const keys = useEditKeys();
  const fps = p.report?.fps;
  const clip = p.report?.shots?.[idx];
  const frames = clip?.frames;
  const video = useRef<HTMLVideoElement>(null);
  const [f, step] = useState(0);
  const [playing, play] = useState(false);
  const [loop, repeat] = useState(false);
  const [mute, muteSound] = useState(false);
  const [safe, guides] = useState(false);
  const [error, fail] = useState(false);
  const [attempt, retry] = useState(0);
  const [ready, loaded] = useState(false);
  const [feedback, tell] = useState("");
  const [seeking, wait] = useState(false);
  const timed =
    p.status === "ready" &&
    clip?.id === shot.id &&
    Number.isInteger(fps) &&
    fps > 0 &&
    Number.isInteger(frames) &&
    frames > 0;
  const proof = useMasterProof(p, timed, shot.id + ".mp4");
  const initial = timed
    ? Math.min(frames - 1, Math.max(0, initialFrame || 0))
    : 0;
  const startFrame = useRef(0);
  useLayoutEffect(() => {
    startFrame.current = initial;
    loaded(false);
    fail(false);
    play(false);
    wait(false);
    tell("");
    step(initial);
  }, [shot.id]);
  const current = () =>
    Math.max(
      0,
      Math.min(
        frames - 1,
        Math.floor((video.current?.currentTime || 0) * fps + 0.0001),
      ),
    );
  function seek(n: number) {
    const el = video.current;
    if (!el || !ready) return;
    el.pause();
    const frame = Math.max(0, Math.min(frames - 1, n));
    el.currentTime = (frame + 0.5) / fps;
    step(frame);
    tell("");
  }
  function toggle() {
    const el = video.current;
    if (!el || !ready) return;
    tell("");
    if (!el.paused) el.pause();
    else {
      if (el.ended || f === frames - 1) el.currentTime = 0;
      void el.play().catch((e) => {
        if (e.name !== "AbortError") tell("无法开始播放，请重试。");
      });
    }
  }
  useEffect(() => {
    const el = video.current;
    if (!el || !playing) return;
    let raf = 0;
    function read() {
      if (!el || el.paused) return;
      step(current());
      raf = requestAnimationFrame(read);
    }
    function pause() {
      if (document.hidden) el?.pause();
    }
    raf = requestAnimationFrame(read);
    document.addEventListener("visibilitychange", pause);
    return () => {
      cancelAnimationFrame(raf);
      document.removeEventListener("visibilitychange", pause);
    };
  }, [playing]);
  function capture() {
    const el = video.current;
    if (!el || el.seeking || el.readyState < 2) return;
    el.pause();
    const frame = current();
    const canvas = document.createElement("canvas");
    canvas.width = el.videoWidth;
    canvas.height = el.videoHeight;
    const context = canvas.getContext("2d");
    if (!context) {
      tell("当前浏览器无法导出画面。");
      return;
    }
    try {
      context.drawImage(el, 0, 0);
      canvas.toBlob((blob) => {
        if (!blob) {
          tell("本帧导出失败，请重试。");
          return;
        }
        const link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        link.download = shot.id + "-R" + p.v + "-F" + frame + ".png";
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(link.href), 30000);
        tell("已请求下载本镜 F" + frame + " · PNG");
      }, "image/png");
    } catch {
      tell("无法导出本帧，请重新载入。");
    }
  }
  function shortcuts(e: React.KeyboardEvent) {
    if (
      e.defaultPrevented ||
      e.ctrlKey ||
      e.metaKey ||
      e.altKey ||
      composing(e.nativeEvent) ||
      (e.target as Element).closest("input,select,textarea,[contenteditable]")
    )
      return;
    const key = editKey(e.nativeEvent, keys);
    const by = e.shiftKey ? 5 : 1;
    if (key === "ArrowLeft") seek(f - by);
    else if (key === "ArrowRight") seek(f + by);
    else if (key === "ArrowUp" && idx > 0) select(idx - 1);
    else if (key === "ArrowDown" && idx < p.data.shots.length - 1)
      select(idx + 1);
    else if (key === "Home") seek(0);
    else if (key === "End") seek(frames - 1);
    else if (key === " " && !(e.target as Element).closest("button") && !e.repeat) toggle();
    else return;
    e.preventDefault();
    e.stopPropagation();
  }
  return (
    <section
      className="shotMonitor"
      aria-label="本镜监视器"
      tabIndex={0}
      onKeyDown={shortcuts}
    >
      <div className="shotMeta">
        <Film />
        <b>{shot.id}</b>
        <small>
          {timed ? "原片 R" + p.v + " · " + fps + " fps" : "分镜 R" + p.v}
        </small>
        {changed && <small className="shotDraft">不含草稿</small>}
        <div className="shotExtras">
          {timed && !error && (
            <>
              <button
                aria-pressed={safe}
                title="显示动作与字幕安全框"
                aria-label="安全框"
                onClick={() => guides(!safe)}
              >
                <Scan />
              </button>
              <button
                aria-label="导出本帧 PNG"
                title="按原始尺寸导出本帧 PNG"
                onClick={capture}
                disabled={!ready || seeking}
              >
                <Camera />
              </button>
            </>
          )}
        </div>
      </div>
      <div className="shotStage">
        {timed && !error ? (
          <div className="shotImage">
            <video
              key={shot.id + "." + attempt}
              aria-label={shot.title + " · 本镜原片"}
              ref={video}
              playsInline
              muted={mute}
              loop={loop}
              preload="auto"
              src={proof.src}
              onError={() => {
                fail(true);
                play(false);
                loaded(false);
                wait(false);
              }}
              onLoadedMetadata={(e) => {
                if (startFrame.current > 0)
                  e.currentTarget.currentTime =
                    (startFrame.current + 0.5) / fps;
              }}
              onLoadedData={() => loaded(true)}
              onPlay={() => play(true)}
              onPause={() => {
                play(false);
                step(current());
              }}
              onSeeking={() => wait(true)}
              onSeeked={() => {
                wait(false);
                step(current());
              }}
              onEnded={() => step(frames - 1)}
              onClick={toggle}
            />
            {!ready && <small role="status">正在读取镜头…</small>}
            {safe && <div className="shotGuides" aria-hidden="true" />}
          </div>
        ) : (
          <div className="shotOffline">
            <Aperture />
            <b>{shot.title}</b>
            <small>
              {error ? "暂时无法读取本镜原片" : "生成本版后，可在此逐帧核对"}
            </small>
            {error && (
              <button
                onClick={() => {
                  step(0);
                  retry((n) => n + 1);
                  fail(false);
                }}
              >
                <RotateCcw />
                重新载入
              </button>
            )}
          </div>
        )}
      </div>
      {timed && !error && (
        <div className="shotConsole">
          <ReviewPins
            proof={proof}
            project={p}
            frames={frames}
            offset={clip.start_frame}
            fps={fps}
            target="master"
            media={video}
            view="本镜"
            seek={seek}
          />
          <input
            type="range"
            min={0}
            max={frames - 1}
            value={f}
            disabled={!ready}
            aria-label="本镜播放头"
            aria-valuetext={frameStamp(f, fps) + " · 第 " + f + " 帧"}
            onChange={(e) => seek(+e.target.value)}
          />
          <div className="shotTransport">
            <TimecodeField
              key={shot.id}
              name="本镜时码"
              frame={f}
              frames={frames}
              fps={fps}
              seek={seek}
              pause={() => video.current?.pause()}
            />
            <div className="shotControls">
              <button
                title={"上一帧 · " + displayKey(keys.ArrowLeft)}
                aria-label="本镜上一帧"
                disabled={!ready || !f}
                onClick={() => seek(f - 1)}
              >
                <StepBack />
              </button>
              <button
                className="shotPlay"
                title="播放或暂停 · 空格"
                aria-label={playing ? "暂停本镜" : "播放本镜"}
                disabled={!ready}
                onClick={toggle}
              >
                {playing ? <Pause /> : <Play />}
              </button>
              <button
                title={"下一帧 · " + displayKey(keys.ArrowRight)}
                aria-label="本镜下一帧"
                disabled={!ready || f === frames - 1}
                onClick={() => seek(f + 1)}
              >
                <StepForward />
              </button>
            </div>
            <div className="shotAudio">
              <button
                title="循环播放本镜"
                aria-label="循环本镜"
                aria-pressed={loop}
                onClick={() => repeat(!loop)}
              >
                <Repeat2 />
              </button>
              {p.report.audio && (
                <button
                  title={mute ? "恢复声音" : "静音"}
                  aria-label="本镜静音"
                  aria-pressed={mute}
                  onClick={() => muteSound(!mute)}
                >
                  {mute ? <VolumeX /> : <Volume2 />}
                </button>
              )}
              <small>
                F{f} / {frames - 1}
              </small>
            </div>
          </div>
          <div className="shotFoot">
            <small>成片 {frameStamp(clip.start_frame + f, fps)}</small>
            <small role="status">
              {feedback ||
                (frames / fps).toFixed(2) + " 秒 · " + frames + " 帧"}
            </small>
          </div>
        </div>
      )}
    </section>
  );
}
