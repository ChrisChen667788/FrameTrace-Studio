import { useEditKeys } from "./EditKeyBindings";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  FastForward,
  Rewind,
  Play,
  Pause,
  Repeat2,
  X,
  ChevronFirst,
  ChevronLast,
} from "lucide-react";
import { frameStamp } from "./timecode";

type Marks = { start?: number; end?: number };
type Motion = { speed: number; loop: boolean };
const stopped: Motion = { speed: 0, loop: false };

// The edit list is timed at 24fps. These source-review marks include both
// endpoints. n046 trims use an exclusive out point, so convert only on apply.
export function useShuttle(
  frame: number,
  total: number,
  jump: (n: number) => void,
) {
  const [marks, mark] = useState<Marks>({});
  const [motion, move] = useState(stopped);
  const here = useRef(frame);
  const { speed, loop } = motion;
  const { start, end } = marks;
  const extent = start != null && end != null ? end - start + 1 : 0;
  const stop = () => move(stopped);
  useLayoutEffect(() => {
    here.current = frame;
  }, [frame]);
  useEffect(() => {
    if (!speed || !total) return;
    let id = 0,
      prev = performance.now(),
      fraction = 0;
    const lo = loop ? start! : 0,
      hi = loop ? end! : total - 1;
    const tick = (now: number) => {
      // No long catch-up burst after locking the computer or switching tabs.
      fraction +=
        (Math.max(0, Math.min(120, now - prev)) * 24 * Math.abs(speed)) / 1000;
      prev = now;
      const advance = Math.floor(fraction);
      if (advance) {
        fraction -= advance;
        const next = here.current + Math.sign(speed) * advance;
        if (!loop && (next < lo || next > hi)) {
          jump(speed > 0 ? hi : lo);
          move(stopped);
          return;
        }
        const span = hi - lo + 1;
        const n = lo + ((((next - lo) % span) + span) % span);
        here.current = n;
        jump(n);
      }
      id = requestAnimationFrame(tick);
    };
    const cancel = () => move(stopped);
    window.addEventListener("blur", cancel);
    document.addEventListener("visibilitychange", cancel);
    id = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(id);
      window.removeEventListener("blur", cancel);
      document.removeEventListener("visibilitychange", cancel);
    };
  }, [speed, loop, start, end, total, jump]);
  const transport = (dir: number) => {
    move((prev) => ({
      speed:
        dir *
        (Math.sign(prev.speed) === dir
          ? Math.min(4, 2 * Math.abs(prev.speed))
          : 1),
      loop: false,
    }));
  };
  const playPause = () => {
    if (speed) return stop();
    if (frame === total - 1) jump(0);
    move({ speed: 1, loop: false });
  };
  const seekMark = (dest?: number) => {
    stop();
    if (dest != null) jump(dest);
  };
  const toggle = () => {
    if (extent < 2) return;
    if (!loop && (frame < start! || frame >= end!)) jump(start!);
    move(loop ? stopped : { speed: 1, loop: true });
  };
  const setMark = (left: boolean) => {
    stop();
    mark(
      left
        ? { start: frame, end: end != null && end >= frame ? end : undefined }
        : {
            start: start != null && start <= frame ? start : undefined,
            end: frame,
          },
    );
  };
  const clear = () => {
    stop();
    mark({});
  };
  const shortcut = (e: React.KeyboardEvent, key: string) => {
    if (e.ctrlKey || e.metaKey) return false;
    const k = key.toLowerCase();
    if (e.altKey) {
      if (e.code !== "KeyX" || e.shiftKey) return false;
      clear();
    } else if (e.shiftKey) {
      if (k === "i" || k === "o") {
        seekMark(k === "i" ? start : end);
      } else if (k === " ") {
        if (!e.repeat) toggle();
      } else return false;
    } else if (k === "i" || k === "o") setMark(k === "i");
    else if (k === "k") stop();
    else if (k === "j" || k === "l") {
      if (!e.repeat) transport(k === "j" ? -1 : 1);
    } else return false;
    return true;
  };
  return {
    marks,
    extent,
    speed,
    loop,
    stop,
    clear,
    toggle,
    transport,
    playPause,
    seekMark,
    setMark,
    shortcut,
  };
}

