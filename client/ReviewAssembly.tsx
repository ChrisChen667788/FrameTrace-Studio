import { useEffect, useRef, useState } from "react";
import { RotateCcw, Minus, Plus } from "lucide-react";

type Point = [number, number];
type Shape = { faces: Point[][]; sprite: HTMLCanvasElement; offset: number };
const palette = [
  ["#41726d", "#265052", "#96e1c8"],
  ["#436888", "#2b475e", "#91c2ee"],
  ["#876957", "#664931", "#efc394"],
  ["#a58f29", "#916d15", "#ffe379"],
];

// Orthographic projection. All prisms occupy disjoint grid cells. Visiting the
// farthest rows and columns first resolves occlusion without a z-sort per frame.
function shape(
  angle: number,
  scale: number,
  kind: number,
  tone: number,
): Shape {
  const c = Math.cos(angle),
    s = Math.sin(angle);
  const w = 0.35 - kind * 0.015,
    d = 0.35 - (kind % 3) * 0.04,
    h = 0.56 + (kind % 4) * 0.1;
  function project(x: number, y: number, top: boolean): Point {
    const z = top ? h + (kind % 2 ? x * 0.42 : 0) : 0;
    return [
      scale * (c * x - s * y),
      scale * (0.66 * (s * x + c * y) - 0.751265 * z),
    ];
  }
  const corners = [
    [-w, -d],
    [w, -d],
    [w, d],
    [-w, d],
  ];
  const bottom = corners.map(([x, y]) => project(x, y, false)),
    top = corners.map(([x, y]) => project(x, y, true));
  function side(i: number) {
    const j = (i + 1) % 4;
    return [bottom[i], bottom[j], top[j], top[i]];
  }
  const faces = [side(s > 0 ? 1 : 3), side(c > 0 ? 2 : 0), top];
  const sprite = document.createElement("canvas");
  const offset = Math.ceil(scale * 1.45) + 2;
  sprite.width = sprite.height = offset * 2;
  const ctx = sprite.getContext("2d")!;
  ctx.translate(offset, offset);
  faces.forEach((face, i) => {
    ctx.beginPath();
    for (const [x, y] of face) ctx.lineTo(x, y);
    ctx.closePath();
    ctx.fillStyle = palette[tone][i];
    ctx.fill();
  });
  return { faces, sprite, offset };
}
function contains(face: Point[], x: number, y: number) {
  let sign = 0;
  for (let i = 0; i < 4; i++) {
    const [a, b] = face[i],
      [u, v] = face[(i + 1) % 4],
      q = (u - a) * (y - b) - (v - b) * (x - a);
    if (Math.abs(q) < 1e-7) continue;
    if (sign * q < 0) return false;
    sign = q;
  }
  return sign !== 0;
}
type Instance = { x: number; y: number; id: number; model: Shape };
export function draw(
  canvas: HTMLCanvasElement,
  angle: number,
  zoom: number,
  mixed: boolean,
  layer: number,
  active: number,
) {
  const ctx = canvas.getContext("2d", { alpha: false })!,
    W = canvas.width,
    H = canvas.height;
  ctx.fillStyle = "#10161c";
  ctx.fillRect(0, 0, W, H);
  ctx.imageSmoothingEnabled = true;
  const scale = zoom * Math.min(W / 94, H / 63);
  const s = Math.sin(angle),
    c = Math.cos(angle);
  const models = new Map<number, Shape>();
  const rows: Instance[] = [];
  for (let j = 0; j < 56; j++) {
    const y = c >= 0 ? j : 55 - j;
    for (let i = 0; i < 72; i++) {
      const x = s >= 0 ? i : 71 - i;
      const id = y * 72 + x + 1,
        tone = Math.floor(y / 19);
      if (layer >= 0 && layer !== tone) continue;
      const kind = mixed ? (x * 3 + y * 5) % 8 : 0;
      const color = id === active ? 3 : tone,
        key = kind * 4 + color;
      let model = models.get(key);
      if (!model) {
        model = shape(angle, scale, kind, color);
        models.set(key, model);
      }
      const px = W / 2 + scale * ((x - 35.5) * c - (y - 27.5) * s),
        py = H / 2 + scale * (0.66 * ((x - 35.5) * s + (y - 27.5) * c) + 0.25);
      const off = model.offset;
      rows.push({ x: px, y: py, id, model });
      if (px >= -off && py >= -off && px <= W + off && py <= H + off)
        ctx.drawImage(model.sprite, px - off, py - off);
    }
  }
  canvas.dataset.parts = String(rows.length);
  canvas.dataset.angle = String(angle);
  return rows;
}
export function pick(items: Instance[], px: number, py: number) {
  for (let i = items.length - 1; i >= 0; i--) {
    const { x, y, id, model } = items[i],
      u = px - x,
      v = py - y;
    if (
      Math.abs(u) <= model.offset &&
      Math.abs(v) <= model.offset &&
      model.faces.some((f) => contains(f, u, v))
    )
      return id;
  }
  return 0;
}

