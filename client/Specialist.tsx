import type { ReviewSet } from "./PinTime";
import MasterInspection from "./MasterInspection";
import { useReview } from "./ReviewPins";
import { composing } from "./EditKeys";
import AceMusic, { DialoguePreview } from "./AceMusic";
import { AnchorReview } from "./AnchorReview";
import ToolExplorer from "./ToolExplorer";
import { ReviewFields, FrameIndex } from "./ReviewFields";
import React, { useState, useRef, useEffect } from "react";
import {
  ChartSpline,
  Clapperboard,
  Workflow,
  SlidersHorizontal,
  PanelsTopLeft,
  Cuboid,
  Video,
  Zap,
  Landmark,
  ArrowRight,
  Download,
  FileUp,
  RotateCcw,
  ScanLine,
  Undo2,
} from "lucide-react";
import Assembly from "./ReviewAssembly";
import "./specialist.css";
import {
  HistorySelect,
  DependencyTree,
  historyTasks,
  ticket,
} from "./ReviewHistory";

const groups = [
  {
    start: 19,
    icon: Cuboid,
    title: "机械与工艺",
    hint: "核对部件编号、长度单位和时间轴。连续碰撞示例包含中途穿透。",
    tasks: [
      "剖切与结构着色",
      "粒子与跟拍",
      "筛上筛下读图",
      "异构传动校核",
      "滤扇身份连续",
      "连续输送与运镜",
      "旋转采样与运动模糊",
      "连续碰撞与装配",
    ],
  },
  {
    start: 27,
    icon: Video,
    title: "镜头与资产",
    hint: "将实测记录与原始工程对齐。导入记录仅核对内容，身份和授权需独立确认。",
    tasks: [
      "多机位一致性",
      "动态遮罩与长片段",
      "Tripo 存量与重用",
      "工程签收与大装配",
    ],
  },
  {
    start: 31,
    icon: Zap,
    title: "电力与长片",
    hint: "请统一场站、日期和时基。修改后查看涉及的镜头、轨道与字幕。",
    tasks: [
      "电力口径与归属",
      "电量与工况计算",
      "压力情景与量纲",
      "旁白与业务阶段",
      "跨层修改清单",
      "章节与双语时钟",
      "音画流与长片回放",
      "四轨及多轨局改",
      "原片与局改复验",
      "电力交付与母版",
    ],
  },
  {
    start: 41,
    icon: Landmark,
    title: "金融与交付",
    hint: "仅使用脱敏材料。先核对事件时间、岗位和披露范围，再生成角色预览。",
    tasks: [
      "银行原件定位",
      "组织岗位与角色",
      "跨日事件动画",
      "日切与业务日期",
      "歧义追问与候选",
      "跨端幂等查单",
      "迟到消息与补页",
      "客服角色与配音",
      "受限内容检查",
      "教材复开与交付",
    ],
  },
  {
    start: 51,
    icon: ChartSpline,
    title: "数据与讲稿",
    hint: "从指标出处开始，核对图表、评测和配乐节拍。",
    tasks: [
      "大模型指标出处",
      "视觉主题与参考库",
      "训练折线与白板",
      "矩阵与分母变动",
      "吞吐演示与性能仪表",
      "同题配对评测台",
      "执行轨迹与故障复盘",
      "检索与引用核验",
      "出站与信任边界",
      "配乐节拍与源轨",
    ],
  },
  {
    start: 61,
    icon: Clapperboard,
    title: "制作与母版",
    hint: "按帧检查镜头与遮挡，试听仍需独立记录。",
    tasks: [
      "镜头连续与专业曲线",
      "图层与多端版式",
      "语音适配与逐句补录",
      "音素与事件对齐",
      "分布式成本预跑",
      "代理母版与调色回片",
      "增量构建与回滚",
      "逐帧审查与遮挡",
      "母带与配乐复核",
      "完整源包交付",
    ],
  },
  {
    start: 71,
    icon: Workflow,
    title: "运行与服务",
    hint: "仅复演离线记录，不发送订单、不连接外部服务。",
    tasks: [
      "项目上下文与配置继承",
      "供应商版本与计划摘要",
      "材料预检与恢复",
      "本地执行图与离线安装",
      "逐环节自选 API",
      "流程边与产物契约",
      "周期任务与局部停机",
      "订单去重与退款闭环",
      "脱敏诊断与凭据审计",
      "过期保护与恢复",
    ],
  },
  {
    start: 81,
    icon: SlidersHorizontal,
    title: "决策与权限",
    hint: "核对规则影响、历史撤销、许可与角色边界。",
    tasks: [
      "停用与端点健康",
      "偏好学习与解释",
      "负反馈与错例库",
      "偏好与工程撤销",
      "术语与发音库",
      "技能和规则冲突",
      "租户隔离与交付渠道",
      "离线迁移与兼容",
      "许可与声音时限",
      "决策模型独立评估",
    ],
  },
  {
    start: 91,
    icon: PanelsTopLeft,
    title: "工作台与交付",
    hint: "试用空白模板，定位标注。所有结果保留未签收状态。",
    tasks: [
      "统一首屏与自由停靠",
      "案例与新手引导",
      "模型与工具库",
      "专业输入与可编程接口",
      "运行解释与深层审片",
      "无障碍与异常状态",
      "客户交付与许可清单",
      "跨机复开与批量复用",
      "版本追踪与签收撤销",
      "商业交付独立复验",
    ],
  },
];
const states: Record<string, string> = {
  review: "待复核",
  rehearsal: "本机演练",
  unresolved: "待裁决",
  blocked: "需修正",
  draft: "草稿",
  preview: "预览",
  waiting: "待补材料",
  pending_voice: "待配音",
  clarify: "待确认",
  screened: "已筛查",
  candidate: "候选",
  replay: "回放",
};
type Artifact = { name: string; mime: string; base64: string };
export type Report = {
  input_sha256: string;
  result: {
    artifacts?: Artifact[];
    svg?: string;
    state: string;
    issues?: unknown[];
    scope?: string;
    [key: string]: unknown;
  };
};
const format = (v: unknown) => JSON.stringify(v, null, 2);
function save(name: string, data: string | Uint8Array) {
  const url = URL.createObjectURL(
    new Blob([typeof data === "string" ? data : new Uint8Array(data)], {
      type: "application/octet-stream",
    }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = name.replace(/[^\w.\-\u4e00-\u9fa5]/g, "_");
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
function summary(r: Report) {
  const { artifacts, svg, ...rest } = r.result;
  return JSON.stringify(
    rest,
    (_, v) =>
      typeof v === "string" && v.length > 2048
        ? v.slice(0, 160) + "… 详见报告"
        : v,
    2,
  ).slice(0, 32000);
}
function Output({
  r,
  n,
  body,
  revise,
  locate,
  example,
  resume,
}: {
  resume?: ReviewSet;
  locate?: (group: ReviewSet) => void;
  example: boolean;
  r: Report;
  n: number;
  body: string;
  revise: (text: string) => void;
}) {
  const { artifacts = [], svg, scope, issues, state } = r.result;
  const dialogue =
    n === 60 &&
    artifacts.find((a) => a.mime === "audio/wav" && a.name === "dialogue.wav");
  const preview = artifacts.find((a) =>
    ["image/svg+xml", "image/png"].includes(a.mime),
  );
  const src = preview
    ? `data:${preview.mime};base64,${preview.base64}`
    : svg
      ? "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg)
      : "";
  return (
    <>
      <div className="ft-lab-row">
        <strong className={state === "blocked" ? "notice" : ""} role="status">
          {states[state] || state || "复核记录"} · 未签收
        </strong>
        <button
          onClick={() =>
            save(
              "FT-" + n + "-" + r.input_sha256.slice(0, 8) + ".json",
              format(r),
            )
          }
        >
          <Download />
          保存报告
        </button>
      </div>
      <div className="ft-report">
        {n === 41 && Array.isArray(issues) && issues.length > 0 && (
          <AnchorReview
            body={body}
            issues={
              issues as React.ComponentProps<typeof AnchorReview>["issues"]
            }
            revise={revise}
          />
        )}
        {n !== 41 && Array.isArray(issues) && issues.length > 0 && (
          <ul>
            {issues.slice(0, 12).map((x, i) => (
              <li key={i}>{typeof x === "string" ? x : JSON.stringify(x)}</li>
            ))}
          </ul>
        )}
        {typeof scope === "string" && <p>{scope}</p>}
        {n === 1121 && Array.isArray(r.result.delta) && (
          <DependencyTree rows={r.result.delta} />
        )}
        {n === 95 && Array.isArray(r.result.markers) && (
          <FrameIndex
            markers={r.result.markers}
            bound={!!r.result.media_binding}
            resume={resume}
            locate={
              locate
                ? (index, target, scale, shortcuts) => {
                    const { fps_num, fps_den } = JSON.parse(body);
                    locate({
                      index,
                      target,
                      input: body,
                      receipt: r,
                      scale,
                      shortcuts,
                      example,
                      numerator: fps_num,
                      denominator: fps_den,
                      markers: r.result.markers as ReviewSet["markers"],
                    });
                  }
                : undefined
            }
          />
        )}
        {src && <img src={src} alt="生成的复核预览图" />}
        {dialogue && <DialoguePreview base64={dialogue.base64} />}
        <div className="ft-files">
          {svg && (
            <button onClick={() => save("review-" + n + ".svg", svg)}>
              <Download />
              矢量图
            </button>
          )}
          {artifacts.map((a, i) => (
            <button
              key={i}
              onClick={() =>
                save(
                  a.name,
                  Uint8Array.from(atob(a.base64), (c) => c.charCodeAt(0)),
                )
              }
            >
              <Download />
              {a.name}
            </button>
          ))}
        </div>
        <p>输入摘要 · {r.input_sha256.slice(0, 16)}…</p>
        <pre tabIndex={0} aria-label="复核结果预览">
          {summary(r)}
        </pre>
      </div>
    </>
  );
}

export default function Specialist({
  pid,
  v,
  dirty,
  startAtMusic = false,
  startAtReview = false,
  locate,
}: {
  locate?: (group: ReviewSet) => void;
  pid: string;
  v: number;
  dirty: boolean;
  startAtMusic?: boolean;
  startAtReview?: boolean;
}) {
  const review = useReview({ pid, v });
  const [n, choose] = useState(
    startAtMusic ? 60 : startAtReview && review ? 95 : 19,
  );
  const [editor, style] = useState<"form" | "json">("form");
  const [instance, remount] = useState(0);
  const outputBox = useRef<HTMLDivElement>(null);
  const inputBox = useRef<HTMLDivElement>(null);
  const historical = n > 1000;
  const item = historical ? n - 1000 : n;
  const flag = historical ? "?historical=true" : "";
  const label = (x: number) => (x > 1000 ? ticket(x - 1000) : x);
  const legacy = historyTasks.find((g) => Object.hasOwn(g.tasks, item));
  const group = historical
    ? {
        start: 1000,
        tasks: legacy!.tasks as Record<number, string>,
        hint: "本机单独演练。操作只应用于本次输入，不会修改项目、签发授权或提交订单。",
      }
    : groups.find((g) => n >= g.start && n < g.start + g.tasks.length)!;
  const title = group.tasks[n - group.start];
  const tasks = Object.entries(group.tasks).map(
    ([i, t]) => [group.start + Number(i), t] as const,
  );
  const drafts = useRef(new Map<number, string>());
  const [sample, setSample] = useState(""),
    [body, setBody] = useState(""),
    [undo, remember] = useState<string>(),
    [busy, working] = useState(false);
  const [error, fail] = useState(""),
    [report, setReport] = useState<Report>();
  const transfer = useRef<AbortController | null>(null),
    file = useRef<HTMLInputElement>(null);
  const seq = useRef(0);
  function stop() {
    seq.current++;
    transfer.current?.abort();
    working(false);
  }
  function change(text: string, replace = false) {
    stop();
    if (replace) {
      remember(body);
      remount((x) => x + 1);
    }
    drafts.current.set(n, text);
    setBody(text);
    fail("");
    setReport(undefined);
  }
  function select(k: number) {
    if (k === n) return;
    stop();
    setBody("");
    setSample("");
    remember(undefined);
    setReport(undefined);
    fail("");
    style("form");
    choose(k);
  }
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/review/example/" + item + flag, { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) throw Error();
        const text = format(await res.json());
        if (!controller.signal.aborted) {
          setSample(text);
          const prior = n === 95 ? review : undefined;
          const value = drafts.current.get(n) ?? prior?.input ?? text;
          setBody(value);
          if (prior && value === prior.input) setReport(prior.receipt);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) fail("示例读取失败，请切换工序重试。");
      });
    return () => {
      controller.abort();
      seq.current++;
      transfer.current?.abort();
    };
  }, [n]);
  function validEditor() {
    const bad = inputBox.current?.querySelector<HTMLInputElement>(":invalid");
    if (!bad) return true;
    bad.reportValidity();
    bad.focus();
    return false;
  }
  async function run() {
    if (!body.trim() || busy || dirty || !validEditor()) return;
    stop();
    const id = seq.current;
    const controller = new AbortController();
    transfer.current = controller;
    working(true);
    setReport(undefined);
    fail("");
    try {
      const res = await fetch(`/api/review/${pid}/${v}/${item}${flag}`, {
        method: "POST",
        headers: {
          "x-frametrace": "local",
          "content-type": "application/json",
        },
        body,
        signal: controller.signal,
      });
      const data = await res.json();
      if (seq.current !== id) return;
      if (!res.ok) throw Error(data.detail || "无法核对，请检查输入。");
      if (
        data.number !== item ||
        data.historical !== historical ||
        data.pid !== pid ||
        data.v !== v
      )
        throw Error("回执不匹配，已丢弃。");
      setReport(data);
      if (window.matchMedia("(max-width:740px)").matches)
        requestAnimationFrame(() => {
          if (id === seq.current)
            outputBox.current?.scrollIntoView({ block: "nearest" });
        });
    } catch (e) {
      if (id === seq.current)
        fail(e instanceof Error ? e.message : "本机连接中断，请重试。");
    } finally {
      if (id === seq.current) working(false);
    }
  }
  return (
    <div className="ft-lab">
      <div className="ft-groups" role="group" aria-label="工序类别">
        {groups.map((g) => (
          <button
            key={g.start}
            aria-pressed={g === group}
            onClick={() => {
              if (g !== group) select(g.start);
            }}
          >
            <g.icon />
            {g.title}
          </button>
        ))}
      </div>
      <HistorySelect
        value={historical ? item : 0}
        select={(k) => select(k ? k + 1000 : 19)}
      />
      <div className="ft-work">
        <div className="ft-list" role="group" aria-label="工序">
          {tasks.map(([k, t]) => (
            <button key={t} aria-pressed={n === k} onClick={() => select(k)}>
              <span>{label(k)}</span>
              {t}
            </button>
          ))}
        </div>
        <div className="ft-task">
          <select
            aria-label="选择工序"
            value={n}
            onChange={(e) => select(+e.target.value)}
          >
            {tasks.map(([k, t]) => (
              <option key={t} value={k}>
                {label(k)} · {t}
              </option>
            ))}
          </select>
          <div className="ft-lab-row">
            <h3>{title}</h3>
            {review && n !== 95 && (
              <button type="button" onClick={() => select(95)}>
                继续审片 · {review.markers[review.index].id}
              </button>
            )}
            <small>
              R{v} · 仅本机 ·{" "}
              {dirty ? "未含未保存修改" : n === 60 ? "配乐可选" : "只读"}
            </small>
          </div>
          <p>{group.hint}</p>
          {dirty && (
            <p className="notice" role="alert">
              工程有未保存的修改。保存或撤回后再核对。
            </p>
          )}
          {n === 94 && (
            <details>
              <summary>命令行与 API 用法</summary>
              <pre>
                python -m frametrace.review_cli 19 --example &gt; review.json
                {"\n"}python -m frametrace.review_cli 19 --project {pid}{" "}
                --revision {v} --input review.json
              </pre>
            </details>
          )}
          {n === 60 && (
            <AceMusic
              pid={pid}
              v={v}
              body={body}
              locked={dirty || busy || !sample}
              expanded={startAtMusic}
              validEditor={validEditor}
              replace={(data) => {
                if (validEditor()) change(format(data), true);
              }}
            />
          )}
          {n === 69 && (
            <p>
              需分别试听源轨和混音时，请前往「数据与讲稿 →
              配乐节拍与源轨」。在此填入混音样点摘要，可核对保留 48 kHz 双声道
              PCM24 音轨的 MOV。
            </p>
          )}
          {n === 68 && (
            <MasterInspection
              key={pid + "/" + v}
              pid={pid}
              v={v}
              locked={busy || dirty}
              locate={locate}
            />
          )}
          {n === 30 && <Assembly />}
          {n === 93 && <ToolExplorer pid={pid} v={v} />}
          <div className="ft-compare">
            <div className="ft-input" ref={inputBox}>
              <div className="ft-lab-row">
                <strong>{body === sample ? "示例" : "已编辑"}</strong>
                <div className="ft-switch">
                  <button
                    aria-pressed={editor === "form"}
                    onClick={() => style("form")}
                  >
                    表单
                  </button>
                  <button
                    aria-pressed={editor === "json"}
                    onClick={() => style("json")}
                  >
                    源码
                  </button>
                </div>
                <div className="ft-tools">
                  <input
                    hidden
                    ref={file}
                    type="file"
                    accept=".json"
                    aria-label="本地 JSON 文件"
                    onChange={async (e) => {
                      const f = e.target.files?.[0];
                      e.target.value = "";
                      if (!f) return;
                      stop();
                      const id = seq.current;
                      if (f.size > 32 * 1024 ** 2) {
                        fail("文件超过 32 MiB，请分段导入。");
                        return;
                      }
                      try {
                        const text = new TextDecoder("utf-8", {
                          fatal: true,
                        }).decode(await f.arrayBuffer());
                        if (id === seq.current) {
                          style("json");
                          change(text, true);
                        }
                      } catch {
                        if (id === seq.current)
                          fail("读取失败，请检查文件及编码。");
                      }
                    }}
                  />
                  <button
                    disabled={!sample}
                    onClick={() => file.current?.click()}
                  >
                    <FileUp />
                    导入
                  </button>
                  <button
                    disabled={!body}
                    onClick={() => save("FT-" + n + "-input.json", body)}
                    aria-label="保存输入"
                    title="保存输入"
                  >
                    <Download />
                  </button>
                  <button
                    disabled={!sample || sample === body}
                    onClick={() => change(sample, true)}
                    title="恢复示例"
                    aria-label="恢复示例"
                  >
                    <RotateCcw />
                  </button>
                  {undo !== undefined && (
                    <button
                      onClick={() => change(undo, true)}
                      aria-label="撤销替换"
                      title="撤销替换"
                    >
                      <Undo2 />
                    </button>
                  )}
                </div>
              </div>
              {editor === "form" && body ? (
                <ReviewFields
                  key={n + "." + instance}
                  n={n}
                  text={body}
                  onChange={(v) => {
                    remember(body);
                    change(v);
                  }}
                />
              ) : (
                <textarea
                  aria-label={title + " JSON 输入"}
                  spellCheck={false}
                  readOnly={!sample}
                  value={body}
                  onChange={(e) => change(e.target.value)}
                  onKeyDown={(e) => {
                    if (
                      !e.defaultPrevented &&
                      !composing(e.nativeEvent) &&
                      !e.repeat &&
                      !e.altKey &&
                      !e.shiftKey &&
                      e.ctrlKey !== e.metaKey &&
                      e.key === "Enter"
                    ) {
                      e.preventDefault();
                      void run();
                    }
                  }}
                />
              )}
              <div className="ft-lab-row">
                <small>关闭前请保存输入</small>
                <button
                  className="ft-run"
                  disabled={!body.trim() || busy || dirty}
                  onClick={run}
                >
                  {busy ? "核对中…" : "开始核对"}
                  <ArrowRight />
                </button>
              </div>
            </div>
            <div className="ft-output" ref={outputBox}>
              {error ? (
                <p role="alert" className="notice">
                  {error}
                </p>
              ) : report ? (
                <Output
                  r={report}
                  locate={
                    locate
                      ? (group) => {
                          if (validEditor()) locate(group);
                        }
                      : undefined
                  }
                  example={body === sample}
                  resume={review?.receipt === report ? review : undefined}
                  n={n}
                  body={body}
                  revise={(text) => change(text, true)}
                />
              ) : (
                <div className="ft-empty" role="status">
                  <ScanLine />
                  <strong>{busy ? "正在本机核对" : "等待核对"}</strong>
                  <p>
                    {busy
                      ? "修改输入可忽略本次结果。"
                      : "可直接试用示例，或导入脱敏 JSON。结果不会修改工程或签收记录。"}
                  </p>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