export function ShuttleControls({
  state,
  trim,
}: {
  state: ReturnType<typeof useShuttle>;
  trim?: () => void;
}) {
  const keys = useEditKeys();
  const {
    speed,
    loop,
    extent,
    marks: { start, end },
  } = state;
  return (
    <>
      <div className="tl8-shuttle" role="group" aria-label="草剪巡帧与选区">
        <div>
          <button
            type="button"
            aria-label="反向巡帧"
            aria-keyshortcuts={keys.j}
            title={"反向巡帧 · " + keys.j + " 连按提速"}
            aria-pressed={speed < 0}
            onClick={() => state.transport(-1)}
          >
            <Rewind />
          </button>
          <button
            type="button"
            className="tl8-play"
            aria-label={speed ? "暂停巡帧" : "播放草剪"}
            aria-keyshortcuts={speed ? "Space " + keys.k : "Space"}
            title={speed ? "暂停巡帧 · 空格 / " + keys.k : "静音巡帧 · 空格"}
            onClick={state.playPause}
          >
            {speed ? (
              <Pause fill="currentColor" />
            ) : (
              <Play fill="currentColor" />
            )}
          </button>
          <button
            type="button"
            aria-label="正向巡帧"
            aria-keyshortcuts={keys.l}
            title={"正向巡帧 · " + keys.l + " 连按提速"}
            aria-pressed={speed > 0 && !loop}
            onClick={() => state.transport(1)}
          >
            <FastForward />
          </button>
          <small role="status">
            {speed
              ? (loop ? "循环" : speed < 0 ? "反向" : "正向") +
                " " +
                Math.abs(speed) +
                "×"
              : "巡帧"}
          </small>
        </div>
        <div className="tl8-marks">
          <button
            type="button"
            aria-label="标记入点"
            aria-keyshortcuts={keys.i}
            title={"标记入点 · " + keys.i + "，加 Shift 跳到入点"}
            aria-pressed={start != null}
            onClick={() => state.setMark(true)}
          >
            入点
          </button>
          <button
            type="button"
            aria-label="标记出点"
            aria-keyshortcuts={keys.o}
            title={"标记出点 · " + keys.o + "，加 Shift 跳到出点"}
            aria-pressed={end != null}
            onClick={() => state.setMark(false)}
          >
            出点
          </button>
          <button
            type="button"
            aria-label="循环巡帧"
            aria-keyshortcuts="Shift+Space"
            title="选区循环 · Shift + 空格"
            aria-pressed={loop}
            disabled={extent < 2}
            onClick={state.toggle}
          >
            <Repeat2 />
          </button>
          <button
            type="button"
            aria-label="清除入出点"
            aria-keyshortcuts="Alt+X"
            title="清除入出点 · Alt + X"
            disabled={start == null && end == null}
            onClick={state.clear}
          >
            <X />
          </button>
        </div>
      </div>
      {(start != null || end != null) && (
        <div className="tl8-rangeInfo" role="group" aria-label="选区定位与修剪">
          <div className="tl8-seekMarks">
            {start != null && (
              <button
                type="button"
                aria-label="跳到入点"
                aria-keyshortcuts="Shift+I"
                title={"跳到入点 · " + frameStamp(start) + " · Shift + I"}
                onClick={() => state.seekMark(start)}
              >
                <ChevronFirst />
                <span>{frameStamp(start)}</span>
              </button>
            )}
            {end != null && (
              <button
                type="button"
                aria-label="跳到出点"
                aria-keyshortcuts="Shift+O"
                title={"跳到出点 · " + frameStamp(end) + " · Shift + O"}
                onClick={() => state.seekMark(end)}
              >
                <span>{frameStamp(end)}</span>
                <ChevronLast />
              </button>
            )}
          </div>
          {extent > 0 && (
            <div className="tl8-trim">
              <small>选区 {extent} 帧 · 含首尾</small>
              {trim ? (
                <button
                  type="button"
                  onClick={trim}
                  title="仅保留本镜所选画格，后续镜头前移。写入前可撤销。"
                >
                  按选区修剪本镜
                </button>
              ) : (
                <small>同一可编辑镜内可修剪</small>
              )}
            </div>
          )}
        </div>
      )}
    </>
  );
}

// Keep only the last requested source frame while a decode is in flight.
// seeked retries the newest request, rather than queueing every pointer event.
export function useSourceFrame(
  ref: React.RefObject<HTMLVideoElement | null>,
  frame: number,
) {
  const target = useRef(frame);
  function flush() {
    const v = ref.current;
    if (!v || !v.readyState || v.seeking || v.error) return;
    v.pause();
    const time = Math.min((target.current + 0.5) / 24, v.duration);
    if (Number.isFinite(time) && Math.abs(v.currentTime - time) > 1 / 96)
      v.currentTime = time;
  }
  useLayoutEffect(() => {
    target.current = frame;
    flush();
  }, [frame]);
  return flush;
}
