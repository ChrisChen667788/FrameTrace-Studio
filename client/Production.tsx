import { DockPanel } from "./PanelGroups";
import { preference, remember, targetRun } from "./NavigationStorage";
import { DockSurface } from "./Dock";
import { MasterMonitor } from "./MasterMonitor";
import { SplitHandle } from "./WorkbenchControls";
import {
  Star,
  PanelRightClose,
  PanelRightOpen,
  RotateCcw,
  TriangleAlert,
} from "lucide-react";
import { navigateSections } from "./Revision";
import { rankedMatches } from "./ToolSearch";
import Advisor from "./Advisor";
import Acceptance from "./Acceptance";
import LabLauncher from "./LabLauncher";
import { useEffect, useState, useRef } from "react";
import {
  DraftingCompass,
  Ruler,
  FileSearch,
  Scan,
  Boxes,
  Crosshair,
  CircleDot,
  Aperture,
  X,
  FileText,
  Box,
  Clapperboard,
  AudioLines,
  ArrowUpRight,
  ChevronRight,
  ChevronDown,
  Search,
  SearchX,
  History,
  BookOpen,
  Layers,
  ScanLine,
  Rows3,
  ShieldCheck,
  Settings2,
  FolderInput,
  ArrowRight,
} from "lucide-react";
import { api, Project, fileURL } from "./model";
import Viewport from "./Viewer";
import "./production.css";
import { Session } from "./Session86";
export type ProductionView = {
  project: string;
  track: number;
  q: string;
  showHistory: boolean;
  favorites: boolean;
  scroll: number;
  closed: Record<number, boolean>;
};
type Props = {
  previous: React.RefObject<ProductionView | null>;
  seed: string;
  clearSeed: () => void;
  p: Project;
  mode: string;
  dirty: boolean;
  go: (tab: string, n?: number) => void;
  send: (img: Blob) => void;
  reload: () => void;
};
type Tool = {
  id: string;
  title: string;
  hint: string;
  version: string;
  kind: string;
};
type Row = {
  op: string;
  rid: string;
  seq: number;
  summary: string;
  count: number;
};
const tracks = [
  ["资料准备", FolderInput, [13, 17, 21, 25]],
  ["工业资产", Box, [29, 33, 37, 41]],
  ["分镜与动效", Clapperboard, [45, 49]],
  ["镜头与运镜", ScanLine, [53, 73]],
  ["声音与成片", AudioLines, [57, 61, 65, 69]],
  ["混合制作", Layers, [81, 85]],
  ["复核与发行", ShieldCheck, [9, 77, 93, 97]],
  ["工作区", Settings2, [1, 5, 89]],
] as const;
const sections = [
  "指令识别",
  "修订保护",
  "授权与撤回",
  "工程简报",
  "文件收件",
  "原文证据",
  "行业校验",
  "图纸尺寸",
  "零件建模",
  "装配运动",
  "资产交接",
  "时间线",
  "视觉母版",
  "摄影机",
  "逐句配音",
  "增量渲染",
  "母片复核",
  "长片复建",
  "跨引擎",
  "成员与租约",
  "托管任务",
  "混合制作",
  "语音与窗口",
  "离线部署",
  "行业试点",
];
// Each row in media._contact contains the first, middle and last decoded frames.
// Verify dimensions and shot identity before projecting a crop. No extra decoders.
function useContact(p: Project, enabled: boolean) {
  const [sheet, show] = useState("");
  useEffect(() => {
    const shots = p.data.shots,
      result = p.report;
    if (
      !enabled ||
      !shots.length ||
      result?.checks?.sample_frames?.length !== shots.length * 3 ||
      !shots.every(
        (shot, i) =>
          result.shots?.[i]?.id === shot.id && result.shots[i].frames > 0,
      )
    )
      return;
    const img = new Image();
    img.onload = () => {
      if (
        img.naturalWidth === 1032 &&
        img.naturalHeight === 20 + shots.length * 226
      )
        show(img.src);
    };
    img.src = fileURL(p, "contact.jpg");
    return () => {
      img.onload = null;
    };
  }, [p.pid, p.v, enabled]);
  return sheet;
}
export default function Production({
  previous,
  seed,
  clearSeed,
  p,
  mode,
  dirty,
  go,
  send,
  reload,
}: Props) {
  const cad = p.data.kind === "cad",
    ready = p.status === "ready",
    guide = mode === "引导",
    review = mode === "审阅";
  const sheet = useContact(p, ready && !cad);
  const [tools, catalog] = useState<Tool[]>([]),
    [record, setRecord] = useState(""),
    [runs, history] = useState<Row[]>([]),
    [error, fail] = useState("");
  const project = [p.pid, p.v, mode].join("/");
  const last = previous.current?.project === project ? previous.current : null;
  const [track, switchTo] = useState(
      last?.track ?? (review ? 6 : cad && !guide ? 1 : 0),
    ),
    [q, filter] = useState(last?.q ?? ""),
    [dense, density] = useState(() => preference("ft.density") || "标准");
  const cache = "ft.favorites." + p.data.kind;
  const [stars, update] = useState<string[]>(() => {
    try {
      const ids = JSON.parse(localStorage.getItem(cache) || "[]");
      return Array.isArray(ids)
        ? ids.filter((id) => typeof id === "string")
        : [];
    } catch {
      return [];
    }
  });
  const [favorites, selectStars] = useState(last?.favorites ?? false);
  const [message, reportAction] = useState("");
  const [wide, focus] = useState(false);
  const [attempt, retry] = useState(0);
  const [pending, loading] = useState(true);
  const [cursor, highlight] = useState(-1);
  const [showHistory, toggle] = useState(last?.showHistory ?? false),
    [shot, pick] = useState(0);
  const cuts = useRef<HTMLDivElement>(null),
    input = useRef<HTMLInputElement>(null),
    screen = useRef<HTMLVideoElement>(null),
    scroll = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!message) return;
    const timer = window.setTimeout(() => reportAction(""), 2600);
    return () => clearTimeout(timer);
  }, [message]);
  const mark = (t: Tool) => {
    const has = stars.includes(t.id);
    const next = has ? stars.filter((id) => id !== t.id) : [...stars, t.id];
    update(next);
    try {
      localStorage.setItem(cache, JSON.stringify(next));
      reportAction((has ? "已移出收藏 · " : "已收藏 · ") + t.title);
    } catch {
      reportAction("本机存储不可用，收藏仅在本页保留");
    }
  };
  const pinButton = (t: Tool) => (
    <button
      className="toolStar"
      aria-label={(stars.includes(t.id) ? "取消收藏" : "收藏") + t.title}
      data-tip={stars.includes(t.id) ? "取消收藏" : "收藏工具"}
      aria-pressed={stars.includes(t.id)}
      onClick={() => mark(t)}
    >
      <Star fill={stars.includes(t.id) ? "currentColor" : "none"} />
    </button>
  );
  useEffect(() => {
    let live = true;
    fail("");
    loading(true);
    Promise.all([
      api("studio/catalog"),
      api("studio/" + p.pid + "/" + p.v + "/history"),
    ])
      .then(([list, log]) => {
        if (!live) return;
        catalog(
          [...list.tools]
            .sort(
              (a, b) =>
                Number(b.id.startsWith("x")) - Number(a.id.startsWith("x")),
            )
            .filter((t: Tool) => t.kind === "all" || t.kind === p.data.kind),
        );
        history(log);
      })
      .catch((e) => live && fail(e.message))
      .finally(() => {
        if (live) loading(false);
      });
    const key = (e: KeyboardEvent) => {
      if (
        e.key === "/" &&
        !e.metaKey &&
        !e.ctrlKey &&
        !e.defaultPrevented &&
        !e.isComposing &&
        !(e.target as HTMLElement)?.isContentEditable &&
        !["INPUT", "TEXTAREA", "SELECT"].includes(
          (document.activeElement as HTMLElement)?.tagName,
        ) &&
        !document.querySelector("dialog[open]")
      ) {
        e.preventDefault();
        focus(false);
        requestAnimationFrame(() => input.current?.focus());
      }
    };
    window.addEventListener("keydown", key);
    return () => {
      live = false;
      window.removeEventListener("keydown", key);
    };
  }, [p.pid, p.v, attempt]);
  const group = (id: string) =>
    id.startsWith("v")
      ? 100 + Math.floor(Number(id.slice(1)) / 4)
      : id.startsWith("x")
        ? 24 + Number(id[1])
        : Math.floor((Number(id.slice(1)) - 1) / 4);
  const classic = [
    ["委托与授权", "讲义与求值", "工艺与脚本", "课程与版式", "复核与外发"],
    ["读图与裁决", "零件与尺寸链", "装配与干涉", "拆解与计量", "精简与签核"],
    [
      "相机与棚拍",
      "布光与安全区",
      "运镜与标定",
      "接触表与保护层",
      "母版与交接",
    ],
    ["剪辑与旁白", "录音与锚点", "转场与母带", "复演与成本", "复课与验包"],
    ["任务与预算", "核验与结算", "扩展与语音", "录音与参考", "评测与发行"],
  ];
  const heading = (id: string) =>
    id.startsWith("v")
      ? classic[+id[1] - 1]?.[Math.floor(+id.slice(2) / 4)]
      : id.startsWith("x")
        ? [
            "",
            "证据核对",
            "精密工程",
            "摄影",
            "合成与剪辑",
            "团队协作",
            "交付验证",
          ][+id[1]]
        : sections[group(id)];
  const selected = (t: Tool, i: number) => {
    if (t.id.startsWith("x")) return i === [0, 0, 1, 3, 2, 5, 6][+t.id[1]];
    if (t.id.startsWith("v")) {
      const k = +t.id.slice(1);
      return (
        i ===
        (k < 116
          ? 0
          : k < 120
            ? 6
            : k < 220
              ? 1
              : k < 320
                ? 3
                : k < 416
                  ? 4
                  : k < 420
                    ? 6
                    : k < 516
                      ? 7
                      : 6)
      );
    }
    return tracks[i][2].some((k) => Math.floor(k / 4) === group(t.id));
  };
  const [closed, fold] = useState<Record<number, boolean>>(last?.closed ?? {});
  useEffect(() => {
    if (!tools.length || !last) return;
    scroll.current?.scrollTo(0, last.scroll);
    previous.current = null;
  }, [tools]);
  const available = tracks
    .map((_, i) => i)
    .filter((i) => tools.some((t) => selected(t, i)));
  const choose = (i: number) => {
    selectStars(false);
    switchTo(i);
    filter("");
    toggle(false);
    scroll.current?.scrollTo(0, 0);
  };
  const launch = (id: string, rid?: string) => {
    if (["x602", "slurry", "circuit"].includes(id) && rid) {
      setRecord(rid);
      return;
    }
    previous.current = {
      project,
      track,
      q,
      showHistory,
      favorites,
      closed,
      scroll: scroll.current?.scrollTop || 0,
    };
    remember(`ws.${p.data.kind}`, id);
    targetRun(p.pid, rid || null);
    if (location.hash) window.history.replaceState(null, "", location.pathname);
    go("workshop");
  };
  const s = p.data.shots[shot],
    params = p.data.params;
  const labels = cad
    ? [
        [FileText, "图纸", p.data.reference ? "已关联" : "待补图"],
        [
          Box,
          "模型",
          (
            {
              flange: "法兰",
              sleeve: "轴套",
              panel: "面板",
              rail: "仪表板",
            } as Record<string, string>
          )[params.kind] || "零件",
        ],
        [
          Ruler,
          "厚度",
          params.thickness != null
            ? params.thickness + " " + params.unit
            : "待核对",
        ],
        [
          ShieldCheck,
          "复核",
          p.flags.length ? p.flags.length + " 项" : "待签认",
        ],
      ]
    : [
        [
          BookOpen,
          "知识",
          new Set(p.data.shots.map((s) => s.source).filter(Boolean)).size +
            " 个来源",
        ],
        [Box, "素材", p.data.shots.filter((s) => s.asset).length + " 条"],
        [Clapperboard, "镜头", p.data.shots.length + " 镜"],
        [AudioLines, "旁白", p.data.voice ? "已启用" : "静音"],
      ];
  const first = available.includes(track) ? track : available[0];
  const pinned = new Set(stars);
  const visible =
    q.trim() || favorites
      ? rankedMatches(
          favorites ? tools.filter((t) => pinned.has(t.id)) : tools,
          q,
          (t) => [
            t.id,
            t.title,
            t.hint,
            t.version,
            heading(t.id),
            tracks.find((_, n) => selected(t, n))?.[0],
          ],
        )
      : tools.filter((t) => selected(t, first));
  const titles = new Map(tools.map((tool) => [tool.id, tool.title]));
  titles.set("x602", "制作经验助手");
  titles.set("slurry", "物料衡算与讲解");
  titles.set("circuit", "工艺回路动效");
  const records = showHistory
    ? rankedMatches(runs, q, (r) => [
        "#" + r.seq,
        titles.get(r.op),
        r.summary,
        r.op,
      ])
    : [];
  const uses = new Map<string, number>();
  for (const run of runs) uses.set(run.op, (uses.get(run.op) ?? 0) + 1);
  const total = showHistory ? records.length : visible.length;
  const suggested = cursor >= 0 && cursor < total ? cursor : 0;
  const counts = new Map<number, number>();
  visible.forEach((t) =>
    counts.set(group(t.id), (counts.get(group(t.id)) || 0) + 1),
  );
  const icons = [
    FileSearch,
    DraftingCompass,
    Clapperboard,
    Aperture,
    AudioLines,
    Layers,
    ShieldCheck,
    Settings2,
  ];
  const detailIcons = [
    DraftingCompass,
    FileSearch,
    Box,
    Scan,
    Crosshair,
    Boxes,
    Ruler,
    Layers,
    CircleDot,
    Aperture,
  ];
  const resetQuery = (value: string) => {
    filter(value);
    highlight(-1);
    scroll.current?.scrollTo(0, 0);
  };
  const concise: Record<string, string> = {
    x201: "检查闭合轮廓、尺寸引线和图纸单位",
    x202: "比对两次录入的尺寸，定位差异并批注",
    x203: "复算孔径与孔底余量，检查实体轮廓",
    x204: "对照 STEP 和预览网格，逐孔检查偏差",
    x205: "比对独立测点、理论孔心和形位要求",
    x206: "检查多份 STEP 的装配位置与拾取对象",
    x101: "把相关原文、旁白和画面逐条对应",
    x102: "按业务日还原时间线，核对讲师与学员视图",
    x103: "追踪改稿涉及的图像、声音与交付文件",
  };
  const describe = (t: Tool) =>
    concise[t.id] || t.hint.split(/[。；]/)[0] || t.hint;
  return (
    <div className="prod" data-density={dense}>
      <div className="prodTitle">
        <div className="prodIdentity">
          <h2 title={p.data.title}>{p.data.title}</h2>
          <small>R{String(p.v).padStart(2, "0")}</small>
          <span className={ready && !dirty ? "ok" : ""} role="status">
            {dirty
              ? "预览已保存版"
              : ready
                ? "已生成"
                : p.status === "draft"
                  ? "待生成"
                  : p.status === "error"
                    ? "生成失败"
                    : "生成中"}
          </span>
        </div>
        <div>
          {/^apply S[0-9]{2} [a-f0-9]{32}$/.test(
            p.history[0]?.reason || "",
          ) && (
            <button
              disabled={dirty || review}
              onClick={async () => {
                if (!confirm("保留本版并新建恢复原片的修订？")) return;
                try {
                  const rid = p.history[0].reason.split(" ")[2];
                  const past = await api(
                    "studio/" + p.pid + "/" + (p.v - 1) + "/runs/" + rid,
                  );
                  await api(
                    "candidate/" + p.pid + "/" + p.v + "/restore",
                    "POST",
                    { rid, approval: past.result.data.approval },
                  );
                  reload();
                } catch (e: any) {
                  fail(e.message);
                }
              }}
            >
              恢复原片
            </button>
          )}
          <LabLauncher key={p.pid + ":" + p.v} p={p} disabled={dirty || review || p.status === "running" || p.status === "queued"} />
          <Acceptance
            key={"evidence-" + p.pid + "-" + p.v}
            p={p}
            launch={launch}
            ids={tools.map((t) => t.id)}
            disabled={
              dirty || review || p.status === "queued" || p.status === "running"
            }
          />
          <Session
            key={p.pid + p.v}
            p={p}
            blocked={
              dirty || review || p.status === "queued" || p.status === "running"
            }
            refresh={reload}
          />
          <select
            title="信息密度"
            aria-label="信息密度"
            value={dense}
            onChange={(e) => {
              density(e.target.value);
              remember("ft.density", e.target.value);
            }}
          >
            {["宽松", "标准", "紧凑"].map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
          <button
            className="toggleTools"
            aria-label={wide ? "显示制作面板" : "收起制作面板"}
            aria-expanded={!wide}
            aria-controls="productionTools"
            onClick={() => focus(!wide)}
          >
            {wide ? <PanelRightOpen /> : <PanelRightClose />}
          </button>
          <button
            className="primary"
            onClick={() => go(review ? "check" : "main")}
          >
            {review ? "检查本版" : cad ? "编辑尺寸" : "编辑分镜"}
            <ArrowUpRight />
          </button>
        </div>
      </div>
      <div className="prodLayout" data-wide={wide}>
        <DockSurface
          name="production"
          title="制作面板"
          scope={p.data.kind}
          restore={() => focus(false)}
          before={<>
        <div className="prodLeft">
          <div className="prodView">
            {ready && p.report ? (
              cad ? (
                <Viewport
                  url={fileURL(p, "model.glb")}
                  report={{ ...p.report, auto: true }}
                  send={send}
                />
              ) : (
                <MasterMonitor
                  p={p}
                  screen={screen}
                  track={(frame) => {
                    const i =
                      p.report.shots?.filter(
                        (row: any) => row.start_frame <= frame,
                      ).length - 1;
                    if (i >= 0 && i < p.data.shots.length && i !== shot) {
                      pick(i);
                      const btn = cuts.current?.querySelectorAll<HTMLElement>("button")[i];
                      if (btn?.parentElement)
                        btn.parentElement.scrollLeft =
                          btn.offsetLeft - btn.parentElement.offsetLeft - 5;
                    }
                  }}
                />
              )
            ) : (
              <div className="prodBlank">
                {cad ? <Box /> : <Clapperboard />}
                <b>
                  {p.error || "先核对" + (cad ? "尺寸和单位" : "分镜与来源")}
                </b>
                <button onClick={() => go("main")}>
                  前往编辑器 <ChevronRight />
                </button>
              </div>
            )}
          </div>
          {!cad && s && (
            <DockPanel title="镜头索引"><div
              className="prodCuts" ref={cuts}
              onKeyDown={navigateSections}
              role="group"
              aria-label="镜头索引"
            >
              {p.data.shots.map((x, i) => (
                <button
                  key={x.id}
                  data-frame={p.report?.shots?.[i]?.start_frame}
                  aria-pressed={shot === i}
                  onClick={() => {
                    pick(i);
                    if (screen.current && p.report?.shots?.[i])
                      screen.current.currentTime =
                        p.report.shots[i].start_frame / p.report.fps;
                  }}
                >
                  {sheet && (
                    <i
                      aria-hidden="true"
                      className="cutMini"
                      style={{
                        backgroundImage: `url("${sheet}")`,
                        backgroundPosition: `-71.2px -${(16 + 226 * i) * 0.2}px`,
                      }}
                    />
                  )}
                  <span>
                    <b>{x.title}</b>
                    <small>
                      {x.id}
                      {ready &&
                        p.report?.fps > 0 &&
                        p.report.shots?.[i]?.id === x.id && (
                          <>
                            {" "}
                            ·{" "}
                            {(p.report.shots[i].frames / p.report.fps).toFixed(
                              2,
                            )}{" "}
                            秒
                          </>
                        )}
                    </small>
                  </span>
                </button>
              ))}
            </div></DockPanel>
          )}
          <DockPanel title="项目概况"><div className="prodStats">
            {labels.map(([I, k, v]: any, i) => (
              <button
                key={k}
                onClick={() =>
                  go(
                    cad
                      ? ["ref", "main", "drawing", "check"][i]
                      : ["desk", "film", "clip", "main"][i],
                    cad ? undefined : shot,
                  )
                }
              >
                <I />
                <span>{k}</span>
                <b>{v}</b>
              </button>
            ))}
          </div></DockPanel>
          <DockPanel title="来源摘录"><div className="prodContext">
            <span>{cad ? "尺寸来源" : s?.source || "原文摘录"}</span>
            <p>
              {cad
                ? p.data.reference
                  ? "已关联图纸。保存改动会清除对应尺寸的旧定位。"
                  : "来自参数表。复核前请关联图纸并标注来源。"
                : s?.quote}
            </p>
            <button
              onClick={() => go(cad ? "ref" : "main", cad ? undefined : shot)}
            >
              {cad ? "查看图纸" : "查看原文"} <ArrowRight />
            </button>
          </div></DockPanel>
        </div>
        <SplitHandle kind={cad ? "cad" : "film"} />
        </>}
        >
          <div className="prodRight" id="productionTools">
            <DockPanel title="流程与收藏"><div className="prodTop">
              <button
                aria-pressed={!showHistory && !favorites}
                onClick={() => {
                  toggle(false);
                  selectStars(false);
                  filter("");
                  highlight(-1);
                  scroll.current?.scrollTo(0, 0);
                }}
              >
                <Rows3 />
                制作流程
              </button>
              <button
                aria-pressed={favorites}
                aria-label="常用收藏"
                onClick={() => {
                  selectStars(true);
                  toggle(false);
                  highlight(-1);
                  filter("");
                  scroll.current?.scrollTo(0, 0);
                }}
              >
                <Star />
                收藏{stars.length ? " · " + stars.length : ""}
              </button>
              <button
                aria-pressed={showHistory}
                onClick={() => {
                  toggle(true);
                  selectStars(false);
                  highlight(-1);
                  scroll.current?.scrollTo(0, 0);
                  filter("");
                }}
              >
                <History />
                记录 · {runs.length}
              </button>
              <button onClick={() => go("workshop")} title="全部工具">
                专业工坊
                <ArrowUpRight />
              </button>
            </div></DockPanel>
            <DockPanel title="工具搜索"><div className="prodFind">
              <Search />
              <input
                ref={input}
                value={q}
                onChange={(e) => resetQuery(e.target.value.trimStart())}
                onKeyDown={(e) => {
                  if (e.nativeEvent.isComposing) return;
                  if (e.key === "Escape") {
                    e.stopPropagation();
                    if (q) resetQuery("");
                    else input.current?.blur();
                    return;
                  }
                  if (!q.trim() || !total) return;
                  if (e.key === "Enter") {
                    e.preventDefault();
                    if (e.altKey) {
                      if (!showHistory) mark(visible[suggested]);
                    } else if (showHistory) {
                      const run = records[suggested];
                      launch(run.op, run.rid);
                    } else launch(visible[suggested].id);
                    return;
                  }
                  if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                    e.preventDefault();
                    const next =
                      (suggested + total + (e.key === "ArrowDown" ? 1 : -1)) %
                      total;
                    highlight(next);
                    scroll.current?.querySelector<HTMLElement>("#found-" + next)
                      ?.scrollIntoView({ block: "nearest" });
                  }
                }}
                role="combobox"
                aria-keyshortcuts="/"
                aria-autocomplete="list"
                aria-controls="found-tools"
                aria-expanded={!!q.trim()}
                aria-activedescendant={
                  q.trim() && total ? "found-" + suggested : undefined
                }
                placeholder={
                  showHistory
                    ? "搜索记录、工具或编号"
                    : favorites
                      ? "在收藏中搜索"
                      : tools.length
                        ? "搜索 " + tools.length + " 项工具或输入任务"
                        : "搜索工具或输入任务"
                }
                title={
                  showHistory
                    ? "支持记录编号、工具名称和结果摘要"
                    : "支持名称、编号、版本和任务描述，空格组合搜索"
                }
                aria-label="搜索制作工具"
              />
              {q ? (
                <button
                  aria-label="清空工具搜索"
                  onClick={() => {
                    resetQuery("");
                    input.current?.focus();
                  }}
                >
                  <X />
                </button>
              ) : (
                <kbd>/</kbd>
              )}
            </div>
            </DockPanel>
            <DockPanel title="经验助手"><Advisor
              p={p}
              key={p.pid + "-" + p.v}
              dirty={dirty || review}
              q={favorites || showHistory ? "" : q}
              record={record}
              seed={seed}
              reset={() => {
                setRecord("");
                clearSeed();
              }}
              launch={launch}
              onRun={() =>
                api("studio/" + p.pid + "/" + p.v + "/history")
                  .then(history)
                  .catch((e) => fail(e.message))
              }
            />
            </DockPanel>
            <DockPanel title="工具与记录">
            {!showHistory && !q && !favorites && (
              <div
                className="prodTracks"
                onKeyDown={navigateSections}
                role="group"
                aria-label="制作分类"
              >
                {available.map((i) => {
                  const Icon = tracks[i][1];
                  return (
                    <button
                      key={i}
                      aria-pressed={first === i}
                      onClick={() => choose(i)}
                    >
                      <Icon />
                      {tracks[i][0]}
                    </button>
                  );
                })}
              </div>
            )}
            {q && (
              <div className="foundCount" role="status">
                {total} 项匹配
                {showHistory ? "记录" : favorites ? "收藏" : "工具"}
                {!!total && <span>↑ ↓ 选择　↵ 打开</span>}
                {!showHistory && !!total && pinButton(visible[suggested])}
              </div>
            )}
            <span role="status" className="starStatus">
              {message}
            </span>
            <div
              id="found-tools"
              role={q.trim() ? "listbox" : "region"}
              aria-label={showHistory ? "制作记录" : "工具列表"}
              className="prodQueue"
              ref={scroll}
            >
              {pending && <p role="status">正在加载制作工具…</p>}
              {error && (
                <div className="prodError" role="alert">
                  <p>
                    <TriangleAlert />
                    {error}
                  </p>
                  <button onClick={() => retry((n) => n + 1)}>
                    <RotateCcw />
                    重新加载
                  </button>
                </div>
              )}
              {favorites && !q && !visible.length && !pending && !error && (
                <div className="noStars">
                  <Star />
                  <b>还没有收藏工具</b>
                  <p>点击工具旁的星标，就能在同类项目中快速找到它。</p>
                  <button onClick={() => selectStars(false)}>
                    浏览制作流程 <ArrowRight />
                  </button>
                </div>
              )}
              {guide && !showHistory && !q && !favorites && (
                <p>
                  先打开一项查看所需材料。每次运行都保留记录，切换工作室可查看更紧凑的工序列表。
                </p>
              )}
              {showHistory
                ? records.length
                  ? records.map((r, i) => (
                      <button
                        className="prodTask prodLog"
                        key={r.rid}
                        id={"found-" + i}
                        role={q.trim() ? "option" : undefined}
                        aria-selected={q.trim() ? suggested === i : undefined}
                        title={r.summary}
                        onClick={() => launch(r.op, r.rid)}
                      >
                        <small>#{r.seq}</small>
                        <span>
                          <b>{titles.get(r.op) || r.op}</b>
                          <small>{r.summary}</small>
                        </span>
                        <ChevronRight />
                      </button>
                    ))
                  : !q &&
                    !pending &&
                    !error && (
                      <div className="noStars">
                        <History />
                        <b>还没有执行记录</b>
                        <p>
                          完成第一项制作后，可以在这里重新打开当前修订的结果。
                        </p>
                        <button onClick={() => toggle(false)}>
                          浏览制作流程 <ArrowRight />
                        </button>
                      </div>
                    )
                : visible.map((t, i) => {
                    const key = group(t.id);
                    const done = uses.get(t.id) ?? 0;
                    const category = available.find((n) => selected(t, n));
                    const I =
                      (t.id.startsWith("x2") &&
                        detailIcons[+t.id.slice(2) - 1]) ||
                      icons[category ?? 0];
                    return (
                      <div key={t.id} className="prodEntry">
                        {!q &&
                          !favorites &&
                          (i === 0 ||
                            group(t.id) !== group(visible[i - 1].id)) && (
                            <button
                              className="prodSub"
                              aria-expanded={!closed[key]}
                              onClick={() =>
                                fold((prev) => ({ ...prev, [key]: !prev[key] }))
                              }
                            >
                              <ChevronDown />
                              {heading(t.id)}
                              <span>{counts.get(key)} 项</span>
                            </button>
                          )}
                        {(q.trim() || favorites || !closed[key]) && (
                          <div className="toolLine">
                            <button
                              className="prodTask"
                              id={"found-" + i}
                              role={q.trim() ? "option" : undefined}
                              aria-selected={
                                q.trim() ? suggested === i : undefined
                              }
                              onClick={() => launch(t.id)}
                              title={t.hint + " · " + t.id + " · " + t.version}
                            >
                              <i className="toolMark" data-category={category}>
                                <I />
                              </i>
                              <span>
                                <b>{t.title}</b>
                                {(dense !== "紧凑" || guide) && (
                                  <small>
                                    {q ? t.id + " · " : ""}
                                    {dense === "宽松" || guide
                                      ? t.hint
                                      : describe(t)}
                                  </small>
                                )}
                              </span>
                              {done ? (
                                <span className="prodDone" title="执行记录数">
                                  <History />
                                  {done}
                                </span>
                              ) : (
                                <ChevronRight />
                              )}
                            </button>
                            {!q && pinButton(t)}
                          </div>
                        )}
                      </div>
                    );
                  })}
              {q && !total && !pending && !error && (
                <div className="noStars">
                  <SearchX />
                  <b>
                    {showHistory
                      ? "没有匹配的执行记录"
                      : favorites
                        ? "收藏中没有匹配项"
                        : "当前工程没有匹配项"}
                  </b>
                  <p>
                    {showHistory
                      ? "试试记录编号、工具名称或摘要里的词。"
                      : "试试工具名称、编号或版本，也可以用空格分隔关键词。"}
                  </p>
                  <button
                    onClick={() => {
                      if (favorites || showHistory) {
                        selectStars(false);
                        toggle(false);
                      } else resetQuery("");
                      input.current?.focus();
                    }}
                  >
                    {favorites || showHistory ? "搜索全部工具" : "清空搜索"}{" "}
                    <ArrowRight />
                  </button>
                </div>
              )}
            </div>
            </DockPanel>
          </div>
        </DockSurface>
      </div>
    </div>
  );
}
