import { DockSurface } from "./Dock";
import { DockPanel } from "./PanelGroups";
import { useEffect, useLayoutEffect, useState, useRef } from "react";
import {
  ArrowRight,
  ArrowRightLeft,
  Hash,
  Crosshair,
  X,
  ArrowDownToLine,
  ScanLine,
  Boxes,
  Layers3,
  FileSpreadsheet,
  Ruler,
  CircleDotDashed,
  RefreshCcw,
  CircleAlert,
  CircleCheck,
} from "lucide-react";
import { Data, Project, api, labels } from "./model";
import { navigateSections } from "./Revision";
import {
  nominal,
  offset,
  nominalOffsetsCsv,
  type CylinderReading,
} from "./IndustrialReadback";
import "./industrial.css";

type Props = {
  p: Project;
  d: Data;
  locked: boolean;
  apply: (next: Data) => void;
};
type Ref = { pid: string; v: number; title: string };
type Point = [number, number, number];
type FitResult = {
  bore: number[];
  shaft: number[];
  minimum: number;
  maximum: number;
  label: string;
};
type MateResult = {
  first: Point[];
  rotated: Point[];
  maximum: number;
  aligned: boolean;
  pairs: { a: number; b: number; delta: number; diameter_delta: number }[];
};
type Gap = [number, string, string];
type Report = {
  minimum: number;
  closest: Gap[];
  checks: number;
  violations: Gap[];
  net_kg: number;
  stock_kg: number;
  scrap_kg: number;
  cost: number;
  utilization: number;
};
type Measurement = {
  missing: string[];
  within: boolean;
  rows: {
    feature: string;
    nominal: Point;
    position: number;
    diameter: number;
    within: boolean;
  }[];
};
const controls = [
  { name: "分析", icon: Ruler },
  { name: "录入", icon: FileSpreadsheet },
  { name: "配合", icon: CircleDotDashed },
  { name: "孔位", icon: ScanLine },
  { name: "转位", icon: Layers3 },
  { name: "交付", icon: Boxes },
];
const names: Record<string, string> = {
  centre: "中心孔",
  edge: "外边",
  shell: "外圆",
};
function feature(name: string) {
  return names[name] || name.replace("mount-", "孔 ");
}
function decimal(n: number, places = 3) {
  return Number(n.toFixed(places)).toString();
}
function unit(key: string) {
  return key === "hole_count" || key === "rows" ? "个" : "mm";
}
function csv(params: Data["params"]) {
  return [
    "field,value,unit",
    ...Object.keys(params)
      .filter((k) => labels[k])
      .map((k) => [k, params[k], unit(k)].join(",")),
  ].join("\n");
}
function download(b: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(b);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}
function reading(t: string) {
  if (t.trim() === "" || !Number.isFinite(Number(t)))
    throw Error("请完整输入数值。");
  return Number(t);
}
async function asset(path: string, body?: unknown) {
  const r = await fetch("/api/industrial/" + path, {
    method: body ? "POST" : "GET",
    headers: { "x-frametrace": "local", "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) throw Error((await r.json()).detail || "无法下载该版本");
  return r.blob();
}
function Diagram({ base, overlay }: { base: Point[]; overlay: Point[] }) {
  const extent =
    Math.max(
      ...[...base, ...overlay].map(([x, y, d]) => Math.hypot(x, y) + d / 2),
      1,
    ) * 1.1;
  const scale = 100 / extent;
  return (
    <svg
      className="iePlot"
      aria-label="两组法兰孔心转位叠图"
      role="img"
      viewBox="-110 -110 220 220"
    >
      <path d="M-100 0H100 M0-100V100" stroke="#42525b" strokeDasharray="4 4" />
      {[base, overlay].map((points, i) => (
        <g
          key={i}
          stroke={i ? "#ffb272" : "#81dbce"}
          strokeWidth="1.3"
          fill={i ? "#ffb27235" : "#81dbce1a"}
        >
          {points.map(([x, y, d], n) => (
            <circle
              key={n}
              cx={x * scale}
              cy={-y * scale}
              r={Math.max(0.2, (d * scale) / 2)}
            >
              <title>
                {i ? "B" : "A"} · {n + 1} / {decimal(x)}, {decimal(y)}
              </title>
            </circle>
          ))}
        </g>
      ))}
    </svg>
  );
}

function HoleReadback({
  report,
  project,
  revision,
}: {
  project: string;
  revision: number;
  report: { cylinders: CylinderReading[]; bbox_mm?: number[] };
}) {
  const table = useRef<HTMLDivElement>(null);
  const holes = report.cylinders.filter((h) => h.feature !== "shell");
  const shell = report.cylinders.find((h) => h.feature === "shell");
  const [selected, select] = useState(0);
  const [origin, pin] = useState<number | null>(null);
  const base = origin === null ? null : holes[origin];
  const current = holes[selected] ?? holes[0];
  const [focusHole, setFocusHole] = useState(false);
  const [numbers, toggleNumbers] = useState(false);
  const [relative, setRelative] = useState(false);
  // Signed offsets can wrap to another line on small screens. Position the
  // focused row only after the updated readout and its sticky header have laid out.
  const followFocus = useRef(false);
  useLayoutEffect(() => {
    if (!followFocus.current) return;
    followFocus.current = false;
    const button = table.current?.querySelector<HTMLButtonElement>(
      'tr[data-chosen="true"] button',
    );
    button?.focus({ preventScroll: true });
    button?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [selected, origin]);
  if (!current) return <p role="status">回读结果不含可显示的孔位。</p>;
  const delta = base && base !== current ? offset(base, current) : null;
  function changeDatum(index: number | null) {
    pin(index);
    if (index === null) setRelative(false);
  }
  const extent = Math.max(
    1,
    ...holes.map(
      (h) =>
        Math.max(Math.abs(h.centre_mm[0]), Math.abs(h.centre_mm[1])) +
        h.diameter_mm / 2,
    ),
  );
  const [x0, y0, , x1, y1] = report.bbox_mm ?? [
    -extent,
    -extent,
    0,
    extent,
    extent,
  ];
  const fullScale = Math.min(286 / (x1 - x0), 220 / (y1 - y0));
  const scale = focusHole
    ? Math.max(fullScale, 114 / current.diameter_mm)
    : fullScale;
  const dx = focusHole ? -current.centre_mm[0] * scale : 0,
    dy = focusHole ? current.centre_mm[1] * scale : 0;
  const tx = dx + current.centre_mm[0] * scale,
    ty = dy - current.centre_mm[1] * scale;
  function choose(i: number, focus = false) {
    select(i);
    const list = table.current;
    const button = list?.querySelectorAll("button")[i];
    if (!list || !button) return;
    followFocus.current = focus && i !== selected;
    const y =
      button.getBoundingClientRect().top - list.getBoundingClientRect().top;
    if (y < 38 || y + button.offsetHeight > list.clientHeight)
      list.scrollTop += y - list.clientHeight / 2;
  }
  return (
    <div className="ieReadback">
      <figure>
        <svg
          role="img"
          aria-label={
            "STEP 孔位投影，已选" +
            feature(current.feature) +
            (base ? "，基准为" + feature(base.feature) : "")
          }
          viewBox="-166 -129 332 258"
        >
          <g transform={`translate(${dx} ${dy}) scale(${scale} ${-scale})`}>
            {shell ? (
              <circle
                className="ieOutline"
                cx={shell.centre_mm[0]}
                cy={shell.centre_mm[1]}
                r={shell.diameter_mm / 2}
              />
            ) : (
              report.bbox_mm && (
                <rect
                  className="ieOutline"
                  x={x0}
                  y={y0}
                  width={x1 - x0}
                  height={y1 - y0}
                />
              )
            )}
            <path
              d={`M${x0} 0 H${x1} M0 ${y0} V${y1}`}
              stroke="#657a8e"
              strokeDasharray="6 3 1 3"
              vectorEffect="non-scaling-stroke"
            />
            {holes.map((h, i) => (
              <circle
                key={h.feature}
                className={
                  "ieHole" +
                  (h === current ? " chosen" : "") +
                  (h === base ? " iePinned" : "")
                }
                onClick={() => choose(i)}
                cx={h.centre_mm[0]}
                cy={h.centre_mm[1]}
                r={h.diameter_mm / 2}
              >
                <title>
                  {feature(h.feature) +
                    " · Ø " +
                    decimal(h.diameter_mm, 6) +
                    " mm"}
                </title>
              </circle>
            ))}
            {base && base !== current && (
              <line
                className="ieSpanLine"
                x1={base.centre_mm[0]}
                y1={base.centre_mm[1]}
                x2={current.centre_mm[0]}
                y2={current.centre_mm[1]}
                vectorEffect="non-scaling-stroke"
                pointerEvents="none"
              />
            )}
          </g>
          {delta && !focusHole && delta.distance * scale > 32 && (
            <path
              d="M-4 -3 L3 0 L-4 3"
              className="ieSpanDirection"
              transform={`translate(${tx - (delta.dx * scale) / 2} ${ty + (delta.dy * scale) / 2}) rotate(${(Math.atan2(-delta.dy, delta.dx) * 180) / Math.PI})`}
              pointerEvents="none"
            />
          )}
          {numbers &&
            holes.map(
              (h) =>
                h.feature !== "centre" && (
                  <text
                    className="ieHoleId"
                    key={h.feature}
                    pointerEvents="none"
                    x={dx + h.centre_mm[0] * scale}
                    y={
                      dy -
                      h.centre_mm[1] * scale -
                      (h.diameter_mm * scale) / 2 -
                      4
                    }
                    textAnchor="middle"
                  >
                    {h.feature.replace("mount-", "")}
                  </text>
                ),
            )}
          <path
            transform={`translate(${tx},${ty})`}
            d="M-5 0H5 M0-5V5"
            stroke="var(--ft-accent)"
            pointerEvents="none"
          />
          {!focusHole && (
            <>
              <text x="151" y="4">
                X
              </text>
              <text x="-3" y="-115">
                Y
              </text>
            </>
          )}
        </svg>
        <figcaption aria-live="polite">
          {feature(current.feature)} · Ø {decimal(current.diameter_mm, 6)} mm
        </figcaption>
        <div className="ieFigureTools">
          <button
            aria-pressed={numbers}
            onClick={() => toggleNumbers((v) => !v)}
          >
            <Hash aria-hidden="true" />
            显示孔号
          </button>
          <button
            aria-pressed={focusHole}
            onClick={() => setFocusHole((v) => !v)}
          >
            <ScanLine />
            {focusHole ? "还原全图" : "聚焦选孔"}
          </button>
        </div>
      </figure>
      <div className="iePair">
        <label>
          <span>定位</span>
          <select
            aria-label="定位孔位"
            value={holes.indexOf(current)}
            onChange={(e) => choose(Number(e.target.value))}
          >
            {holes.map((h, i) => (
              <option key={h.feature} value={i}>
                {feature(h.feature)} · Ø {decimal(h.diameter_mm, 6)}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          disabled={holes.length < 2}
          aria-pressed={!!base}
          title="在下表中按 Shift + Enter 设置或清除基准"
          onClick={() => changeDatum(base ? null : holes.indexOf(current))}
        >
          {base ? <X /> : <Crosshair />}
          {base ? "清除基准" : "设为基准"}
        </button>
        {base && (
          <button
            type="button"
            className="ieSwapDatum"
            aria-label="互换基准孔与选孔"
            title="互换基准孔与选孔"
            disabled={!delta}
            onClick={() => {
              changeDatum(selected);
              choose(holes.indexOf(base));
            }}
          >
            <ArrowRightLeft aria-hidden="true" />
          </button>
        )}
        <div role="status">
          {!base ? (
            <span>
              {holes.length < 2
                ? "至少需要两个孔才能比较孔心距"
                : "选一个孔设为基准，可比较全部孔心距"}
            </span>
          ) : !delta ? (
            <span>基准为{feature(base.feature)}，请选择另一个孔</span>
          ) : (
            <>
              <span className="iePairNames">
                <span>{feature(base.feature)}</span> →{" "}
                {feature(current.feature)}
              </span>
              <b>孔心距 {nominal(delta.distance)} mm</b>
              <span>
                ΔX {nominal(delta.dx)} · ΔY {nominal(delta.dy)} mm
              </span>
            </>
          )}
        </div>
      </div>
      <div className="ieMatrix">
        <div className="ieMatrixHeader">
          <div role="group" aria-label="孔位表读数">
            <button
              type="button"
              aria-pressed={!relative}
              onClick={() => setRelative(false)}
            >
              坐标
            </button>
            <button
              type="button"
              aria-pressed={relative}
              disabled={!base}
              onClick={() => setRelative(true)}
              title={
                base
                  ? "从" + feature(base.feature) + "到其他各孔的标称距离"
                  : "请先设置基准孔"
              }
            >
              相对基准
            </button>
          </div>
          <span>mm</span>
          <button
            type="button"
            title={
              base
                ? "导出以" + feature(base.feature) + "为基准的全部标称孔距 CSV"
                : "请先设置基准孔"
            }
            disabled={!base}
            onClick={() =>
              base &&
              download(
                new Blob([nominalOffsetsCsv(project, revision, base, holes)], {
                  type: "text/csv;charset=utf-8",
                }),
                `nominal-distances-${project}-r${revision}-${base.feature}.csv`,
              )
            }
          >
            <ArrowDownToLine aria-hidden="true" />
            导出孔距
          </button>
        </div>
        <div
          className="ieTable"
          ref={table}
          tabIndex={-1}
          role="region"
          aria-label={
            relative && base
              ? "相对" + feature(base.feature) + "的标称偏移与孔心距，单位毫米"
              : "理论孔心坐标与孔径"
          }
          onKeyDown={(e) => {
            if (e.altKey || e.ctrlKey || e.metaKey || e.nativeEvent.isComposing)
              return;
            if (e.shiftKey && e.key === "Enter" && holes.length > 1) {
              e.preventDefault();
              e.stopPropagation();
              if (!e.repeat) {
                followFocus.current = true;
                changeDatum(base === current ? null : selected);
              }
              return;
            }
            if (e.shiftKey) return;
            const i =
              e.key === "ArrowDown"
                ? (selected + 1) % holes.length
                : e.key === "ArrowUp"
                  ? (selected + holes.length - 1) % holes.length
                  : e.key === "Home"
                    ? 0
                    : e.key === "End"
                      ? holes.length - 1
                      : -1;
            if (i < 0) return;
            e.preventDefault();
            e.stopPropagation();
            choose(i, true);
          }}
        >
          <table>
            <thead>
              <tr>
                <th scope="col">特征</th>
                <th scope="col">{relative ? "ΔX" : "X"}</th>
                <th scope="col">{relative ? "ΔY" : "Y"}</th>
                <th scope="col">{relative ? "孔心距" : "直径"}</th>
              </tr>
            </thead>
            <tbody>
              {holes.map((h, i) => {
                const row = base && relative ? offset(base, h) : null;
                return (
                  <tr
                    key={h.feature}
                    onClick={() => choose(i)}
                    data-chosen={h === current}
                    data-pinned={h === base}
                  >
                    <td>
                      <button
                        type="button"
                        tabIndex={h === current ? 0 : -1}
                        aria-pressed={h === current}
                        aria-label={
                          "在投影上定位" +
                          feature(h.feature) +
                          (h === base ? "，基准孔" : "")
                        }
                        aria-keyshortcuts="ArrowUp ArrowDown Home End Shift+Enter"
                        title="↑ ↓ 切换孔位，Shift + Enter 设为基准或取消"
                      >
                        {h === base && <Crosshair aria-hidden="true" />}
                        {feature(h.feature)}
                      </button>
                    </td>
                    <td>{nominal(row?.dx ?? h.centre_mm[0])}</td>
                    <td>{nominal(row?.dy ?? h.centre_mm[1])}</td>
                    <td>{nominal(row?.distance ?? h.diameter_mm)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function Stats({ items }: { items: [string, string | number][] }) {
  return (
    <div className="ieStats" aria-live="polite" aria-atomic="true">
      {items.map(([label, v]) => (
        <div key={label}>
          <p>{label}</p>
          <b>{v}</b>
        </div>
      ))}
    </div>
  );
}
export default function Industrial(props: Props) {
  return <Workbench key={props.p.pid + "-" + props.p.v} {...props} />;
}
function Workbench({ p, d, locked, apply }: Props) {
  const params = d.params;
  const ref = { pid: p.pid, v: p.v };
  const changed = JSON.stringify(d) !== JSON.stringify(p.data);
  const ready = p.status === "ready" && !changed;
  const [page, move] = useState(0),
    [busy, wait] = useState(false),
    [error, warn] = useState("");
  const [source, fill] = useState(csv(params)),
    [preview, stage] = useState<Data["params"]>(null);
  const [quantities, update] = useState<Record<string, string>>({
    margin: "2",
    density: "7.85",
    price: "0",
    quantity: "1",
    bore_lo: "0",
    bore_hi: "0.02",
    shaft_lo: "-0.01",
    shaft_hi: "0.01",
    shaft: decimal((params.bore_diameter ?? params.opening_diameter) - 0.02, 3),
    centre: ".05",
    diameter: ".02",
    angle: "45",
    threshold: ".05",
  });
  const [report, inspect] = useState<Report>(),
    [fit, match] = useState<FitResult>(),
    [mate, compare] = useState<MateResult>();
  const [list, options] = useState<Ref[]>([]),
    [other, paired] = useState("");
  const [readings, loadReadings] = useState(""),
    [result, measure] = useState<Measurement>();
  const [pack, configure] = useState("12, 18");
  const folder = p.pid + "/" + p.v + "/";
  const needs = page >= 3 && !ready;
  const [msg, hint] = useState("");
  const specKeys = ["margin", "density", "quantity", "price"];
  const values = (fields: string[]) =>
    Object.fromEntries(fields.map((k) => [k, reading(quantities[k])]));
  const bars = (fields: [string, string][]) => (
    <div className="ieFields">
      {fields.map(([k, n]) => (
        <label key={k}>
          {n}
          <input
            type="number"
            disabled={busy}
            step={k === "quantity" ? "1" : "any"}
            value={quantities[k]}
            onChange={(e) => {
              update({ ...quantities, [k]: e.target.value });
              clear();
            }}
          />
        </label>
      ))}
    </div>
  );
  function clear() {
    inspect(undefined);
    match(undefined);
    compare(undefined);
    measure(undefined);
    warn("");
    hint("");
  }
  useEffect(() => {
    clear();
    stage(null);
  }, [d]);
  useEffect(() => {
    if (page !== 4 || !ready || params.kind !== "flange") return;
    let cancelled = false;
    api("industrial/flanges")
      .then((data: Ref[]) => {
        if (!cancelled) {
          options(data);
          paired(data.find((x) => x.pid !== p.pid)?.pid || p.pid);
          compare(undefined);
        }
      })
      .catch((e) => {
        if (!cancelled) warn(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [page, ready, p.pid, params.kind]);
  async function task(callback: () => Promise<void>) {
    wait(true);
    warn("");
    hint("");
    try {
      await callback();
    } catch (e) {
      warn(e instanceof Error ? e.message : "未完成，请重试。");
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    if (page !== 0) return;
    let active = true;
    const timer = setTimeout(async () => {
      try {
        const data = await api("industrial/analyze", "POST", {
          params,
          ...values(specKeys),
        });
        if (active) {
          inspect(data);
          warn("");
        }
      } catch (e) {
        if (active) warn(e instanceof Error ? e.message : "请输入有效参数");
      }
    }, 160);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [params, page, quantities]);
  const applyPreview = () => {
    if (locked || !preview) return;
    const pins = Object.fromEntries(
      Object.entries(d.pins).filter(([k, v]) => preview[k] === v.value),
    );
    apply({ ...d, params: preview, pins });
    stage(null);
    move(0);
  };
  const pull = (name: string) =>
    task(async () => {
      const fileName = "R" + p.v + "-" + name;
      download(await asset(folder + name), fileName);
      hint("已发起下载 · " + fileName);
    });
  const differences = preview
    ? Object.keys(preview).filter((k) => preview[k] !== params[k])
    : [];
  return (
    <DockSurface name="workspace" title="工业工程面板" scope={"engineering." + p.data.kind} groupClass="ie ieBody">
    <div className="ie" aria-label="工业工程工具" role="region">
      <nav aria-label="工程任务" onKeyDown={navigateSections}>
        {controls.map(({ name, icon: Icon }, n) => (
          <button
            key={name}
            aria-pressed={page === n}
            disabled={busy}
            onClick={() => {
              move(n);
              warn("");
              hint("");
            }}
          >
            <Icon />
            {name}
          </button>
        ))}
      </nav>
      <div
        className="ieBody"
        key={page}
        role="region"
        aria-label={controls[page].name}
      >
        {error && (
          <p role="alert" className="ieWarn">
            <CircleAlert />
            {error}
          </p>
        )}
        {busy && (
          <p role="status">
            <RefreshCcw className="spin" />
            正在本机处理…
          </p>
        )}
        {msg && (
          <p role="status" className="ieOk">
            <CircleCheck />
            {msg}
          </p>
        )}
        {needs ? (
          <div className="ieBlank">
            <Boxes />
            <h3>{changed ? "请先保存草稿并生成模型" : "先生成当前版本"}</h3>
            <p>
              孔位、转位和文件交付需要本版 STEP
              回读结果。生成前可先估算用料与余量。
            </p>
            <button className="ieAction" onClick={() => move(0)}>
              <Ruler />
              查看材料分析
            </button>
          </div>
        ) : page === 0 ? (
          <>
            <DockPanel title="材料余量与备料"><div className="ieTitle">
              <b>材料余量与备料</b>
              <small>{changed ? "草稿估算" : "R" + p.v + " · 标称估算"}</small>
            </div>
            {bars([
              ["margin", "最小余量 mm"],
              ["density", "密度 g/cm³"],
              ["quantity", "件数"],
              ["price", "单价 元/kg"],
            ])}
            {!report && !error && (
              <p className="ieLoading" role="status">
                <RefreshCcw className="spin" />
                正在计算余量与备料…
              </p>
            )}
            {report && (
              <>
                <Stats
                  items={[
                    ["最薄位置 mm", decimal(report.minimum, 6)],
                    ["批次净重 kg", decimal(report.net_kg, 5)],
                    ["毛坯费用 元", report.cost.toFixed(2)],
                  ]}
                />
                <div className="ieSummary">
                  <span>批次毛坯 {decimal(report.stock_kg, 5)} kg</span>
                  <span>余料 {decimal(report.scrap_kg, 5)} kg</span>
                  <span>利用率 {decimal(report.utilization * 100, 2)}%</span>
                </div>
                <p>
                  圆件按实心圆料，板件按矩形料。示例密度可改，未考虑加工余量、锯缝与税费。
                </p>
                <div className="ieTitle">
                  <b>两两间距 · {report.checks} 项</b>
                  <strong
                    className={report.violations.length ? "ieWarn" : "ieOk"}
                  >
                    {report.violations.length} 项低于阈值
                  </strong>
                </div>
                <p>
                  只看直通孔的平面余量，不据此判定强度。
                  {!report.violations.length && "显示最靠近的前 12 对。"}
                </p>
                <div
                  className="ieTable"
                  tabIndex={0}
                  role="region"
                  aria-label="材料余量与特征对"
                >
                  <table>
                    <thead>
                      <tr>
                        <th>特征 A</th>
                        <th>特征 B</th>
                        <th>间距 mm</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(report.violations.length
                        ? report.violations
                        : report.closest
                      ).map(([n, a, b]) => (
                        <tr key={a + b}>
                          <td>{feature(a)}</td>
                          <td>{feature(b)}</td>
                          <td>{decimal(n, 6)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}</DockPanel>
          </>
        ) : page === 1 ? (
          <>
            <DockPanel title="尺寸表录入"><div className="ieTitle">
              <b>尺寸表录入</b>
              <button
                onClick={() =>
                  download(
                    new Blob(["\ufeff" + csv(params)], { type: "text/csv" }),
                    "parameters.csv",
                  )
                }
              >
                <ArrowDownToLine />
                当前 CSV
              </button>
            </div>
            <p>
              使用完整表头和字段，支持中文字段与参数键。单位
              mm、cm、in，孔数填「个」。换算后最多三位小数。
            </p>
            <label>
              导入表格
              <input
                type="file"
                accept=".csv,.txt"
                disabled={busy}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f)
                    task(async () => {
                      if (f.size > 65536) throw Error("文件超过 64 KB");
                      fill((await f.text()).replace(/^\ufeff/, ""));
                      stage(null);
                    });
                  e.target.value = "";
                }}
              />
            </label>
            <textarea
              aria-label="尺寸 CSV"
              spellCheck={false}
              rows={7}
              value={source}
              disabled={busy}
              onChange={(e) => {
                fill(e.target.value);
                stage(null);
              }}
            />
            <button
              className="ieAction"
              disabled={busy || !source.trim()}
              onClick={() =>
                task(async () => {
                  stage(null);
                  stage(
                    await api("industrial/parse", "POST", {
                      kind: params.kind,
                      text: source,
                    }),
                  );
                })
              }
            >
              预览换算 <ArrowRight />
            </button>
            {preview && (
              <>
                <div className="ieTitle">
                  <b role="status">
                    {differences.length
                      ? "变化 " + differences.length + " 项"
                      : "换算结果与当前尺寸一致"}
                  </b>
                  <small>保存前可放弃</small>
                </div>
                <div
                  className="ieTable"
                  tabIndex={0}
                  role="region"
                  aria-label="尺寸表导入前后对照"
                >
                  <table>
                    <thead>
                      <tr>
                        <th>字段</th>
                        <th>当前值</th>
                        <th>换算后</th>
                      </tr>
                    </thead>
                    <tbody>
                      {Object.keys(preview)
                        .filter((k) => labels[k])
                        .map((k) => (
                          <tr
                            className={differences.includes(k) ? "ieOk" : ""}
                            key={k}
                          >
                            <td>{labels[k]}</td>
                            <td>{params[k]}</td>
                            <td>
                              {preview[k]} {unit(k)}
                            </td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
                {!!differences.length && (
                  <p>
                    {locked
                      ? "当前仅供查看，解除只读状态后可填入草稿。"
                      : "改动位置需要重新核对图纸。"}
                  </p>
                )}
                <button
                  className="primary"
                  disabled={locked || !differences.length}
                  onClick={applyPreview}
                >
                  填入草稿
                </button>
                <button onClick={() => stage(null)}>放弃预览</button>
              </>
            )}</DockPanel>
          </>
        ) : page === 2 ? (
          <>
            <DockPanel title="孔轴极限配合"><div className="ieTitle">
              <b>孔轴极限配合</b>
              <small>单位 mm</small>
            </div>
            <p>
              中心孔标称直径 {params.bore_diameter ?? params.opening_diameter}{" "}
              mm。以下试算只考虑直径和上下偏差。
            </p>
            {bars([
              ["bore_lo", "孔下偏差"],
              ["bore_hi", "孔上偏差"],
              ["shaft", "轴径"],
              ["shaft_lo", "轴下偏差"],
              ["shaft_hi", "轴上偏差"],
            ])}
            <button
              className="ieAction"
              disabled={busy}
              onClick={() =>
                task(async () =>
                  match(
                    await api("industrial/fit", "POST", {
                      params,
                      ...values([
                        "bore_lo",
                        "bore_hi",
                        "shaft",
                        "shaft_lo",
                        "shaft_hi",
                      ]),
                    }),
                  ),
                )
              }
            >
              计算极限间隙 <ArrowRight />
            </button>
            {fit && (
              <>
                <Stats
                  items={[
                    ["配合判断", fit.label],
                    ["最小间隙 mm", fit.minimum],
                    ["最大间隙 mm", fit.maximum],
                  ]}
                />
                <p>
                  孔径 {fit.bore.join(" ~ ")} mm　·　轴径{" "}
                  {fit.shaft.join(" ~ ")} mm。负间隙表示过盈。
                </p>
              </>
            )}</DockPanel>
          </>
        ) : page === 3 ? (
          <>
            <DockPanel title="孔位与量测复核"><div className="ieTitle">
              <b>孔位与量测复核</b>
              <button disabled={busy} onClick={() => pull("holes.csv")}>
                <ArrowDownToLine />
                孔位表
              </button>
            </div>
            <p>
              正视中心为原点，X 向右，Y 向上。使用 STEP 回读值，单位
              mm。外圆不参与孔位检查。
            </p>
            <HoleReadback
              key={p.pid + "-" + p.v}
              project={p.pid}
              revision={p.v}
              report={p.report}
            />
            <p className="ieKeyHint">
              点击投影或表格定位孔位。表内按 ↑ ↓ 切换，按 Shift + Enter
              设置或取消基准。孔距表仅含 STEP 标称值，不能用作实测记录。
            </p></DockPanel>
            <DockPanel title="量测 CSV"><div className="ieTitle">
              <b>量测 CSV</b>
              <button
                disabled={busy}
                onClick={() =>
                  task(async () => {
                    loadReadings(
                      await (await asset(folder + "holes.csv")).text(),
                    );
                    measure(undefined);
                  })
                }
              >
                填入理论示例
              </button>
            </div>
            <p>粘贴实测表，保留原表头或前四列。示例值无法证明实际制造合格。</p>
            <textarea
              rows={4}
              aria-label="量测 CSV"
              placeholder="feature,x_mm,y_mm,diameter_mm"
              value={readings}
              disabled={busy}
              onChange={(e) => {
                loadReadings(e.target.value);
                measure(undefined);
              }}
            />
            {bars([
              ["centre", "孔心阈值 mm"],
              ["diameter", "直径阈值 mm"],
            ])}
            <button
              className="ieAction"
              disabled={busy || !readings.trim()}
              onClick={() =>
                task(async () =>
                  measure(
                    await api("industrial/measure", "POST", {
                      ...ref,
                      text: readings,
                      ...values(["centre", "diameter"]),
                    }),
                  ),
                )
              }
            >
              逐孔复核 <ArrowRight />
            </button>
            {result && (
              <>
                <h3 role="status" className={result.within ? "ieOk" : "ieWarn"}>
                  {result.within ? "所填数据均在范围内" : "请复查量测值或缺项"}
                </h3>
                {!!result.missing.length && (
                  <p>缺少 {result.missing.map(feature).join("、")}</p>
                )}
                <div
                  className="ieTable"
                  tabIndex={0}
                  role="region"
                  aria-label="实测偏差与漏测项"
                >
                  <table>
                    <thead>
                      <tr>
                        <th>特征</th>
                        <th>孔心偏移</th>
                        <th>直径差</th>
                        <th>结果</th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.rows.map((row) => (
                        <tr
                          key={row.feature}
                          className={!row.within ? "ieWarn" : ""}
                        >
                          <td>{feature(row.feature)}</td>
                          <td>{row.position}</td>
                          <td>{row.diameter}</td>
                          <td>{row.within ? "范围内" : "超出"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}</DockPanel>
          </>
        ) : page === 4 ? (
          params.kind !== "flange" ? (
            <div className="ieBlank">
              <Layers3 />
              <h3>请在圆形法兰内使用转位检查</h3>
              <p>当前零件无需按法兰孔列对正。</p>
              <button className="ieAction" onClick={() => move(3)}>
                <ScanLine />
                查看孔位
              </button>
            </div>
          ) : (
            <>
              <DockPanel title="法兰转位检查"><div className="ieTitle">
                <b>法兰转位检查</b>
                <small>同轴 · 正视投影</small>
              </div>
              <p>
                对方以逆时针为正。可用本件副本核对角度。仅比较孔数、孔径与中心偏差，不推断装配或载荷能力。
              </p>
              <label>
                对接件
                <select
                  value={other}
                  disabled={busy}
                  onChange={(e) => {
                    paired(e.target.value);
                    compare(undefined);
                  }}
                >
                  {list.map((o) => (
                    <option value={o.pid} key={o.pid}>
                      {o.title} · R{o.v} ·{" "}
                      {o.pid === p.pid ? "本件副本" : o.pid.slice(0, 6)}
                    </option>
                  ))}
                </select>
              </label>
              {bars([
                ["angle", "相对转角 °"],
                ["threshold", "允许错位 mm"],
              ])}
              <button
                className="ieAction"
                disabled={busy || !other}
                onClick={() =>
                  task(async () => {
                    const o = list.find((o) => o.pid === other)!;
                    compare(
                      await api("industrial/mate", "POST", {
                        ...ref,
                        other: { pid: o.pid, v: o.v },
                        ...values(["angle", "threshold"]),
                      }),
                    );
                  })
                }
              >
                检查对齐 <ArrowRight />
              </button>
              {mate && (
                <>
                  <Stats
                    items={[
                      ["结果", mate.aligned ? "孔列对齐" : "孔列不匹配"],
                      ["最大偏移 mm", decimal(mate.maximum, 6)],
                      ["配对数", mate.pairs.length],
                    ]}
                  />
                  <div className="ieOverlay">
                    <div>
                      <Diagram base={mate.first} overlay={mate.rotated} />
                      <p>
                        <span className="ieOk">A · 当前件</span>　
                        <span className="ieWarn">B · 对接件</span>
                      </p>
                    </div>
                    <div
                      className="ieTable"
                      tabIndex={0}
                      role="region"
                      aria-label="对接孔位及错位量"
                    >
                      <table>
                        <thead>
                          <tr>
                            <th>对应孔</th>
                            <th>错位 mm</th>
                            <th>直径差</th>
                          </tr>
                        </thead>
                        <tbody>
                          {mate.pairs.map((pair) => (
                            <tr key={pair.a}>
                              <td>
                                A{pair.a} → B{pair.b}
                              </td>
                              <td>{decimal(pair.delta, 6)}</td>
                              <td>{decimal(pair.diameter_delta, 6)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </>
              )}</DockPanel>
            </>
          )
        ) : (
          <>
            <DockPanel title="派生文件"><div className="ieTitle">
              <b>派生文件</b>
              <small>R{p.v} · 毫米</small>
            </div>
            <p>
              下载前校验 STEP 与回执指纹。DXF 仅含正视轮廓，STL
              使用三角网格。请在接收端选择 mm。
            </p>
            <div className="ieDownloads">
              {[
                ["profile.dxf", "DXF 轮廓"],
                ["preview-mm.stl", "STL 网格"],
                ["holes.csv", "CSV 孔位"],
              ].map(([k, n]) => (
                <button
                  className="ieAction"
                  key={k}
                  disabled={busy}
                  onClick={() => pull(k)}
                >
                  <ArrowDownToLine />
                  {n}
                </button>
              ))}
            </div></DockPanel>
            <DockPanel title="多规格小批量"><div className="ieTitle">
              <b>多规格小批量</b>
              <small>上限 5 件</small>
            </div>
            <p>
              沿用本版平面尺寸，逐件替换厚度。整包包含每件
              STEP、GLB、SVG、参数、回执与总索引。新规格需重新核图。
            </p>
            <label>
              厚度清单 · mm
              <input
                placeholder="多个厚度用逗号分隔"
                value={pack}
                disabled={busy}
                onChange={(e) => {
                  configure(e.target.value);
                  hint("");
                }}
              />
            </label>
            <button
              className="primary"
              disabled={locked || busy || !pack.trim()}
              onClick={() =>
                task(async () => {
                  const thicknesses = pack.split(/[,，]/).map(reading);
                  if (
                    thicknesses.length > 5 ||
                    new Set(thicknesses).size !== thicknesses.length
                  )
                    throw Error("请输入 1 到 5 个不同厚度。");
                  download(
                    await asset("batch", { ...ref, thicknesses }),
                    "R" + p.v + "-variants.zip",
                  );
                  hint(
                    "已生成 " + thicknesses.length + " 个样件，已发起下载。",
                  );
                })
              }
            >
              <Boxes />
              生成并下载 ZIP
            </button></DockPanel>
          </>
        )}
      </div>
    </div>
    </DockSurface>
  );
}
