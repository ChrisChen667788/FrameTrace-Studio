import { useEffect, useRef, useState } from "react";
import { Film, ScanLine, ArrowRight } from "lucide-react";
import { FrameIndex } from "./ReviewFields";
import type { ReviewSet } from "./PinTime";
import type { Report } from "./Specialist";
import "./masterInspection.css";

type Page = {
  media_binding: { sha256: string; frames: number };
  fps_num: number;
  fps_den: number;
  annotations: { frame: number }[];
};
type Scan = {
  source_sha256: string;
  state: "review" | "blocked";
  issues: string[];
  video: {
    decoded: number;
    flagged_frames: number;
    coverage_complete: boolean;
    shots: {
      start: number;
      end: number;
      decoded: number;
      flagged_frames: number;
    }[];
    first: Record<string, number>;
  };
  pages: Page[];
  page_count: number;
};
const labels: Record<string, string> = {
  black: "黑场",
  freeze: "重复帧",
  near_freeze: "近似冻结",
  occlusion: "保护区变化",
  hdr: "需要 HDR 专项检查",
  wide_gamut: "需要广色域复核",
  unknown_color: "位深或传递函数未确认",
  resolution: "画幅不符",
  codec: "编码不符",
  fps: "帧率不符",
  frames: "帧数不符",
  unmapped: "未映射画面",
};
function explain(code: string) {
  return code.startsWith("pts@")
    ? "时间戳偏移 · F" + code.slice(4)
    : labels[code] || code;
}
const modes = ["静态讲义", "精确重复", "近似冻结"];
type Props = {
  pid: string;
  v: number;
  locked: boolean;
  locate?: (group: ReviewSet) => void;
};