export default function Assembly() {
  const ref = useRef<HTMLCanvasElement>(null);
  const [open, expand] = useState(false),
    [layer, setLayer] = useState(-1),
    [zoom, magnify] = useState(1),
    [mixed, mix] = useState(false),
    [active, select] = useState(0);
  const angle = useRef(0.38),
    selection = useRef(0),
    frame = useRef(0),
    drag = useRef<{ id: number; x: number; y: number; angle: number } | null>(
      null,
    ),
    paint = useRef(() => {}),
    last = useRef<Instance[]>([]);
  useEffect(() => {
    selection.current = active;
    if (open) paint.current();
  }, [active]);
  useEffect(() => {
    if (!open) return;
    const canvas = ref.current!;
    function render() {
      frame.current = 0;
      const k = Math.min(2, window.devicePixelRatio || 1),
        w = Math.round(canvas.clientWidth * k),
        h = Math.round(canvas.clientHeight * k);
      if (!w || !h) return;
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      last.current = draw(
        canvas,
        angle.current,
        zoom,
        mixed,
        layer,
        selection.current,
      );
    }
    paint.current = () => {
      if (!frame.current) frame.current = requestAnimationFrame(render);
    };
    const observer = new ResizeObserver(paint.current);
    observer.observe(canvas);
    render();
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame.current);
      frame.current = 0;
    };
  }, [open, zoom, mixed, layer]);
  return (
    <details
      className="ft-assembly"
      onToggle={(e) => expand(e.currentTarget.open)}
    >
      <summary>装配交互试件 · 4,032 件 / 48,384 三角面</summary>
      {open && (
        <>
          <div className="ft-lab-row">
            <select
              aria-label="装配类型"
              value={Number(mixed)}
              onChange={(e) => {
                mix(!!+e.target.value);
                select(0);
              }}
            >
              <option value={0}>重复件</option>
              <option value={1}>异构试件 · 8 种等面数</option>
            </select>
            <select
              aria-label="装配层"
              value={layer}
              onChange={(e) => {
                setLayer(+e.target.value);
                select(0);
              }}
            >
              {["全部层", "上层", "中层", "下层"].map((s, i) => (
                <option key={s} value={i - 1}>
                  {s}
                </option>
              ))}
            </select>
            <button
              aria-label="缩小"
              disabled={zoom <= 1}
              onClick={() => magnify(zoom - 1)}
            >
              <Minus />
            </button>
            <button
              aria-label="放大"
              disabled={zoom >= 5}
              onClick={() => magnify(zoom + 1)}
            >
              <Plus />
            </button>
            <button
              aria-label="重置视角"
              onClick={() => {
                angle.current = 0.38;
                magnify(1);
                select(0);
                setLayer(-1);
                paint.current();
              }}
            >
              <RotateCcw />
            </button>
          </div>
          <canvas
            ref={ref}
            tabIndex={0}
            aria-label="装配试件，用左右键旋转，上下键选择零件"
            onKeyDown={(e) => {
              if (
                !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(
                  e.key,
                )
              )
                return;
              e.preventDefault();
              e.stopPropagation();
              if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
                angle.current += e.key === "ArrowRight" ? 0.06 : -0.06;
                paint.current();
              } else {
                const ids = last.current.map((r) => r.id).sort((a, b) => a - b);
                if (ids.length)
                  select(
                    ids[
                      Math.max(
                        0,
                        ids.indexOf(active) + (e.key === "ArrowDown" ? 1 : -1),
                      ) % ids.length
                    ],
                  );
              }
            }}
            onPointerDown={(e) => {
              if (!e.isPrimary) return;
              if (e.isTrusted) e.currentTarget.setPointerCapture(e.pointerId);
              drag.current = {
                id: e.pointerId,
                x: e.clientX,
                y: e.clientY,
                angle: angle.current,
              };
            }}
            onPointerCancel={() => {
              drag.current = null;
            }}
            onPointerMove={(e) => {
              const d = drag.current;
              if (d && d.id === e.pointerId && Math.abs(e.clientX - d.x) > 3) {
                angle.current = d.angle + 0.008 * (e.clientX - d.x);
                paint.current();
              }
            }}
            onPointerUp={(e) => {
              const d = drag.current;
              if (!d || d.id !== e.pointerId) return;
              drag.current = null;
              if (Math.hypot(e.clientX - d.x, e.clientY - d.y) <= 3) {
                const c = e.currentTarget,
                  box = c.getBoundingClientRect();
                select(
                  pick(
                    last.current,
                    ((e.clientX - box.left) * c.width) / box.width,
                    ((e.clientY - box.top) * c.height) / box.height,
                  ),
                );
              }
            }}
          />
          <p role="status">
            {active
              ? "选中 P" + String(active).padStart(4, "0")
              : "拖动旋转，单击拾取"}{" "}
            · 正交试件，仅测交互，未加载送审件。
          </p>
        </>
      )}
    </details>
  );
}
