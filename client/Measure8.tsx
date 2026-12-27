import { useState, useEffect, useId } from "react";
import { api, type Project } from "./model";
import {
  ChevronLeft,
  ChevronRight,
  Scan,
  Focus,
  TriangleAlert,
} from "lucide-react";
import "./measure8.css";

type Props = { p: Project; run: any };
const dimensions = [
  ["x", "中心 X"],
  ["y", "中心 Y"],
  ["d", "直径 Ø"],
  ["z", "底面 Z"],
  ["depth", "轴向深度"],
] as const;
type Axis = (typeof dimensions)[number][0];
type Shape = Record<Axis, number> & { id: string; internal: boolean };
type Read = Shape & {
  passed?: boolean;
  delta?: Record<string, number>;
  tilt?: number;
};
type Tree = { features: Shape[]; bounds: number[]; id: string };
type Part = {
  id: string;
  shape: Shape;
  nom?: Shape;
  step?: Read;
  gauge?: Partial<Record<Axis, number>>;
  bad: boolean;
};
const mm = (v?: number) => {
  if (v == null || !Number.isFinite(v)) return "—";
  if (Math.abs(v) < 1e-10) return "0";
  return Math.abs(v) < 0.0001
    ? v.toExponential(2)
    : String(Number(v.toFixed(6)));
};
const valid = (a?: Shape): a is Shape =>
  !!a &&
  a.d > 0 &&
  a.depth > 0 &&
  dimensions.every(([k]) => Number.isFinite(a[k]));
