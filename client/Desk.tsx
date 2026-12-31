import { DockSurface } from "./Dock";
import { DockPanel } from "./PanelGroups";
import { preference, remember } from "./NavigationStorage";
import { useState, useEffect, useRef, ReactNode } from "react";
import {
  X,
  LayoutGrid,
  List,
  Maximize2,
  ArchiveRestore,
  Undo2,
  FileImage,
  ArrowRight,
  ListRestart,
  Filter,
  BookMarked,
  FileSearch,
  History,
  Boxes,
  ArrowUpRight,
  FolderOpen,
  PenLine,
  GitBranch,
  Layers3,
  Download,
  RotateCcw,
  ChevronRight,
  ChevronLeft,
  Plus,
  Clock3,
  Play,
  Search,
  RefreshCcw,
  Check,
  Archive,
} from "lucide-react";
import { Project, Data, Item, api, states, labels } from "./model";
import { navigateSections } from "./Revision";
import "./desk.css";

type Props = {
  p: Project;
  d: Data;
  locked: boolean;
  open: (id: string) => void;
  apply: (x: Data) => void;
  refresh: () => Promise<Item[]>;
  onSubmit: () => Promise<void>;
  archived: boolean;
  dirty: boolean;
};
type SearchHit = Item & { field: string; snippet: string };
function previewURL(x: Item) {
  return (
    "/api/files/" +
    x.pid +
    "/" +
    x.v +
    "/" +
    (x.kind === "film" ? "poster.jpg" : "drawing.svg")
  );
}
function Match({ text, q }: { text: string; q: string }) {
  const value = q.trim();
  if (!value) return <>{text}</>;
  const start = text.toLowerCase().indexOf(value.toLowerCase());
  if (start < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, start)}
      <mark>{text.slice(start, start + value.length)}</mark>
      {text.slice(start + value.length)}
    </>
  );
}
function QuickLook({
  hit,
  available,
  peek,
  close,
  open,
}: {
  hit: Item;
  available: Item[];
  peek: (item: Item) => void;
  close: () => void;
  open: () => void;
}) {
  const el = useRef<HTMLDialogElement>(null);
  const [failed, fail] = useState(false);
  const index = available.findIndex((x) => x.pid === hit.pid && x.v === hit.v);
  const many = available.length > 1 && index >= 0;
  function cycle(step: number) {
    if (!many) return;
    fail(false);
    peek(available[(index + step + available.length) % available.length]);
  }
  useEffect(() => {
    const dialog = el.current!;
    const previous = dialog.ownerDocument.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (previous?.isConnected && "focus" in previous)
        (previous as HTMLElement).focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={el}
      className="desk-look"
      onKeyDown={(e) => {
        if (
          !many ||
          e.ctrlKey ||
          e.altKey ||
          e.metaKey ||
          e.shiftKey ||
          e.nativeEvent.isComposing ||
          e.target instanceof HTMLVideoElement
        )
          return;
        if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
          e.preventDefault();
          e.stopPropagation();
          cycle(e.key === "ArrowLeft" ? -1 : 1);
        }
      }}
      aria-label="预览项目"
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <section>
        <div className="desk-line">
          <h3 aria-live="polite">
            {hit.title} · R{hit.v}
          </h3>
          {many && (
            <div className="deskCycle">
              <button
                title="上一项 · ←"
                aria-label="上一项预览"
                onClick={() => cycle(-1)}
              >
                <ChevronLeft />
              </button>
              <small>
                {index + 1} / {available.length}
              </small>
              <button
                title="下一项 · →"
                aria-label="下一项预览"
                onClick={() => cycle(1)}
              >
                <ChevronRight />
              </button>
            </div>
          )}
          <button
            aria-label="关闭预览"
            title="关闭预览 (Esc)"
            onClick={close}
            autoFocus
          >
            <X />
          </button>
        </div>
        {failed ? (
          <p role="alert">
            无法读取当前版本的预览文件。请打开项目并核对生成记录。
          </p>
        ) : hit.kind === "film" ? (
          <video
            key={hit.pid + ":" + hit.v}
            src={"/api/files/" + hit.pid + "/" + hit.v + "/movie.mp4"}
            controls
            poster={previewURL(hit)}
            playsInline
            preload="metadata"
            aria-label="成片预览"
            onError={() => fail(true)}
          />
        ) : (
          <img
            key={hit.pid + ":" + hit.v}
            src={previewURL(hit)}
            alt={hit.title + "标称尺寸图"}
            onError={() => fail(true)}
          />
        )}
        <div className="desk-line">
          <small>
            {hit.kind === "film"
              ? "本版成片 · 本机预览"
              : "标称尺寸图 · 仅供核对"}
          </small>
          <button
            className="primary"
            onClick={() => {
              close();
              open();
            }}
          >
            打开项目 <ArrowUpRight />
          </button>
        </div>
      </section>
    </dialog>
  );
}

