import { ReviewPins, useMasterProof } from "./ReviewPins";
import { useEditKeys } from "./EditKeyBindings";
import { composing, editKey, displayKey } from "./EditKeys";
import { useEffect, useRef, useState, type RefObject } from "react";
import {
  Captions,
  Film,
  Maximize,
  Minimize,
  Pause,
  Play,
  StepBack,
  StepForward,
  Volume2,
  VolumeX,
  RotateCcw,
} from "lucide-react";
import { fileURL, type Project } from "./model";
import { frameStamp } from "./timecode";

// The rendered master is authoritative. Markers use its frame offsets, never
// pending script lengths. Only the monitor needs frame-by-frame React updates.
export function MasterMonitor({
  p,
  screen,
  track,
}: {
  p: Project;
  screen: RefObject<HTMLVideoElement | null>;
  track: (frame: number) => void;
}) {
  const keys = useEditKeys();
  const root = useRef<HTMLDivElement>(null);
  const [frame, set] = useState(0),
    [playing, play] = useState(false),
    [muted, mute] = useState(false),
    [ready, enable] = useState(false),
    [expanded, expand] = useState(false),
    [cc, caption] = useState(false),
    [error, fail] = useState(""),
    [rate, speed] = useState(1),
    [fatal, broken] = useState(false);
  const { fps, frames, shots } = p.report;
  const proof = useMasterProof(p, true);
  const stamp = (f: number) => frameStamp(f, fps);
  const last = frames - 1;
  const project = (time: number) =>
    Math.max(0, Math.min(last, Math.floor(time * fps + 0.0001)));
  const seek = (n: number) => {
    const v = screen.current;
    if (!v || !ready) return;
    v.pause();
    v.currentTime = (n + 0.5) / fps;
    set(n);
    track(n);
  };
  const toggle = async () => {
    const v = screen.current;
    if (!v || !ready) return;
    fail("");
    if (!v.paused) {
      v.pause();
      return;
    }
    if (v.ended) v.currentTime = 0;
    try {
      await v.play();
    } catch (e) {
      if ((e as Error).name !== "AbortError") fail("未能开始播放，请重试");
    }
  };
  const fullscreen = async () => {
    try {
      if (document.fullscreenElement === root.current)
        await document.exitFullscreen();
      else if (document.fullscreenEnabled)
        await root.current?.requestFullscreen();
      else
        (
          screen.current as HTMLVideoElement & {
            webkitEnterFullscreen: () => void;
          }
        ).webkitEnterFullscreen();
    } catch {
      fail("当前窗口无法全屏");
    }
  };
  useEffect(() => {
    const change = () => expand(document.fullscreenElement === root.current);
    document.addEventListener("fullscreenchange", change);
    return () => document.removeEventListener("fullscreenchange", change);
  }, []);
  useEffect(() => {
    const v = screen.current;
    if (!v || !playing || !v.requestVideoFrameCallback) return;
    let id = 0;
    const render: VideoFrameRequestCallback = (_, data) => {
      set(project(data.mediaTime));
      id = v.requestVideoFrameCallback(render);
    };
    id = v.requestVideoFrameCallback(render);
    return () => v.cancelVideoFrameCallback(id);
  }, [screen, playing, frames, fps]);
  function sync(v: HTMLVideoElement) {
    const f = project(v.currentTime);
    if (!playing || !v.requestVideoFrameCallback) set(f);
    track(f);
  }
  function captions() {
    const t = screen.current?.textTracks[0];
    if (!t) return;
    t.mode = cc ? "hidden" : "showing";
    caption(!cc);
  }
  const canExpand =
    !!document.fullscreenEnabled ||
    "webkitEnterFullscreen" in HTMLVideoElement.prototype;
  return (
    <div
      className="masterMonitor"
      ref={root}
      role="group"
      aria-label="成片监视器"
      onKeyDown={(e) => {
        const node = e.target as HTMLElement;
        if (
          e.defaultPrevented ||
          e.altKey ||
          e.ctrlKey ||
          e.metaKey ||
          composing(e.nativeEvent) ||
          node.closest("button,select,input,textarea,[contenteditable]")
        )
          return;
        const key = editKey(e.nativeEvent, keys);
        if (key === " ") {
          e.preventDefault();
          if (!e.repeat) toggle();
        }
        if (key === "ArrowLeft" || key === "ArrowRight") {
          e.preventDefault();
          seek(
            Math.min(
              last,
              Math.max(0, frame + (key === "ArrowRight" ? 1 : -1)),
            ),
          );
        }
      }}
    >
      <div className="masterImage">
        <video
          ref={screen}
          playsInline
          tabIndex={0}
          aria-label={
            p.data.title +
            " · 成片预览，空格播放，" +
            displayKey(keys.ArrowLeft) +
            " / " +
            displayKey(keys.ArrowRight) +
            " 逐帧"
          }
          onClick={toggle}
          onDoubleClick={fullscreen}
          preload="auto"
          src={proof.src}
          poster={fileURL(p, "poster.jpg")}
          onLoadedData={() => {
            enable(true);
            broken(false);
            fail("");
          }}
          onTimeUpdate={(e) => sync(e.currentTarget)}
          onSeeked={(e) => sync(e.currentTarget)}
          onPlaying={() => play(true)}
          onPause={() => play(false)}
          onEnded={() => {
            play(false);
            set(last);
          }}
          onVolumeChange={(e) => mute(e.currentTarget.muted)}
          onError={() => {
            broken(true);
            enable(false);
            play(false);
            fail("无法载入本版成片");
          }}
        >
          <track
            kind="captions"
            src={fileURL(p, "captions.vtt")}
            srcLang="zh"
            label="简体中文"
            onError={() => {
              caption(false);
              fail("字幕未能载入");
            }}
          />
        </video>
        {error && (
          <div className="monitorError" role="alert">
            {error}
            <button
              onClick={() => {
                fail("");
                if (fatal) screen.current?.load();
              }}
            >
              {fatal ? (
                <>
                  <RotateCcw />
                  重试
                </>
              ) : (
                "知道了"
              )}
            </button>
          </div>
        )}
      </div>
      <div className="masterStrip">
        <ReviewPins
          proof={proof}
          project={p}
          frames={frames}
          fps={fps}
          target="master"
          media={screen}
          view="成片"
          seek={seek}
        />
        <div className="masterSeek">
          <input
            type="range"
            aria-label="成片进度"
            aria-valuetext={stamp(frame)}
            min={0}
            max={last}
            step={1}
            disabled={!ready}
            value={frame}
            onChange={(e) => seek(Number(e.target.value))}
          />
          {shots.slice(1).map((s: { start_frame: number; id: string }) => (
            <i
              key={s.id}
              style={{ left: (100 * s.start_frame) / frames + "%" }}
            />
          ))}
        </div>
        <div className="masterBar">
          <button
            disabled={!ready || frame === 0}
            aria-label="成片上一帧"
            className="masterStep"
            onClick={() => seek(frame - 1)}
          >
            <StepBack />
          </button>
          <button
            disabled={!ready}
            className="masterPlay"
            aria-label={playing ? "暂停成片" : "播放成片"}
            onClick={toggle}
          >
            {playing ? <Pause /> : <Play />}
          </button>
          <button
            disabled={!ready || frame >= last}
            aria-label="成片下一帧"
            className="masterStep"
            onClick={() => seek(frame + 1)}
          >
            <StepForward />
          </button>
          <output aria-live="off">
            {stamp(frame)}
            <span> / {stamp(frames)}</span>
          </output>
          <span className="masterInfo">
            <Film />
            {fps} fps
          </span>
          <select
            aria-label="成片倍速"
            value={rate}
            onChange={(e) => {
              const r = Number(e.target.value);
              if (screen.current) screen.current.playbackRate = r;
              speed(r);
            }}
          >
            {[0.5, 0.75, 1, 1.25, 1.5, 2].map((r) => (
              <option value={r} key={r}>
                {r}×
              </option>
            ))}
          </select>
          <button
            disabled={!ready}
            aria-label="外挂字幕"
            aria-pressed={cc}
            onClick={captions}
          >
            <Captions />
          </button>
          <button
            disabled={!ready}
            aria-label={muted ? "恢复成片声音" : "成片静音"}
            aria-pressed={muted}
            onClick={() => {
              if (screen.current) screen.current.muted = !muted;
            }}
          >
            {muted ? <VolumeX /> : <Volume2 />}
          </button>
          {canExpand && (
            <button
              aria-label={expanded ? "退出成片全屏" : "成片全屏"}
              onClick={fullscreen}
            >
              {expanded ? <Minimize /> : <Maximize />}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