export default function MasterInspection({ pid, v, locked, locate }: Props) {
  const [mode, select] = useState(2);
  const [length, windowSize] = useState("4");
  const [tolerance, noise] = useState("2");
  const [busy, working] = useState(false),
    [error, warn] = useState("");
  const [scan, update] = useState<Scan>();
  const [page, turn] = useState(0),
    [receipt, accept] = useState<Report>();
  const req = useRef<AbortController | null>(null);
  useEffect(
    () => () => {
      req.current?.abort();
    },
    [],
  );
  const clear = () => {
    accept(undefined);
    update(undefined);
    turn(0);
    warn("");
  };
  async function inspect(bound?: Page) {
    if (busy || locked) return;
    warn("");
    accept(undefined);
    if (!bound) clear();
    const id = new AbortController();
    req.current = id;
    working(true);
    try {
      const res = await fetch(
        "/api/review/" + pid + "/" + v + "/" + (bound ? "95" : "68/master"),
        {
          method: "POST",
          headers: {
            "content-type": "application/json",
            "x-frametrace": "local",
          },
          signal: id.signal,
          body: JSON.stringify(
            bound ?? {
              motion: mode > 0,
              ...(mode === 2
                ? {
                    near_freeze: {
                      min_frames: Number(length),
                      tolerance: Number(tolerance),
                    },
                  }
                : {}),
            },
          ),
        },
      );
      const result = await res.json();
      if (id.signal.aborted) return;
      if (!res.ok) throw Error(result.detail || "检查失败");
      if (bound) {
        if (
          result.number !== 95 ||
          result.historical ||
          result.pid !== pid ||
          result.v !== v ||
          result.result?.media_binding?.sha256 !== scan?.source_sha256 ||
          !result.result?.markers?.length
        )
          throw Error("标注与当前母带不符，请重新检查。");
        accept(result);
      } else update(result);
    } catch (e) {
      if (!id.signal.aborted)
        warn(e instanceof Error ? e.message : "检查失败，请重新读取本机成片。");
    } finally {
      if (!id.signal.aborted) working(false);
    }
  }
  const current = scan?.pages[page];
  const valid =
    mode !== 2 ||
    (/^[1-9]\d*$/.test(length) &&
      Number(length) >= 3 &&
      Number(length) <= 240 &&
      /^[1-9]\d*$/.test(tolerance) &&
      Number(tolerance) <= 32);
  return (
    <section className="ft-master-qc" aria-label="本版成片逐帧检查">
      <div className="ft-lab-row">
        <h4>
          <Film />
          本版成片
        </h4>
        <small>R{v} · 本地解码 · 不修改工程</small>
      </div>
      <div className="ft-lab-row">
        <label>
          运动要求
          <select
            value={mode}
            disabled={locked || busy}
            onChange={(e) => {
              clear();
              select(Number(e.target.value));
            }}
          >
            {modes.map((name, index) => (
              <option key={name} value={index}>
                {name}
              </option>
            ))}
          </select>
        </label>
        {mode === 2 && (
          <>
            <label>
              连续帧数
              <input
                type="number"
                min={3}
                max={240}
                disabled={busy || locked}
                value={length}
                onChange={(e) => {
                  clear();
                  windowSize(e.target.value);
                }}
              />
            </label>
            <label>
              通道容差
              <input
                type="number"
                min={1}
                max={32}
                disabled={busy || locked}
                value={tolerance}
                onChange={(e) => {
                  clear();
                  noise(e.target.value);
                }}
              />
            </label>
          </>
        )}
        <button
          type="button"
          disabled={locked || busy || !valid}
          className="ft-run"
          onClick={() => inspect()}
        >
          <ScanLine />
          {busy ? "正在核对…" : "检查本版成片"}
        </button>
      </div>
      <p>
        {!valid
          ? "连续帧数应为 3–240，通道容差应为 1–32。"
          : mode === 0
            ? "仅查黑场、时基与解码覆盖。允许静止画面。"
            : "每次切镜重新判断。刻意停留的画面可能被标记，请到原片确认。"}
        遮挡跟踪需在本机命令行提供参考片与保护框。下方独立输入区用于 PNG
        样本复核。
      </p>
      {busy && (
        <small role="status">正在读取本机证据。长片需要更多时间。</small>
      )}
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {scan && (
        <div className="qc-findings">
          <strong role="status">
            {scan.state === "blocked" ? "需复核" : "未检出所选异常，待复核"} ·{" "}
            {scan.video.decoded} 帧 · {scan.video.flagged_frames} 帧标记
          </strong>
          <small>
            母带 {scan.source_sha256.slice(0, 12)} · {scan.video.shots.length}{" "}
            镜 ·{" "}
            {scan.video.coverage_complete ? "覆盖完整" : "覆盖不足，暂停定位"}
          </small>
          {!!scan.issues.length && (
            <div className="ft-lab-row">
              {scan.issues.map((issue) => (
                <span key={issue}>
                  {explain(issue)}
                  {Number.isInteger(scan.video.first[issue])
                    ? " · 首次 F" + scan.video.first[issue]
                    : ""}
                </span>
              ))}
            </div>
          )}
          {scan.video.shots.length > 1 && (
            <details>
              <summary>
                逐镜查看 ·{" "}
                {scan.video.shots.filter((s) => s.flagged_frames > 0).length}{" "}
                镜有标记
              </summary>
              <ol>
                {scan.video.shots.map((s) => (
                  <li key={s.start}>
                    F{s.start}–F{s.end - 1}　已查 {s.decoded}/{s.end - s.start}{" "}
                    帧　标记 {s.flagged_frames} 帧
                  </li>
                ))}
              </ol>
            </details>
          )}
          {current && (
            <div className="ft-lab-row">
              <select
                aria-label="故障标注页"
                value={page}
                disabled={busy}
                onChange={(e) => {
                  turn(+e.target.value);
                  accept(undefined);
                  warn("");
                }}
              >
                {scan.pages.map((p, i) => (
                  <option key={i} value={i}>
                    第 {i + 1} 页 · {p.annotations.length} 处边界
                  </option>
                ))}
              </select>
              <button
                type="button"
                disabled={busy || locked}
                onClick={() => inspect(current)}
              >
                核对标注与原片 <ArrowRight />
              </button>
            </div>
          )}
          {scan.page_count > scan.pages.length && (
            <small>
              共 {scan.page_count} 页，其余标注请用本地 inspect 导出。
            </small>
          )}
          {receipt && current && (
            <FrameIndex
              bound
              markers={receipt.result.markers as ReviewSet["markers"]}
              locate={
                locate && !locked
                  ? (index, target, scale, shortcuts) =>
                      locate({
                        index,
                        target,
                        scale,
                        shortcuts,
                        input: JSON.stringify(current),
                        receipt,
                        example: false,
                        numerator: current.fps_num,
                        denominator: current.fps_den,
                        markers: receipt.result.markers as ReviewSet["markers"],
                      })
                  : undefined
              }
            />
          )}
        </div>
      )}
    </section>
  );
}