const sections = [
  ["项目索引", FileSearch],
  ["交付简报", BookMarked],
  ["版本与草稿", History],
  ["来源与引用", Layers3],
  ["业务时点", Clock3],
  ["任务队列", Boxes],
] as const;
const fmt = (a: any) => (typeof a === "string" ? a : JSON.stringify(a));
const q7 = [
  { ticket: "Q7", occurred: "09:20", known: "09:20", state: "待核实" },
  { ticket: "Q7", occurred: "09:21", known: "09:23", state: "办理成功" },
];
function download(data: any, name: string) {
  const a = document.createElement("a");
  a.download = name;
  a.href = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
  );
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function Block({
  name,
  children,
  extra,
}: {
  name: string;
  children: ReactNode;
  extra?: ReactNode;
}) {
  return (
    <DockPanel title={name}><div className="desk-block">
      <div className="desk-line">
        <h3>{name}</h3>
        {extra}
      </div>
      {children}
    </div></DockPanel>
  );
}
function Changes({ rows }: { rows: any[] }) {
  return (
    <div className="delta">
      {rows.length ? (
        rows.map((x) => (
          <div key={x.path}>
            <code>{x.path}</code>
            <span>{fmt(x.before)}</span>
            <ChevronRight />
            <b>{fmt(x.after)}</b>
          </div>
        ))
      ) : (
        <p>两个版本的内容相同。</p>
      )}
    </div>
  );
}
export default function Desk({
  p,
  d,
  locked,
  open,
  apply,
  refresh,
  onSubmit,
  archived,
  dirty,
}: Props) {
  const prefix = "desk/" + p.pid;
  const [page, setPage] = useState(0),
    [records, notes] = useState<any[]>([]),
    [hits, results] = useState<SearchHit[]>([]),
    [links, connect] = useState<any[]>([]),
    [jobs, queue] = useState<any[]>([]);
  const [grid, asGrid] = useState(
    () => preference("ft.desk.layout") !== "list",
  );
  const [quick, peek] = useState<Item>();
  const [broken, markBroken] = useState<Set<string>>(() => new Set());
  const [sort, orderBy] = useState(() => {
    const saved = preference("ft.desk.sort");
    return saved === "version" || saved === "name" ? saved : "source";
  });
  useEffect(() => {
    remember("ft.desk.layout", grid ? "grid" : "list");
    remember("ft.desk.sort", sort);
  }, [grid, sort]);
  const [undoArchive, setUndoArchive] = useState<boolean>();
  const searchBox = useRef<HTMLInputElement>(null);
  const [querying, setQuerying] = useState(true),
    [queryError, setQueryError] = useState(""),
    [attempt, retry] = useState(0);
  const [loadedJobs, setLoadedJobs] = useState(false);
  const [jobsError, setJobsError] = useState("");

  function clearSearch() {
    search("");
    pick("all");
    archive(false);
    searchBox.current?.focus();
  }
  const [brief, update] = useState({ audience: "", scope: "内部", goal: "" }),
    [query, search] = useState(""),
    [kind, pick] = useState("all"),
    [past, archive] = useState(false);
  const filtered = !!query || kind !== "all" || past;
  const [forkVersion, setForkVersion] = useState(Math.max(1, p.v - 1)),
    [left, from] = useState(Math.max(1, p.v - 1)),
    [right, to] = useState(p.v),
    [rows, diff] = useState<any[]>(),
    [name, title] = useState((p.data.title + " 副本").slice(0, 18)),
    [draft, draftName] = useState(""),
    [candidate, merge] = useState<any>(),
    [impact, estimate] = useState<any>();
  const [evidence, entry] = useState({
      source: "",
      category: "现场",
      rights: "待确认",
      object: "项目",
    }),
    [busy, wait] = useState(false),
    [msg, info] = useState(""),
    [error, fail] = useState("");
  const [events, edit] = useState(q7),
    [ticket, order] = useState("Q7"),
    [event_cut, when] = useState("09:21"),
    [knowledge_cut, known] = useState("09:22"),
    [asof, outcome] = useState<any>(),
    [marked, tick] = useState<string[]>([]),
    [sent, receipt] = useState<any[]>([]);
  const last = records.find((x) => x.type === "brief");
  const licenses = records.filter((x) => x.type === "evidence");
  const drafts = records.filter((x) => x.type === "draft");
  const rowOpts = p.history.map((h) => (
    <option key={h.v} value={h.v}>
      R{h.v} · {h.reason}
    </option>
  ));
  async function action(work: () => Promise<void>) {
    wait(true);
    setUndoArchive(undefined);
    info("");
    fail("");
    try {
      await work();
    } catch (e: any) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  async function sync(init = false) {
    const r = await api(prefix + "/records");
    notes(r);
    const b = r.find((x: any) => x.type === "brief");
    if (init && b)
      update({
        audience: b.data.audience,
        goal: b.data.goal,
        scope: b.data.scope,
      });
  }
  useEffect(() => {
    action(async () => {
      await sync(true);
      if (p.data.params) connect(await api(prefix + "/links"));
    });
  }, [prefix, p.v]);
  useEffect(() => {
    let valid = true;
    setQuerying(true);
    setQueryError("");
    const timer = setTimeout(() => {
      api(
        "desk/search?" +
          new URLSearchParams({ q: query, kind, archived: String(past) }),
      )
        .then((r) => {
          if (valid) results(r);
        })
        .catch((e) => {
          if (valid) setQueryError(e.message || "项目索引暂时不可用");
        })
        .finally(() => {
          if (valid) setQuerying(false);
        });
    }, 100);
    return () => {
      valid = false;
      clearTimeout(timer);
    };
  }, [query, kind, past, archived, attempt]);
  useEffect(() => {
    if (page !== 5 && page !== 0) return;
    let valid = true;
    function poll() {
      api("desk/jobs")
        .then((list) => {
          if (!valid) return;
          queue(list);
          setJobsError("");
          setLoadedJobs(true);
          const keys = new Set(list.map((x: any) => x.pid + ":" + x.v));
          tick((prev) =>
            prev.every((k) => keys.has(k))
              ? prev
              : prev.filter((k) => keys.has(k)),
          );
        })
        .catch((e) => {
          if (valid) setJobsError(e.message || "未能读取本机任务");
        });
    }
    poll();
    const timer = page === 5 ? setInterval(poll, 2400) : undefined;
    return () => {
      valid = false;
      clearInterval(timer);
    };
  }, [page, attempt, p.status]);
  useEffect(() => {
    merge(undefined);
    estimate(undefined);
  }, [d]);
  useEffect(() => {
    outcome(undefined);
  }, [ticket, event_cut, knowledge_cut, events]);
  const off = busy || locked;
  const go = (id: string) => open(id);
  function moveArchive(next: boolean, undo = false) {
    action(async () => {
      await api(prefix + "/archive", "PUT", { v: p.v, archived: next });
      archive(next);
      setUndoArchive(undo ? undefined : !next);
      info(
        (undo ? "已撤销，" : "") +
          "「" +
          p.data.title +
          "」" +
          (next ? "已移到归档" : "已恢复到项目库"),
      );
      try {
        await refresh();
      } catch {
        fail("分组已更新，但侧栏未能同步。请刷新项目列表。");
      }
    });
  }
  const jobStates = new Map(
    jobs.map((j) => [j.pid + ":" + j.v, j.status || "draft"]),
  );
  const ordered =
    sort === "name"
      ? [...hits].sort((a, b) =>
          a.title.localeCompare(b.title, "zh-CN", { numeric: true }),
        )
      : sort === "version"
        ? [...hits].sort((a, b) => b.v - a.v)
        : hits;
  const available = Array.from(
    new Map(
      ordered
        .filter((x) => {
          const id = x.pid + ":" + x.v;
          return (
            (jobStates.get(id) ??
              (x.pid === p.pid && x.v === p.v ? p.status : undefined)) ===
              "ready" && !broken.has(id)
          );
        })
        .map((x) => [x.pid + ":" + x.v, x]),
    ).values(),
  );
  function moveHit(e: React.KeyboardEvent<HTMLButtonElement>, index: number) {
    if (
      e.ctrlKey ||
      e.metaKey ||
      e.shiftKey ||
      e.altKey ||
      e.nativeEvent.isComposing
    )
      return;
    if (e.key === " ") {
      e.preventDefault();
      e.stopPropagation();
      if (!e.repeat && available.includes(ordered[index])) peek(ordered[index]);
      return;
    }
    const list = e.currentTarget.closest(".desk-results");
    if (!list) return;
    const columns = grid
      ? getComputedStyle(list).gridTemplateColumns.split(" ").length
      : 1;
    const step = (
      {
        ArrowLeft: -1,
        ArrowRight: 1,
        ArrowUp: -columns,
        ArrowDown: columns,
        Home: -index,
        End: hits.length - index - 1,
      } as Record<string, number>
    )[e.key];
    if (step === undefined && e.key !== "Escape") return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "Escape" || (e.key === "ArrowUp" && index < columns))
      searchBox.current?.focus();
    else
      list
        .querySelectorAll<HTMLButtonElement>(".desk-hit")
        [index + step]?.focus();
  }
  const back = (data: Data) => {
    if (!dirty || confirm("用候选内容替换未保存草稿？已保存的版本不受影响。"))
      apply(data);
  };
  function runEvent(create: boolean) {
    action(async () => {
      const a = await api("desk/events", "POST", {
        ticket,
        event_cut,
        knowledge_cut,
        events,
        create,
      });
      outcome(a);
      if (create) go(a.pid);
    });
  }
  return (
    <DockSurface name="workspace" title="项目台面板" scope={"desk." + p.data.kind} groupClass="desk6 desk-body">
    <div className="desk6">
      <nav aria-label="项目台功能" onKeyDown={navigateSections}>
        {sections.map(([t, I], i) => (
          <button
            key={t}
            aria-pressed={i === page}
            onClick={() => {
              setPage(i);
              info("");
              fail("");
            }}
          >
            <I />
            {t}
          </button>
        ))}
      </nav>
      <div
        className="desk-body"
        role="region"
        aria-label={sections[page][0]}
        key={page}
      >
        <div className="desk-line">
          <div>
            <h2>{sections[page][0]}</h2>
          </div>
          <div className="desk-current">
            <FolderOpen aria-hidden="true" />
            <span>{p.data.title}</span>
            <small>R{p.v}</small>
            {dirty && <small>有草稿</small>}
          </div>
        </div>
        {error && (
          <div className="warning" role="alert">
            {error}
          </div>
        )}
        {msg && (
          <div className="desk-result" role="status">
            {msg}
            {page === 0 && undoArchive !== undefined && (
              <button
                disabled={off || dirty}
                onClick={() => moveArchive(undoArchive, true)}
              >
                <Undo2 />
                {undoArchive ? "撤销恢复" : "撤销归档"}
              </button>
            )}
          </div>
        )}
        {page === 0 && (
          <>
            <DockPanel title="查找项目"><div
              className="desk-tools desk-search"
              role="search"
              aria-label="查找项目"
            >
              <div className="desk-keywords">
                <Search aria-hidden="true" />
                <input
                  ref={searchBox}
                  aria-label="搜索版本"
                  maxLength={100}
                  placeholder="查找项目名称、原文、来源或旁白"
                  type="search"
                  value={query}
                  onChange={(e) => search(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.nativeEvent.isComposing) return;
                    if (e.key === "Escape" && query) {
                      e.preventDefault();
                      e.stopPropagation();
                      search("");
                    }
                    if (
                      e.key === "ArrowDown" &&
                      hits.length &&
                      !querying &&
                      !queryError
                    ) {
                      e.preventDefault();
                      e.stopPropagation();
                      e.currentTarget
                        .closest(".desk-body")
                        ?.querySelector<HTMLButtonElement>(
                          ".desk-results .desk-hit",
                        )
                        ?.focus();
                    }
                  }}
                />
                {query && (
                  <button
                    title="清空搜索"
                    aria-label="清空搜索"
                    onClick={() => {
                      search("");
                      searchBox.current?.focus();
                    }}
                  >
                    <X />
                  </button>
                )}
              </div>
              <select
                aria-label="类型筛选"
                value={kind}
                onChange={(e) => pick(e.target.value)}
              >
                <option value="all">全部类型</option>
                <option value="cad">工业资产</option>
                <option value="film">技术视频</option>
              </select>
              <button aria-pressed={past} onClick={() => archive(!past)}>
                <Archive />
                {past ? "已归档" : "查看归档"}
              </button>
            </div>
            <div className="desk-listhead">
              <span role="status">
                {querying
                  ? "正在查找项目…"
                  : queryError
                    ? "未能加载项目"
                    : (past ? "已归档" : "项目库") +
                      " · " +
                      (hits.length === 150 ? "前 150" : hits.length) +
                      (query.trim() ? " 条匹配" : " 个项目")}
              </span>
              {filtered && (
                <button onClick={clearSearch}>
                  <ListRestart />
                  重置筛选
                </button>
              )}
              <button
                className="desk-reload"
                title="刷新项目列表与预览"
                aria-label="刷新项目列表与预览"
                disabled={busy || querying}
                onClick={() => {
                  markBroken(new Set());
                  retry((t) => t + 1);
                  action(async () => {
                    await refresh();
                  });
                }}
              >
                <RefreshCcw className={querying ? "spin" : undefined} />
              </button>
              <select
                value={sort}
                onChange={(e) => orderBy(e.target.value)}
                aria-label="项目排序"
              >
                <option value="source">默认排序</option>
                <option value="name">名称升序</option>
                <option value="version">版本降序</option>
              </select>
              <div
                className="desk-view-switch"
                role="group"
                aria-label="浏览方式"
              >
                <button
                  aria-pressed={grid}
                  title="缩略图视图"
                  aria-label="缩略图视图"
                  onClick={() => asGrid(true)}
                >
                  <LayoutGrid />
                </button>
                <button
                  aria-pressed={!grid}
                  title="列表视图"
                  aria-label="列表视图"
                  onClick={() => asGrid(false)}
                >
                  <List />
                </button>
              </div>
            </div>
            {jobsError && (
              <p className="desk-pending" role="status">
                暂时无法获取生成状态{" "}
                <button onClick={() => retry((t) => t + 1)}>重试</button>
              </p>
            )}
            {quick && (
              <QuickLook
                hit={quick}
                available={available}
                peek={peek}
                close={() => peek(undefined)}
                open={() => go(quick.pid)}
              />
            )}
            <div
              data-query={!!query.trim()}
              className={
                "desk-results" +
                (grid && hits.length && !queryError ? " desk-gallery" : "")
              }
              aria-busy={querying}
            >
              {queryError ? (
                <div className="desk-empty" role="alert">
                  <FileSearch />
                  <b>无法读取项目索引</b>
                  <p>{queryError}</p>
                  <button onClick={() => retry((x) => x + 1)}>
                    <RefreshCcw />
                    重试
                  </button>
                </div>
              ) : !querying && !hits.length ? (
                <div className="desk-empty">
                  <FileSearch />
                  <b>
                    {query || kind !== "all"
                      ? "没有找到匹配项"
                      : past
                        ? "还没有归档项目"
                        : "项目库为空"}
                  </b>
                  <p>
                    {query || kind !== "all"
                      ? "试试其他关键词，或重置筛选条件。"
                      : past
                        ? "归档后可从这里恢复工程和历史版本。"
                        : "创建项目后，即可检索版本、来源和旁白。"}
                  </p>
                </div>
              ) : (
                ordered.map((x, i) => {
                  const id = x.pid + ":" + x.v;
                  const state =
                    jobStates.get(id) ??
                    (x.pid === p.pid && x.v === p.v ? p.status : undefined);
                  const ready = state === "ready" && !broken.has(id);
                  const media = x.kind === "film";
                  const caption = broken.has(id)
                    ? "预览不可用"
                    : state
                      ? states[state] || "状态未知"
                      : jobsError
                        ? "状态未知"
                        : loadedJobs
                          ? "请刷新项目"
                          : "读取状态…";
                  return (
                    <div className="desk-tile" key={id + x.field}>
                      <button
                        className="desk-hit"
                        aria-keyshortcuts={ready ? "Space" : undefined}
                        title={ready ? "空格预览 · 回车打开项目" : undefined}
                        disabled={querying}
                        aria-current={x.pid === p.pid ? "true" : undefined}
                        onKeyDown={(e) => moveHit(e, i)}
                        onClick={() => go(x.pid)}
                      >
                        {grid ? (
                          <span className="desk-thumb" aria-hidden="true">
                            {ready ? (
                              <img
                                loading="lazy"
                                decoding="async"
                                src={previewURL(x)}
                                alt=""
                                onError={() =>
                                  markBroken((b) => new Set(b).add(id))
                                }
                              />
                            ) : (
                              <span className="desk-noimg">
                                <FileImage />
                                {caption}
                              </span>
                            )}
                          </span>
                        ) : media ? (
                          <Play />
                        ) : (
                          <Boxes />
                        )}
                        <span className="desk-name">
                          <Match text={x.title} q={query} />
                          <small>R{x.v}</small>
                        </span>
                        <small className="desk-kind">
                          {media ? "技术视频" : "工业资产"}
                        </small>
                        <span className="desk-hitnote">
                          {query.trim() ? (
                            <>
                              {x.field} · <Match text={x.snippet} q={query} />
                            </>
                          ) : x.pid === p.pid ? (
                            "当前项目"
                          ) : past ? (
                            "已归档"
                          ) : (
                            caption
                          )}
                        </span>
                        <ArrowUpRight />
                      </button>
                      {ready && (
                        <button
                          className="desk-zoom"
                          title={"预览" + x.title + " · 空格"}
                          aria-label={"预览" + x.title + " R" + x.v}
                          disabled={querying}
                          onClick={() => peek(x)}
                        >
                          <Maximize2 />
                        </button>
                      )}
                    </div>
                  );
                })
              )}
            </div></DockPanel>
            <Block
              name="当前项目"
              extra={
                <button
                  disabled={off || dirty}
                  onClick={() => moveArchive(!archived)}
                >
                  {archived ? <ArchiveRestore /> : <Archive />}
                  {archived ? "恢复到项目库" : "归档当前项目"}
                </button>
              }
            >
              <p>
                归档只调整分组，保留工程和历史。派生时会复制该版实际引用的素材，并保留来源记录。
              </p>
              {dirty && (
                <p className="warning">请先保存当前草稿，再归档或派生副本。</p>
              )}
              <div className="desk-tools desk-inputs">
                <label>
                  分支版本
                  <select
                    aria-label="分支版本"
                    value={forkVersion}
                    onChange={(e) => setForkVersion(+e.target.value)}
                  >
                    {rowOpts}
                  </select>
                </label>
                <label>
                  副本名称
                  <input
                    maxLength={18}
                    value={name}
                    aria-label="副本名称"
                    onChange={(e) => title(e.target.value)}
                  />
                </label>
                <button
                  className="primary"
                  disabled={off || dirty || !name.trim()}
                  onClick={() =>
                    action(async () =>
                      go(
                        (
                          await api(prefix + "/fork", "POST", {
                            v: forkVersion,
                            title: name,
                          })
                        ).pid,
                      ),
                    )
                  }
                >
                  <GitBranch />
                  派生副本
                </button>
              </div>
              {records
                .filter((x) => x.type === "parent")
                .map((x) => (
                  <p key={x.id}>
                    源项目 {x.data.pid.slice(0, 8)} · R{x.data.version}
                  </p>
                ))}
            </Block>
          </>
        )}
        {page === 1 && (
          <Block
            name="定义接收人和交付标准"
            extra={
              last && (
                <small>
                  {last.outdated ? "内容已改，需复核" : "适用本版"} · R{last.v}
                </small>
              )
            }
          >
            <fieldset disabled={off}>
              <label>
                接收人或受众
                <input
                  maxLength={220}
                  placeholder="例如设备检修培训班"
                  value={brief.audience}
                  onChange={(e) =>
                    update({ ...brief, audience: e.target.value })
                  }
                />
              </label>
              <label>
                验收时应能回答的问题
                <textarea
                  rows={3}
                  maxLength={220}
                  placeholder="例如，指出每个孔的位置并说明公差依据。"
                  value={brief.goal}
                  onChange={(e) => update({ ...brief, goal: e.target.value })}
                />
              </label>
              <div className="desk-tools">
                <select
                  aria-label="交付范围"
                  value={brief.scope}
                  onChange={(e) => update({ ...brief, scope: e.target.value })}
                >
                  {["内部", "脱敏交付", "待授权"].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
                <button
                  className="primary"
                  disabled={
                    dirty || !brief.goal.trim() || !brief.audience.trim()
                  }
                  onClick={() =>
                    action(async () => {
                      await api(prefix + "/brief", "PUT", {
                        base: p.v,
                        ...brief,
                      });
                      await sync();
                      info("已记录 R" + p.v + " 简报");
                    })
                  }
                >
                  保存简报
                </button>
              </div>
            </fieldset>
            <p>范围记录仅用于复核。保存简报不代表已授权外发。</p>
            {records
              .filter((x) => x.type === "brief")
              .map((x) => (
                <div className="desk-record" key={x.id}>
                  <b>
                    R{x.v} · {x.data.audience} · {x.data.scope}
                  </b>
                  <p>{x.data.goal}</p>
                </div>
              ))}
          </Block>
        )}
        {page === 2 && (
          <>
            <Block
              name="修改影响"
              extra={
                <button
                  disabled={busy}
                  onClick={() =>
                    action(async () =>
                      estimate(
                        await api(prefix + "/" + p.v + "/impact", "POST", d),
                      ),
                    )
                  }
                >
                  预估本次修改
                </button>
              }
            >
              {impact ? (
                <>
                  <Changes rows={impact.changes} />
                  <div className="desk-tools">
                    {impact.shots.map((x: any) => (
                      <span key={x.id}>
                        {x.id} ·{" "}
                        {x.reuse ? "可复用" : x.sound ? "音画及时长" : "画面"}
                      </span>
                    ))}
                    {impact.geometry && <span>需重新生成几何</span>}
                  </div>
                  {impact.flags.map((x: string) => (
                    <p key={x}>{x}</p>
                  ))}
                </>
              ) : (
                <p>
                  对照当前草稿和已存版。只预测影响，不提交渲染。实际复用结果见检查页。
                </p>
              )}
            </Block>
            <Block name="草稿架">
              <div className="desk-tools">
                <input
                  aria-label="草稿名称"
                  maxLength={80}
                  value={draft}
                  onChange={(e) => draftName(e.target.value)}
                  placeholder="给当前输入命名，关闭页面后仍可找回"
                />
                <button
                  className="primary"
                  disabled={off || !draft.trim()}
                  onClick={() =>
                    action(async () => {
                      await api(prefix + "/drafts", "POST", {
                        base: p.v,
                        name: draft,
                        data: d,
                      });
                      await sync();
                      info("已暂存，正式版不变");
                      draftName("");
                    })
                  }
                >
                  暂存草稿
                </button>
              </div>
              {!drafts.length && !busy && !error && (
                <p>暂无暂存草稿。暂存后可随时预览合并结果。</p>
              )}
              {drafts.map((r) => (
                <div key={r.id} className="desk-line desk-record">
                  <div>
                    <b>{r.data.name}</b>
                    <p>
                      基于 R{r.v}　{r.stamp} UTC
                    </p>
                  </div>
                  <button
                    disabled={off}
                    onClick={() =>
                      action(async () => {
                        const m = await api(prefix + "/merge", "POST", {
                          draft: r.id,
                        });
                        merge({ ...m, id: r.id });
                      })
                    }
                  >
                    合并预览
                  </button>
                </div>
              ))}
              {candidate && (
                <div className="desk-block">
                  <h3>
                    草稿 #{candidate.id}　→　R{candidate.head}
                  </h3>
                  {candidate.head !== p.v ? (
                    <p className="warning">
                      另一个窗口已保存新版本，请先暂存当前更改再重新打开项目。
                    </p>
                  ) : candidate.conflicts.length ? (
                    <>
                      <p className="warning">
                        同一字段有冲突。已保留两份内容，请手动确认。
                      </p>
                      {candidate.conflicts.map((x: any) => (
                        <div key={x.path}>
                          {x.path}　草稿 {fmt(x.local)}　当前 {fmt(x.latest)}
                        </div>
                      ))}
                    </>
                  ) : (
                    <>
                      <Changes rows={candidate.changes} />
                      <button
                        className="primary"
                        disabled={off}
                        onClick={() => back(candidate.candidate)}
                      >
                        填入工作区
                      </button>
                    </>
                  )}
                </div>
              )}
            </Block>
            <Block name="已存版本对照">
              <div className="desk-tools">
                <select
                  aria-label="对比左版"
                  value={left}
                  onChange={(e) => {
                    from(+e.target.value);
                    diff(undefined);
                  }}
                >
                  {rowOpts}
                </select>
                <ArrowRight aria-hidden="true" />
                <select
                  aria-label="对比右版"
                  value={right}
                  onChange={(e) => {
                    to(+e.target.value);
                    diff(undefined);
                  }}
                >
                  {rowOpts}
                </select>
                <button
                  onClick={() =>
                    action(async () =>
                      diff(
                        await api(
                          prefix + "/diff?left=" + left + "&right=" + right,
                        ),
                      ),
                    )
                  }
                >
                  比较版本
                </button>
              </div>
              {rows && <Changes rows={rows} />}
            </Block>
          </>
        )}
        {page === 3 && (
          <>
            <Block
              name="资料出处与使用范围"
              extra={
                <button
                  disabled={!licenses.length}
                  onClick={() => download(licenses, "evidence.json")}
                >
                  <Download />
                  下载登记表
                </button>
              }
            >
              {dirty && (
                <p className="warning">保存草稿后可为当前版本登记来源。</p>
              )}
              <fieldset disabled={off || dirty}>
                <div className="desk-tools desk-inputs">
                  {(
                    [
                      [
                        "object",
                        [
                          "项目",
                          ...(p.data.params
                            ? Object.keys(p.data.params).filter(
                                (k) => labels[k],
                              )
                            : p.data.shots.map((s) => s.id)),
                        ],
                      ],
                      ["category", ["现场", "厂商", "同类参考", "教学假设"]],
                      ["rights", ["仅内部", "待确认", "允许展示"]],
                    ] as const
                  ).map(([k, values]) => (
                    <label key={k}>
                      {
                        {
                          object: "关联对象",
                          category: "来源类别",
                          rights: "许可范围",
                        }[k]
                      }
                      <select
                        aria-label={
                          {
                            object: "关联对象",
                            category: "来源类别",
                            rights: "许可范围",
                          }[k]
                        }
                        value={evidence[k]}
                        onChange={(e) =>
                          entry({ ...evidence, [k]: e.target.value })
                        }
                      >
                        {values.map((v) => (
                          <option key={v} value={v}>
                            {labels[v] || v}
                          </option>
                        ))}
                      </select>
                    </label>
                  ))}
                </div>
                <div className="desk-tools desk-inputs">
                  <label>
                    出处说明
                    <input
                      aria-label="出处说明"
                      value={evidence.source}
                      maxLength={220}
                      placeholder="文件名、页码、图号或时间码"
                      onChange={(e) =>
                        entry({ ...evidence, source: e.target.value })
                      }
                    />
                  </label>
                  <button
                    className="primary"
                    disabled={!evidence.source.trim()}
                    onClick={() =>
                      action(async () => {
                        await api(prefix + "/evidence", "POST", {
                          ...evidence,
                          v: p.v,
                        });
                        await sync();
                        entry({ ...evidence, source: "" });
                        info("已登记来源");
                      })
                    }
                  >
                    登记来源
                  </button>
                </div>
              </fieldset>
              <p>
                同类参考不能证明现场结构。使用许可为人工登记，请独立核实授权。
              </p>
              {licenses.map((r) => (
                <div className="desk-record" key={r.id}>
                  <b>
                    R{r.v} · {labels[r.data.object] || r.data.object} ·{" "}
                    {r.data.category} · {r.data.rights}
                  </b>
                  <p>
                    {r.data.source}
                    {r.outdated ? "　旧版资料，待复核" : ""}
                  </p>
                </div>
              ))}
            </Block>
            {p.data.params && (
              <Block name="使用此零件的讲解">
                <p>
                  按当前工作区内的 STEP 来源短码匹配。旧图不会随新模型自动更新。
                </p>
                {!links.length && !busy && !error && (
                  <p>当前工作区内没有匹配的引用。</p>
                )}
                {links.map((x) => (
                  <button
                    className="desk-record"
                    key={x.pid + x.shot}
                    onClick={() => go(x.pid)}
                  >
                    {x.title} · {x.shot} · 采用 R{x.used} · {x.status}
                    <ArrowUpRight />
                  </button>
                ))}
                {!links.length && <p>暂未查到讲解引用。</p>}
              </Block>
            )}
          </>
        )}
        {page === 4 && (
          <Block name="业务时点演练" extra={<small>合成示例 · 当天</small>}>
            <p>
              同一单据只有在业务已发生且当时已获知时，才能进入讲解。输入仅用于本次推演。
            </p>
            <div className="desk-tools">
              <label>
                查询单号
                <input value={ticket} onChange={(e) => order(e.target.value)} />
              </label>
              <label>
                事件截至
                <input
                  type="time"
                  value={event_cut}
                  onChange={(e) => when(e.target.value)}
                />
              </label>
              <label>
                已知截至
                <input
                  type="time"
                  value={knowledge_cut}
                  onChange={(e) => known(e.target.value)}
                />
              </label>
            </div>
            {events.map((x, i) => (
              <div
                key={i}
                className="desk-tools desk-events"
                role="group"
                aria-label={"事件 " + (i + 1)}
              >
                {(["ticket", "occurred", "known", "state"] as const).map(
                  (k, n) => (
                    <label key={k}>
                      {["单号", "发生", "获知", "结果"][n]}
                      <input
                        type={n === 1 || n === 2 ? "time" : "text"}
                        value={x[k]}
                        maxLength={36}
                        onChange={(e) =>
                          edit(
                            events.map((r, j) =>
                              i === j ? { ...r, [k]: e.target.value } : r,
                            ),
                          )
                        }
                      />
                    </label>
                  ),
                )}
                <button
                  title={"移除事件 " + (i + 1)}
                  disabled={events.length === 1}
                  onClick={() => edit(events.filter((_, j) => i !== j))}
                >
                  移除
                </button>
              </div>
            ))}
            <div className="desk-tools">
              <button
                disabled={events.length >= 100}
                onClick={() =>
                  edit([
                    ...events,
                    {
                      ticket,
                      occurred: event_cut,
                      known: knowledge_cut,
                      state: "",
                    },
                  ])
                }
              >
                <Plus />
                新增事件
              </button>
              <button
                className="primary"
                disabled={busy}
                onClick={() => runEvent(false)}
              >
                按时点推演
              </button>
            </div>
            {asof && (
              <div className="desk-result">
                可用结论　{asof.state}　·　{asof.events.length} 条依据{" "}
                <button
                  disabled={off || dirty || !asof.events.length}
                  onClick={() => runEvent(true)}
                >
                  创建讲解
                  <ArrowUpRight />
                </button>
              </div>
            )}
          </Block>
        )}
        {page === 5 && (
          <Block
            name="本机渲染队列"
            extra={<small>单线程队列 · 自动刷新</small>}
          >
            <div className="desk-tools">
              <button
                className="primary"
                disabled={off || !marked.length || dirty || !!jobsError}
                onClick={() =>
                  action(async () => {
                    const jobs = marked.map((x) => {
                      const [pid, v] = x.split(":");
                      return { pid, v: Number(v) };
                    });
                    receipt(await api("desk/jobs", "POST", { jobs }));
                    tick([]);
                    if (jobs.some((x) => x.pid === p.pid && x.v === p.v))
                      await onSubmit();
                    queue(await api("desk/jobs"));
                  })
                }
              >
                提交已选 {marked.length} / 12
              </button>
              {!!marked.length && (
                <button disabled={busy} onClick={() => tick([])}>
                  清空选择
                </button>
              )}
              <p>
                {dirty
                  ? "请先保存当前草稿，再提交任务。"
                  : "仅提交正式保存的当前版本。已完成任务沿用原件。"}
              </p>
            </div>
            {sent.length > 0 && (
              <div className="desk-result">
                本次新提交 {sent.filter((x) => x.submitted).length} 项，过期{" "}
                {sent.filter((x) => x.status === "stale").length} 项，其余沿用。
              </div>
            )}
            {jobsError ? (
              <p className="warning" role="alert">
                {jobsError}，正在自动重试。
              </p>
            ) : (
              !jobs.length && (
                <p role="status">
                  {loadedJobs
                    ? "暂无可提交的版本，请先保存项目。"
                    : "正在读取本机任务…"}
                </p>
              )
            )}
            {jobs.map((x) => {
              const key = x.pid + ":" + x.v;
              return (
                <label className="desk-job" key={key}>
                  <input
                    type="checkbox"
                    checked={marked.includes(key)}
                    disabled={
                      off || (!marked.includes(key) && marked.length >= 12)
                    }
                    onChange={(e) =>
                      tick(
                        e.target.checked
                          ? [...marked, key]
                          : marked.filter((id) => id !== key),
                      )
                    }
                  />
                  <b>
                    {x.title}　R{x.v}
                  </b>
                  <span data-state={x.status || "draft"}>
                    {states[x.status || "draft"]}
                  </span>
                  {x.error && <small>{x.error}</small>}
                </label>
              );
            })}
          </Block>
        )}
      </div>
    </div>
    </DockSurface>
  );
}
