import { useEffect, useMemo, useState } from "react";
import { Pause, Play, SkipBack } from "lucide-react";
import type { Inputs } from "./LabModel";

type Point = [number, number, number];
const fmt = (n: number) =>
  n.toLocaleString("zh-CN", { maximumFractionDigits: 3 });

function projection(points: Point[], axis: 1 | 2) {
  let minX = Infinity,
    minY = Infinity,
    maxX = -Infinity,
    maxY = -Infinity;
  for (const p of points) {
    minX = Math.min(minX, p[0]);
    maxX = Math.max(maxX, p[0]);
    minY = Math.min(minY, p[axis]);
    maxY = Math.max(maxY, p[axis]);
  }
  const scale = 1 / Math.max((maxX - minX) / 284, (maxY - minY) / 104, 1e-9);
  return points.map((p) => [
    160 + (p[0] - (minX + maxX) / 2) * scale,
    74 - (p[axis] - (minY + maxY) / 2) * scale,
  ]);
}

export function WorkshopRail({ data }: { data: Inputs }) {
  const points = data.positions as Point[];
  const fps = Number(data.fps);
  const [frame, setFrame] = useState(0);
  const [axis, setAxis] = useState<1 | 2>(2);
  const [running, play] = useState(false);
  const xy = useMemo(() => projection(points, axis), [points, axis]);
  const path = useMemo(() => xy.map((p) => p.join(",")).join(" "), [xy]);
  const last = points.length - 1;
  useEffect(() => {
    if (!running) return;
    const started = performance.now(),
      base = frame === last ? 0 : frame;
    let id: number;
    function step(t: number) {
      const next = base + Math.max(0, Math.floor(((t - started) * fps) / 1000));
      setFrame(Math.min(next, last));
      if (next < last) id = requestAnimationFrame(step);
      else play(false);
    }
    id = requestAnimationFrame(step);
    return () => cancelAnimationFrame(id);
    // Capture the frame only on playback transitions, not on each tick.
  }, [running, fps, last]);
  return (
    <section className="workRail" aria-label="轨迹逐帧监看">
      <div className="labBar">
        <strong>机位轨迹</strong>
        <div role="group" aria-label="正交视图">
          {([2, 1] as const).map((a) => (
            <button
              key={a}
              type="button"
              aria-pressed={axis === a}
              onClick={() => setAxis(a)}
            >
              {a === 2 ? "俯视" : "正视"}
            </button>
          ))}
        </div>
      </div>
      <svg
        viewBox="0 0 320 144"
        role="img"
        aria-label={axis === 2 ? "相机 XZ 平面轨迹" : "相机 XY 平面轨迹"}
      >
        {Array.from({ length: 15 }, (_, i) => (
          <path key={i} stroke="#2c3945" d={`M${i * 20 + 20} 0V144`} />
        ))}
        {Array.from({ length: 7 }, (_, i) => (
          <path key={i} stroke="#2c3945" d={`M0 ${i * 20 + 12}H320`} />
        ))}
        <polyline
          points={path}
          fill="none"
          stroke="#62d9c8"
          strokeWidth="2.2"
          strokeLinejoin="round"
        />
        <circle cx={xy[0][0]} cy={xy[0][1]} r="4" fill="#c8e1f7" />
        <circle cx={xy[last][0]} cy={xy[last][1]} r="4" fill="#ffbe7b" />
        <circle
          cx={xy[frame][0]}
          cy={xy[frame][1]}
          r="6.5"
          fill="#15242e"
          stroke="#fff"
          strokeWidth="2"
        />
        <circle cx={xy[frame][0]} cy={xy[frame][1]} r="2.6" fill="#fff" />
      </svg>
      <div className="workTime">
        <button
          aria-label="回到首帧"
          onClick={() => {
            play(false);
            setFrame(0);
          }}
        >
          <SkipBack />
        </button>
        <button
          aria-label={running ? "暂停轨迹" : "播放轨迹"}
          onClick={() => play(!running)}
        >
          {running ? <Pause /> : <Play />}
        </button>
        <input
          type="range"
          min="0"
          max={last}
          value={frame}
          aria-label="逐帧定位"
          onChange={(e) => {
            play(false);
            setFrame(+e.target.value);
          }}
        />
        <output>
          {frame} / {last}
        </output>
      </div>
      <p>{points[frame].map((v, i) => "XYZ"[i] + " " + fmt(v)).join("　")} m</p>
      <small>
        {fps} fps · {(frame / fps).toFixed(3)} s · Y 向上，按当前平面适配
      </small>
    </section>
  );
}
