import { useEffect, useRef, useState } from "react";
import type { Cut } from "./Timeline8";
import { Play, Square, LocateFixed } from "lucide-react";

type Cue = { start: number; end: number; text: string };
type Props = {
  job: any;
  cuts: Cut[];
  url: string;
  source?: string;
  frame: number;
  seek: (f: number) => void;
};

export default function IssueContext({
  job,
  cuts,
  url,
  source,
  frame,
  seek,
}: Props) {
  const { nodes, review = [] } = job.result.data as {
    nodes: { source: number; start: number; frames: number }[];
    review?: Cue[];
  };
  const index = Math.max(0, nodes.filter((n) => n.start <= frame).length - 1);
  const cut = cuts[index],
    n = nodes[index];
  const sourceFrame = n ? n.source + frame - n.start : frame;
  const cue = Math.max(0, review.filter((l) => l.start <= frame).length - 1);
  const lines = review.slice(Math.max(0, cue - 1), cue + 2);
  const a = useRef<HTMLVideoElement>(null),
    b = useRef<HTMLVideoElement>(null),
    end = useRef<number | null>(null);
  const [playing, active] = useState(false),
    [error, fail] = useState("");
  const locate = () => {
    if (a.current) a.current.currentTime = (sourceFrame + 0.5) / 24;
    if (b.current) b.current.currentTime = (frame + 0.5) / 24;
  };
  function stop() {
    b.current?.pause();
    end.current = null;
    active(false);
  }
  useEffect(() => {
    stop();
    locate();
    fail("");
  }, [frame]);
  const play = async () => {
    const el = b.current;
    if (!el || !lines.length) return;
    if (playing) {
      stop();
      return;
    }
    el.currentTime = lines[0].start / 24;
    end.current = lines.at(-1)!.end / 24;
    try {
      await el.play();
      active(true);
    } catch {
      stop();
      fail("未能播放，请检查浏览器播放权限");
    }
  };
  useEffect(() => {
    if (!playing) return;
    let id = 0;
    function tick() {
      if (!b.current || end.current === null) return;
      if (b.current.currentTime >= end.current) {
        stop();
        locate();
      } else id = requestAnimationFrame(tick);
    }
    tick();
    return () => cancelAnimationFrame(id);
  }, [playing]);
  if (!cut || !n)
    return (
      <div className="tl8-context" role="status">
        所选帧缺少对应镜头，请重新渲染并核对版本。
      </div>
    );
  return (
    <div className="tl8-context" role="region" aria-label="问题原文与对照">
      <div className="tl8-row">
        <b>
          F{frame} · {cut.id}
        </b>
        <button
          type="button"
          onClick={() => {
            stop();
            locate();
            seek(frame);
          }}
        >
          <LocateFixed />
          回到问题帧
        </button>
      </div>
      <div className="tl8-pair">
        {source && (
          <div>
            <small>A 原片 · F{sourceFrame}</small>
            <video
              aria-label="问题原片"
              muted
              playsInline
              preload="metadata"
              src={source}
              ref={a}
              onError={() => fail("原片暂时无法加载，请检查本机素材。")}
              onLoadedMetadata={locate}
            />
          </div>
        )}
        <div>
          <small>B 合成 · F{frame}</small>
          <video
            aria-label="问题成片"
            playsInline
            preload="metadata"
            src={url}
            ref={b}
            onError={() => {
              stop();
              fail("成片暂时无法加载，请重新渲染预览。");
            }}
            onEnded={() => {
              stop();
              locate();
            }}
            onLoadedMetadata={locate}
          />
        </div>
      </div>
      <small>
        {cut.shot.source || "来源未标注"} · {cut.claim}
      </small>
      <div>{cut.shot.quote || "未提供原文"}</div>
      {lines.length > 0 && (
        <>
          <div className="tl8-list">
            {lines.map((l) => (
              <button
                type="button"
                key={l.start}
                onClick={() => {
                  stop();
                  seek(l.start);
                }}
                aria-pressed={l.start <= frame && frame < l.end}
              >
                <code>F{l.start}</code>
                <span>{l.text}</span>
              </button>
            ))}
          </div>
          <button type="button" onClick={play}>
            {playing ? (
              <>
                <Square />
                停止连播
              </>
            ) : (
              <>
                <Play />
                成片连播前后句
              </>
            )}
          </button>
        </>
      )}
      {!lines.length && <small>缺少句窗，请重新渲染预览。</small>}
      {error && <small role="alert">{error}</small>}
    </div>
  );
}
