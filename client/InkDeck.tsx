import { useRef, useState } from "react";
import { useSourceFrame } from "./TimelineTransport";
import { Eraser, PenLine } from "lucide-react";
import type { Cut, Edit } from "./Timeline8";
export type Stroke = {
  color: string;
  width: number;
  start: number;
  duration: number;
  points: [number, number][];
};
const palette = {
  "#88E5D3": "薄荷",
  "#FFCA78": "琥珀",
  "#FF837D": "珊瑚",
  "#FFFFFF": "白色",
};
type Props = {
  cut: Cut;
  frame: number;
  apply: (e: Edit) => void;
  off: boolean;
  video?: string;
  sourceFrame: number;
  style: React.CSSProperties;
};
export default function InkDeck({
  cut,
  frame,
  apply,
  off,
  video,
  sourceFrame,
  style,
}: Props) {
  const [color, setColor] = useState("#88E5D3"),
    [width, setWidth] = useState(8),
    [duration, setDuration] = useState(12);
  const [safeFrame, showFrame] = useState(true);
  const [live, draw] = useState<[number, number][]>([]);
  const movie = useRef<HTMLVideoElement>(null);
  const preview = useSourceFrame(movie, sourceFrame);
  const ink = cut.ink || [],
    disabled = off || ink.length >= 32;
  const point = (e: React.PointerEvent<SVGSVGElement>): [number, number] => {
    const r = e.currentTarget.getBoundingClientRect();
    return [
      Math.max(
        0,
        Math.min(1279, Math.round((1280 * (e.clientX - r.left)) / r.width)),
      ),
      Math.max(
        0,
        Math.min(719, Math.round((720 * (e.clientY - r.top)) / r.height)),
      ),
    ];
  };
  const paths = ink
    .filter((s) => s.start <= frame)
    .map((s) => ({
      ...s,
      points: s.points.slice(
        0,
        1 +
          Math.floor(
            ((s.points.length - 1) * (frame - s.start + 1)) / s.duration,
          ),
      ),
    }));
  const safeDuration = Math.max(1, Math.min(cut.frames - frame, duration));
  return (
    <section className="tl8-ink" aria-label="时序手绘板">
      <div className="tl8-row">
        <b>手绘标注 · F{frame}</b>
        <small>{ink.length} / 32 笔</small>
        <button
          type="button"
          disabled={!ink.length || off}
          onClick={() => apply({ action: "手绘", id: cut.id, stroke: null })}
        >
          <Eraser />
          移除末笔
        </button>
      </div>
      <div className="tl8-ink-surface" aria-disabled={disabled}>
        {video && (
          <video
            aria-label="标注参考画面"
            muted
            playsInline
            src={video}
            preload="metadata"
            ref={movie}
            onLoadedMetadata={preview}
            onSeeked={preview}
            style={style}
          />
        )}
        <svg
          viewBox="0 0 1280 720"
          preserveAspectRatio="none"
          role="img"
          aria-label="在当前帧绘制笔迹"
          onPointerDown={(e) => {
            if (disabled || e.button || !e.isPrimary) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            draw([point(e)]);
          }}
          onPointerMove={(e) => {
            if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
            const xy = point(e);
            draw((a) => {
              const prev = a.at(-1);
              return !prev ||
                a.length >= 511 ||
                Math.hypot(xy[0] - prev[0], xy[1] - prev[1]) < 2
                ? a
                : [...a, xy];
            });
          }}
          onPointerUp={(e) => {
            if (
              e.currentTarget.hasPointerCapture(e.pointerId) &&
              !disabled &&
              live.length
            ) {
              apply({
                action: "手绘",
                id: cut.id,
                stroke: {
                  color,
                  width,
                  start: frame,
                  duration: safeDuration,
                  points: [...live, point(e)],
                },
              });
            }
            draw([]);
          }}
          onPointerCancel={() => draw([])}
          onLostPointerCapture={() => draw([])}
        >
          {safeFrame && (
            <rect
              x="64"
              y="36"
              width="1152"
              height="648"
              stroke="#ffffff50"
              strokeWidth="2"
              strokeDasharray="12 8"
              fill="none"
            />
          )}
          {[
            ...paths,
            ...(live.length ? [{ points: live, width, color }] : []),
          ].map((s, i) => (
            <polyline
              key={i}
              fill="none"
              stroke={s.color}
              strokeWidth={s.width}
              strokeLinecap="round"
              strokeLinejoin="round"
              points={(s.points.length === 1
                ? [...s.points, ...s.points]
                : s.points
              )
                .map((p) => p.join(","))
                .join(" ")}
            />
          ))}
        </svg>
      </div>
      <div className="tl8-row">
        {Object.entries(palette).map(([k, t]) => (
          <button
            key={k}
            type="button"
            aria-pressed={color === k}
            aria-label={t + "笔"}
            title={t}
            className="tl8-swatch"
            onClick={() => setColor(k)}
          >
            <i style={{ background: k }} />
          </button>
        ))}
        <button
          type="button"
          aria-pressed={safeFrame}
          onClick={() => showFrame(!safeFrame)}
          title="只影响标注参考画面"
        >
          安全框
        </button>
        <label>
          线宽
          <select
            aria-label="画笔宽度"
            value={width}
            onChange={(e) => setWidth(+e.target.value)}
          >
            {[3, 5, 8, 12, 16, 24].map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
        <label>
          显现
          <select
            aria-label="笔迹显现帧数"
            value={duration}
            onChange={(e) => setDuration(+e.target.value)}
          >
            {[1, 6, 12, 24, 48, 96].map((k) => (
              <option key={k} value={k}>
                {k} 帧
              </option>
            ))}
          </select>
        </label>
      </div>
      {ink.length >= 32 && (
        <small role="status">本镜已达 32 笔上限，请先移除末笔。</small>
      )}
      <small>
        <PenLine size={12} /> 拖画后用方向键看显现过程。当前笔用 {safeDuration}{" "}
        帧，留到镜尾。虚线仅作安全框，标注固定在画面上。
        {!video && "底图待合成。"}
      </small>
    </section>
  );
}