// n034 and n035 store only the immutable recipe fingerprint, not its numeric fields.
// Never substitute the project's current parameters or a newer, unmatched run.
function useTree(p: Project, run: any) {
  const data = run.result.data;
  const [source, setSource] = useState<Tree>();
  const [pending, setPending] = useState(false);
  const lookup = run.op === "n034" || run.op === "n035";
  useEffect(() => {
    if (!lookup) return;
    let cancelled = false;
    const url = "studio/" + p.pid + "/" + run.v;
    async function load() {
      setPending(true);
      try {
        const history = await api(url + "/history?op=n033");
        for (const prior of history
          .filter((v: any) => v.seq < run.seq)
          .slice(0, 8)) {
          if (cancelled) return;
          const item = await api(url + "/runs/" + prior.rid);
          if (
            item.result?.data?.id === data.recipe &&
            item.op === "n033" &&
            item.pid === p.pid &&
            item.v === run.v
          ) {
            if (!cancelled) setSource(item.result.data);
            return;
          }
        }
      } catch {
        /* A missing historical source must not replace a readback. */
      } finally {
        if (!cancelled) setPending(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [lookup, p.pid, run.v, run.seq, data.recipe]);
  return {
    tree: (run.op === "n033"
      ? data
      : source?.id === data.recipe
        ? source
        : undefined) as Tree | undefined,
    pending,
  };
}
function extract(run: any, tree?: Tree): Part[] {
  const data = run.result.data;
  if (run.op === "n036") {
    const byId = new Map<string, Part>();
    for (const row of run.result.rows || []) {
      const id = row.编号,
        key: Axis = row.字段;
      if (!dimensions.some(([k]) => k === key)) continue;
      if (!byId.has(id)) {
        const shape = { id, internal: /^[CH]/.test(id) } as Shape;
        byId.set(id, {
          id,
          shape,
          nom: { ...shape },
          step: shape,
          gauge: {},
          bad: false,
        });
      }
      const f = byId.get(id)!;
      f.nom![key] = row.标称;
      f.step![key] = row.回读;
      if (row.实测 != null) f.gauge![key] = row.实测;
      if (row.判定 === "超差") f.bad = true;
    }
    return [...byId.values()].filter((f) => valid(f.shape));
  }
  if (run.op === "n035")
    return (data.measurements || []).filter(valid).map((step: Read) => ({
      id: step.id,
      shape: step,
      step,
      nom: tree?.features.find((f) => f.id === step.id),
      bad: step.passed === false,
    }));
  return (tree?.features || [])
    .filter(valid)
    .map((nom) => ({ id: nom.id, nom, shape: nom, bad: false }));
}
function Diagram({
  parts,
  selected,
  box,
  side,
  zoom,
  pick,
}: {
  parts: Part[];
  selected: Part;
  box?: number[];
  side: boolean;
  zoom: boolean;
  pick: (id: string) => void;
}) {
  const uid = useId().replace(/:/g, "");
  const shape = selected.shape;
  const u = parts.map((x) => x.shape);
  const minX = box?.[0] ?? Math.min(...u.map((f) => f.x - f.d / 2));
  const maxX = box?.[3] ?? Math.max(...u.map((f) => f.x + f.d / 2));
  const minY =
    box?.[side ? 2 : 1] ??
    Math.min(...u.map((f) => (side ? f.z : f.y - f.d / 2)));
  const maxY =
    box?.[side ? 5 : 4] ??
    Math.max(...u.map((f) => (side ? f.z + f.depth : f.y + f.d / 2)));
  const scale = zoom
    ? Math.min(202 / shape.d, 157 / (side ? shape.depth : shape.d))
    : Math.min(214 / (maxX - minX), 154 / (maxY - minY));
  const centerX = zoom ? shape.x : (minX + maxX) / 2;
  const centerY = zoom
    ? side
      ? shape.z + shape.depth / 2
      : shape.y
    : (minY + maxY) / 2;
  const x = (a: number) => 154 + (a - centerX) * scale;
  const y = (a: number) => 104 - (a - centerY) * scale;
  const solid = u.some((a) => !a.internal);
  const targetX = x(shape.x);
  const targetY = y(side ? shape.z + shape.depth / 2 : shape.y);
  const order = [...parts].sort(
    (a, b) =>
      Number(a.shape.internal) - Number(b.shape.internal) ||
      b.shape.d - a.shape.d,
  );
  function outline(f: Shape) {
    return side ? (
      <rect
        x={x(f.x - f.d / 2)}
        y={y(f.z + f.depth)}
        width={f.d * scale}
        height={f.depth * scale}
      />
    ) : (
      <circle cx={x(f.x)} cy={y(f.y)} r={(f.d * scale) / 2} />
    );
  }
  const width = zoom ? shape.d : maxX - minX,
    height = zoom ? (side ? shape.depth : shape.d) : maxY - minY;
  const left = 154 - (width * scale) / 2,
    right = 154 + (width * scale) / 2,
    top = 104 - (height * scale) / 2,
    bottom = 104 + (height * scale) / 2;
  return (
    <svg
      className="m8plot"
      viewBox="0 0 320 223"
      role="img"
      aria-label={`${side ? "XZ 投影" : "XY 俯视"}，选中 ${selected.id}，直径 ${mm(shape.d)} 毫米`}
    >
      <defs>
        <pattern
          id={uid + "grid"}
          width="14"
          height="14"
          patternUnits="userSpaceOnUse"
        >
          <path d="M14 0H0V14" fill="none" stroke="#25323b" strokeWidth=".7" />
        </pattern>
        <clipPath id={uid + "clip"}>
          <rect x="5" y="6" width="269" height="184" />
        </clipPath>
      </defs>
      <rect width="320" height="223" fill={`url(#${uid}grid)`} />
      <g clipPath={`url(#${uid}clip)`}>
        {!solid && box && (
          <rect
            x={x(minX)}
            y={y(maxY)}
            width={(maxX - minX) * scale}
            height={(maxY - minY) * scale}
            fill="#2c414e"
            stroke="#90acbf"
            strokeWidth="1"
          />
        )}
        {order.map((f) => (
          <g
            key={f.id}
            className={
              "m8geom " +
              (f.bad ? "err" : "") +
              (f.shape.internal ? " void" : "")
            }
            onClick={() => pick(f.id)}
          >
            <title>
              {f.id} · Ø {mm(f.shape.d)} mm
            </title>
            {outline(f.shape)}
          </g>
        ))}
        <path
          d={`M${x(0)} 0V195 M0 ${y(0)}H277`}
          stroke="#8298a8"
          strokeDasharray="6 3 1 3"
          strokeWidth=".7"
          pointerEvents="none"
        />
        <g
          className={"m8active " + (selected.bad ? "err" : "")}
          pointerEvents="none"
        >
          {selected.nom && selected.step && (
            <g strokeDasharray="3 3" opacity=".7">
              {outline(selected.nom)}
            </g>
          )}
          {outline(shape)}
          <path
            fill="none"
            d={`M${targetX - 4} ${targetY}h8 M${targetX} ${targetY - 4}v8`}
          />
        </g>
      </g>
      <g stroke="#9eb3bf" strokeWidth=".8" fill="none">
        <path
          d={`M${left} 191v9m0 -5H${right}m0 -4v9 M277 ${top}h9m-5 0V${bottom}m-4 0h9`}
        />
      </g>
      <g
        fontSize="11"
        fill="#bdd1dd"
        textAnchor="middle"
        fontFamily="ui-monospace,monospace"
      >
        <text x="154" y="211">
          {mm(width)}
        </text>
        <text transform="translate(298 104) rotate(-90)">{mm(height)}</text>
      </g>
      <g fill="#8fabb9" fontSize="10">
        <text x="9" y="16">
          {side ? "XZ" : "XY"}
        </text>
        <text x="9" y="212">
          mm
        </text>
      </g>
    </svg>
  );
}
function Inspector({ p, run }: Props) {
  const data = run.result.data,
    { tree, pending } = useTree(p, run);
  const parts = extract(run, tree);
  const [focus, setFocus] = useState(""),
    [side, setSide] = useState(false),
    [zoom, setZoom] = useState(false);
  const item =
    parts.find((x) => x.id === focus) ||
    parts.find((x) => x.bad) ||
    parts.find((x) => x.id.startsWith("H")) ||
    parts[0];
  const box = data.box ?? data.report?.bounds_mm ?? tree?.bounds;
  const index = parts.indexOf(item);
  const choose = (i: number) =>
    setFocus(parts[(i + parts.length) % parts.length].id);
  const label = (
    {
      n033: "设计标称",
      n034: "实体构造",
      n035: "STEP 回读",
      n036: "检验单",
    } as Record<string, string>
  )[run.op];
  if (!item)
    return (
      <div className="m8note" role="status">
        {pending
          ? "正在核对历史参数树…"
          : "未匹配原始参数树，仅显示本记录包围盒。"}{" "}
        {box &&
          box
            .slice(3)
            .map((v: number, i: number) => mm(v - box[i]))
            .join(" × ")}{" "}
        {box && "mm"}
      </div>
    );
  const gauge = run.op === "n036" && item.gauge?.d != null;
  const issues = parts.filter((t) => t.bad);
  const failed = data.passed === false || data.quarantined || issues.length > 0;
  return (
    <section
      className="m8"
      aria-label="工程特征检查"
      onKeyDown={(e) => {
        if (e.altKey || e.metaKey || e.ctrlKey || e.shiftKey) return;
        if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
          e.preventDefault();
          e.stopPropagation();
          choose(index + (e.key === "ArrowRight" ? 1 : -1));
        }
      }}
    >
      <div className="m8head">
        <b>
          <Scan />
          {label}
        </b>
        <span className={failed ? "m8red" : ""}>
          {failed ? (
            <>
              <TriangleAlert />
              请复核
            </>
          ) : run.op === "n035" ? (
            "回读一致"
          ) : run.op === "n036" ? (
            gauge ? (
              "实测限内"
            ) : (
              "无量具数据"
            )
          ) : run.op === "n034" ? (
            "投影取自标称值"
          ) : (
            "单位 mm"
          )}
        </span>
      </div>
      <div className="m8tools">
        <div>
          <button
            type="button"
            aria-pressed={!side}
            onClick={() => setSide(false)}
          >
            俯视 XY
          </button>
          <button
            type="button"
            aria-pressed={side}
            onClick={() => setSide(true)}
          >
            正视 XZ
          </button>
        </div>
        <button
          type="button"
          aria-pressed={zoom}
          onClick={() => setZoom(!zoom)}
        >
          <Focus />
          {zoom ? "显示全图" : "聚焦特征"}
        </button>
      </div>
      <div className="m8body">
        <div className="m8figure">
          <Diagram
            parts={parts}
            selected={item}
            box={box}
            side={side}
            zoom={zoom}
            pick={setFocus}
          />
          <div className="m8nav" role="group" aria-label="特征定位">
            <button
              type="button"
              aria-label="上一特征"
              title="上一特征（←）"
              onClick={() => choose(index - 1)}
            >
              <ChevronLeft />
            </button>
            <select
              aria-label="选中特征"
              value={item.id}
              onChange={(e) => setFocus(e.target.value)}
            >
              {parts.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.id} · {f.shape.internal ? "孔" : "外圆"} · Ø{mm(f.shape.d)}
                  {f.bad ? " · 超差" : ""}
                </option>
              ))}
            </select>
            <button
              type="button"
              aria-label="下一特征"
              title="下一特征（→）"
              onClick={() => choose(index + 1)}
            >
              <ChevronRight />
            </button>
          </div>
        </div>
        <div className="m8detail" aria-live="polite">
          <div className="m8head">
            <b>
              {item.id} · {index + 1} / {parts.length}
            </b>
            <span>
              {item.bad ? <strong className="m8red">超差</strong> : "mm"}
            </span>
          </div>
          <table aria-label={item.id + " 特征尺寸对照，单位毫米"}>
            <thead>
              <tr>
                <th>特征</th>
                <th>标称</th>
                {item.step && (
                  <>
                    <th>回读</th>
                    <th>{gauge ? "实测" : "|Δ|"}</th>
                  </>
                )}
              </tr>
            </thead>
            <tbody>
              {dimensions.map(([k, name]) => {
                const diff =
                  item.step?.delta?.[k] ??
                  (item.nom && item.step
                    ? Math.abs(item.step[k] - item.nom[k])
                    : undefined);
                const fail =
                  data.fail?.includes(item.id + "." + k) ||
                  (data.epsilon != null && diff != null && diff > data.epsilon);
                return (
                  <tr key={k} className={fail ? "m8red" : ""}>
                    <th>{name}</th>
                    <td>{mm(item.nom?.[k])}</td>
                    {item.step && (
                      <>
                        <td>{mm(item.step[k])}</td>
                        <td>{mm(gauge ? item.gauge?.[k] : diff)}</td>
                      </>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
          {gauge && (
            <div className="m8note">
              实测偏差 / 允许值
              {dimensions.map(([k, n]) => (
                <div
                  key={k}
                  className={
                    data.fail.includes(item.id + "." + k) ? "m8red" : ""
                  }
                >
                  {n}　{mm(Math.abs(item.gauge![k]! - item.nom![k]))} /{" "}
                  {mm(data.limits[item.id][k])}
                </div>
              ))}
            </div>
          )}
          {data.epsilon != null && (
            <div className="m8note">
              回读限 {mm(data.epsilon)} · 包围盒差 {mm(data.bounds_error_mm)}
              <br />
              孔心偏差 {mm(item.step?.delta?.center)} · 轴倾斜量{" "}
              {mm(item.step?.tilt)}
            </div>
          )}
          {issues.length > 0 && (
            <button
              type="button"
              className="m8red"
              onClick={() =>
                setFocus(
                  (issues.find((t) => parts.indexOf(t) > index) || issues[0])
                    .id,
                )
              }
            >
              定位异常 · {issues.length} 项
            </button>
          )}
          {!item.nom && (
            <div className="m8note">
              {pending
                ? "匹配原始参数树…"
                : "未匹配原始参数树，仅列本次回读值。"}
            </div>
          )}
        </div>
      </div>
      <div className="m8foot">
        选中特征后用 ← → 切换。{!box ? "尺寸标注仅含特征范围。" : ""}
        投影可能重叠，模型复核不代表制造验收。
      </div>
    </section>
  );
}
export default function Measure8({ p, run }: Props) {
  if (
    !run?.result?.data ||
    !["n033", "n034", "n035", "n036"].includes(run.op) ||
    run.pid !== p.pid ||
    run.v !== p.v
  )
    return null;
  return <Inspector key={run.rid} p={p} run={run} />;
}
