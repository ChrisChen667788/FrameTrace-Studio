import { DockSurface } from "./Dock";
import { DockPanel } from "./PanelGroups";
import {
  forgetSession,
  preference,
  remember,
  requestedRun,
  targetRun,
} from "./NavigationStorage";
import Timeline8 from "./Timeline8";
import Measure8 from "./Measure8";
import Folder8 from "./Folder8";
import { rankedMatches } from "./ToolSearch";
import { Audience, downloadChecked } from "./Revision";
import Capture from "./Capture";
import Viewport from "./Viewer";
import React, { useState, useEffect, useRef } from "react";
import { api, Project, fileURL } from "./model";
import {
  ListFilter,
  Crosshair,
  X,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Settings2,
  FileSearch,
  Search,
  ScanLine,
  ChevronRight,
  History,
  RotateCcw,
  ArrowUpRight,
  FolderOutput,
  Play,
  FileDown,
  ArrowRight,
  AlertTriangle,
  Box,
  BookOpen,
  Clapperboard,
  Camera,
  Layers3,
  ArrowLeft,
  Check,
  SquareStack,
  Plus,
  Trash2,
  Braces,
  Table2,
  RefreshCcw,
  FileText,
  ChevronDown,
} from "lucide-react";
import {
  confirmation,
  freshInputs,
  encodeDraft,
  decodeDraft,
  mayCache,
  storeDraft,
} from "./WorkshopDraft";
import "./workshop.css";
type Field = {
  key: string;
  label: string;
  type: string;
  default: any;
  help?: string;
  options?: any[];
  required?: boolean;
  requiredWhenVisible?: boolean;
  min?: number;
  max?: number;
  step?: number;
  accept?: string;
  from_op?: string;
  from_key?: string;
  hiddenWhen?: { key: string; value: string };
  visibleWhen?: { key: string; value: string | string[] };
};
type Tool = {
  id: string;
  title: string;
  kind: string;
  version: string;
  hint: string;
  fields: Field[];
};
type Dict = Record<string, any>;
type Props = {
  p: Project;
  locked: boolean;
  dirty: boolean;
  open: (id: string) => void;
  apply: (x: Dict) => void;
  resume: (x: Dict) => void;
};
const group = (id: string) => {
  if (!id.startsWith("n")) return +id[1];
  const n = Number(id.substring(1));
  return n <= 16
    ? 6
    : n <= 28
      ? 1
      : n <= 44
        ? 2
        : n <= 52
          ? 4
          : n <= 56
            ? 3
            : n <= 72
              ? 4
              : n <= 76
                ? 3
                : 5;
};
const groups = [
  "",
  "资料与知识",
  "工业资产",
  "摄影与视效",
  "剪辑与声音",
  "协作与发行",
  "修订与迁移",
];
const icons = [
  Layers3,
  BookOpen,
  Box,
  Camera,
  Clapperboard,
  SquareStack,
  Layers3,
];
const value = (v: any) =>
  typeof v === "object" ? JSON.stringify(v) : String(v ?? "");
const pretty = (x: any) => JSON.stringify(x, null, 2);
const size = (n: number) =>
  n >= 1048576
    ? (n / 1048576).toFixed(1) + " MB"
    : Math.max(1, Math.round(n / 1024)) + " KB";
const base = (p: Project) => "studio/" + p.pid + "/" + p.v;
function Grid({
  f,
  x,
  onChange,
}: {
  f: Field;
  x: any;
  onChange: (v: any) => void;
}) {
  const [raw, mode] = useState(false);
  const parsed = () => {
    try {
      return typeof x === "string" ? JSON.parse(x) : x;
    } catch {
      return null;
    }
  };
  const lst = parsed();
  const can =
    Array.isArray(lst) &&
    lst.length > 0 &&
    lst.length <= 100 &&
    lst.every(
      (a) =>
        a &&
        typeof a === "object" &&
        !Array.isArray(a) &&
        Object.values(a).every((v) => typeof v !== "object"),
    );
  const put = (i: number, k: string, v: any) =>
    onChange(lst.map((r: Dict, j: number) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <div className="wsgrid">
      <div className="wsline">
        <b>{f.label}</b>
        {can && (
          <button type="button" onClick={() => mode(!raw)}>
            {raw ? <Table2 /> : <Braces />}
            {raw ? "表格" : "源码"}
          </button>
        )}
      </div>
      {raw || !can ? (
        <textarea
          aria-label={f.label}
          spellCheck={false}
          rows={7}
          value={typeof x === "string" ? x : pretty(x)}
          onChange={(e) => onChange(e.target.value)}
        />
      ) : (
        <>
          {lst.map((row: Dict, i: number) => (
            <div className="wsentry" key={i}>
              <div className="wsline">
                <small>#{String(i + 1).padStart(2, "0")}</small>
                <button
                  type="button"
                  aria-label={"删除第" + (i + 1) + "行"}
                  disabled={lst.length === 1}
                  onClick={() =>
                    onChange(lst.filter((_: any, j: number) => j !== i))
                  }
                >
                  <Trash2 />
                </button>
              </div>
              {Object.entries(row).map(([k, v]) => (
                <label key={k}>
                  <span>{k}</span>
                  {typeof v === "boolean" ? (
                    <input
                      type="checkbox"
                      checked={v}
                      onChange={(e) => put(i, k, e.target.checked)}
                    />
                  ) : (
                    <input
                      type={typeof v === "number" ? "number" : "text"}
                      step="any"
                      value={v as string}
                      onChange={(e) =>
                        put(
                          i,
                          k,
                          typeof v === "number"
                            ? Number(e.target.value)
                            : e.target.value,
                        )
                      }
                    />
                  )}
                </label>
              ))}
            </div>
          ))}
          <button
            type="button"
            onClick={() => onChange([...lst, { ...lst.at(-1) }])}
          >
            <Plus />
            复制末行
          </button>
        </>
      )}
    </div>
  );
}
function Editor({ f, x, set }: { f: Field; x: any; set: (v: any) => void }) {
  if (f.type === "json") return <Grid f={f} x={x} onChange={set} />;
  if (f.type === "bool")
    return (
      <label className="wscheck">
        <input
          type="checkbox"
          checked={!!x}
          onChange={(e) => set(e.target.checked)}
        />
        <span>
          {f.label}
          {confirmation(f) && <small className="wsConfirm">本次确认</small>}
        </span>
      </label>
    );
  return (
    <label className="wsfield">
      <span>
        {f.label}
        {f.type === "file" && (f.required || f.requiredWhenVisible) && (
          <small className="wsRequired">必选</small>
        )}
      </span>
      {f.type === "file" ? (
        <>
          <input
            type="file"
            accept={f.accept}
            onChange={(e) => set(e.target.files?.[0] || null)}
          />
          {x instanceof File && (
            <small>
              {x.name} · {size(x.size)}
            </small>
          )}
        </>
      ) : f.type === "textarea" ? (
        <textarea
          rows={4}
          value={x ?? ""}
          onChange={(e) => set(e.target.value)}
        />
      ) : f.type === "select" ? (
        <select
          value={String(x)}
          onChange={(e) =>
            set(f.options?.find((v) => String(v) === e.target.value))
          }
        >
          {f.options?.map((v) => (
            <option key={v}>{String(v)}</option>
          ))}
        </select>
      ) : (
        <input
          type={f.type === "number" ? "number" : "text"}
          min={f.min}
          max={f.max}
          step={f.step || "any"}
          value={x ?? ""}
          onChange={(e) => set(e.target.value)}
        />
      )}
      {f.help && <small>{f.help}</small>}
    </label>
  );
}
function Output({
  p,
  run,
  restore,
  choose,
  apply,
  open,
  resume,
  locked,
}: Props & { run: Dict; restore: () => void; choose: (k: string) => void }) {
  const r = run.result;
  const rows: any[] = r.rows ?? [];
  const names: string[] = Object.keys(rows[0] || {});
  const [filter, searchRows] = useState("");
  const [sort, order] = useState<{ column: string; down: boolean }>();
  const [page, goPage] = useState(0);
  const needle = filter.toLocaleLowerCase().trim();
  const matches = React.useMemo(() => {
    const data = needle
      ? rows.filter((row) =>
          names.some((k) => value(row[k]).toLocaleLowerCase().includes(needle)),
        )
      : rows;
    if (!sort) return data;
    const collator = new Intl.Collator("zh-CN", { numeric: true });
    return [...data].sort((a, b) => {
      const left = a[sort.column],
        right = b[sort.column];
      const comparison =
        typeof left === "number" && typeof right === "number"
          ? left - right
          : collator.compare(value(left), value(right));
      return (sort.down ? -1 : 1) * comparison;
    });
  }, [rows, needle, sort]);
  const visibleRows = matches.slice(page * 200, (page + 1) * 200);
  const table = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (table.current) table.current.scrollTop = 0;
  }, [page, needle, sort]);
  const internal = run.op === "v301" && r.data?.internal_only === true;
  const items: any[] = run.files || [];
  const src = (name: string) =>
    "/api/" + base(p) + "/runs/" + run.rid + "/" + encodeURIComponent(name);
  const media = items.filter((f) =>
    /\.(png|jpe?g|svg|webp|wav|mp3|mp4|webm|glb)$/i.test(f.name),
  );
  const [n, view] = useState(0);
  const current = media[n]?.name;
  const [audience, target] = useState("internal"),
    [blocked, reason] = useState("");
  return (
    <>
      <div className="wsline">
        <small className="wsid">
          记录 #{run.seq} · R{run.v} ·{" "}
          {new Date(run.saved.replace(" ", "T") + "Z").toLocaleString()}
        </small>
        <button
          disabled={locked || !!run.inputs?.fingerprint}
          onClick={restore}
        >
          <RotateCcw />
          {run.inputs?.fingerprint ? "未留存原话" : "恢复参数"}
        </button>
      </div>
      <h3>{r.summary}</h3>
      <div className="wsReport">
        {!!rows.length && (
          <button
            onClick={() => table.current?.scrollIntoView({ block: "center" })}
          >
            <Table2 />
            明细 {rows.length} 行
          </button>
        )}
        {!!items.length && (
          <button
            onClick={(e) =>
              e.currentTarget
                .closest(".wsout")
                ?.querySelector(".wsfiles")
                ?.scrollIntoView({ block: "center" })
            }
          >
            <FileDown />
            {items.length} 个文件
          </button>
        )}
        <button
          onClick={(e) => {
            const panel = e.currentTarget
              .closest(".wsout")
              ?.querySelector<HTMLDetailsElement>(".wsRaw");
            if (panel) {
              panel.open = true;
              panel.scrollIntoView({ block: "start" });
            }
          }}
        >
          <Braces />
          查看原始记录
        </button>
      </div>
      {run.op === "x503" && r.data?.approval && (
        <button
          className="primary"
          disabled={locked}
          onClick={async () => {
            if (
              !confirm(
                "将 " +
                  r.data.shot +
                  " 替换为已审候选并另存修订？原件可在制作中心恢复。",
              )
            )
              return;
            try {
              await api("candidate/" + p.pid + "/" + p.v + "/apply", "POST", {
                rid: run.rid,
                approval: r.data.approval,
              });
              open(p.pid);
            } catch (e: any) {
              reason(e.message);
            }
          }}
        >
          将候选另存到 {r.data.shot}
        </button>
      )}
      {["n033", "n034", "n035", "n036"].includes(run.op) && (
        <Measure8 p={p} run={run} />
      )}
      {run.op === "n001" && r.data?.action === "set" && r.data.changed && (
        <button
          disabled={locked}
          onClick={() => apply({ hole_count: r.data.after })}
        >
          将孔数填入草稿 <ArrowRight />
        </button>
      )}
      {r.warnings?.map((s: string, i: number) => (
        <p className="wswarn" key={i}>
          <AlertTriangle />
          {String(s)}
        </p>
      ))}
      {current && (
        <div className="wspreview">
          {current.endsWith(".glb") ? (
            <div
              style={{ height: "39vh", position: "relative", minHeight: 260 }}
            >
              <Viewport
                url={src(current)}
                report={{ auto: true, cylinders: [] }}
                send={() => {}}
              />
            </div>
          ) : /\.(mp4|webm)$/i.test(current) ? (
            <video
              key={current}
              controls
              playsInline
              preload="metadata"
              src={src(current)}
            />
          ) : /\.(wav|mp3)$/i.test(current) ? (
            <audio key={current} controls src={src(current)} />
          ) : (
            <a href={src(current)} target="_blank" rel="noreferrer">
              <img src={src(current)} alt={current} />
            </a>
          )}
          {media.length > 1 && (
            <div className="wspages">
              {media.map((f, i) => (
                <button key={i} aria-pressed={i === n} onClick={() => view(i)}>
                  {f.name}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
      {r.project_id && (
        <button onClick={() => open(r.project_id)}>
          <ArrowUpRight />
          打开派生项目
        </button>
      )}
      {r.resume && (
        <button onClick={() => resume(r.resume)}>
          <ArrowUpRight />
          回到工作断点
        </button>
      )}
      {r.route && (
        <button onClick={() => choose(r.route)}>
          <ArrowUpRight />
          前往工具
        </button>
      )}
      {r.patch && (
        <button disabled={locked} onClick={() => apply(r.patch)}>
          <Check />
          仅填入参数草稿
        </button>
      )}
      {items.length > 0 && (
        <>
          {internal ? (
            <div className="wsNative" role="note">
              <FolderOutput aria-hidden="true" />
              <span>仅限内部交接</span>
              <small>
                已核对 {r.data.verified_members} / {r.data.required_members} 件
                {r.data.reopened && " · Blender " + r.data.blender}
              </small>
            </div>
          ) : (
            <Audience value={audience} set={target} />
          )}
          {blocked && (
            <p className="wserr" role="alert">
              {blocked}
            </p>
          )}
          <div className="wsfiles">
            {items.map((f) => (
              <a
                href={
                  src(f.name) +
                  "?download=true&audience=" +
                  (internal ? "internal" : audience)
                }
                onClick={(e) => downloadChecked(e, reason)}
                download={f.name}
                key={f.name}
                title={f.sha256}
              >
                <FileDown />
                <b>{f.name}</b>
                <small>{size(f.size)}</small>
              </a>
            ))}
          </div>
        </>
      )}
      {rows.length > 0 && names.length > 0 && (
        <>
          <div className="wsTableTools">
            <b>
              <Table2 />
              检查明细
            </b>
            <small role="status">
              {needle ? matches.length + " / " : ""}
              {rows.length} 行
            </small>
            <label>
              <Search />
              <input
                type="search"
                aria-label="筛选检查明细"
                placeholder="筛选当前结果"
                value={filter}
                onChange={(e) => {
                  searchRows(e.target.value);
                  goPage(0);
                }}
              />
            </label>
          </div>
          <div
            ref={table}
            role="region"
            aria-label="检查明细"
            className="wstable"
            tabIndex={0}
          >
            <table>
              <thead>
                <tr>
                  {names.map((k) => (
                    <th
                      key={k}
                      aria-sort={
                        sort?.column !== k
                          ? "none"
                          : sort.down
                            ? "descending"
                            : "ascending"
                      }
                    >
                      <button
                        title={"按" + k + "排序，再次点击可倒序或还原"}
                        onClick={() => {
                          order(
                            sort?.column !== k
                              ? { column: k, down: false }
                              : sort.down
                                ? undefined
                                : { column: k, down: true },
                          );
                          goPage(0);
                        }}
                      >
                        {k}
                        {sort?.column !== k ? (
                          <ArrowUpDown />
                        ) : sort.down ? (
                          <ArrowDown />
                        ) : (
                          <ArrowUp />
                        )}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {!visibleRows.length && (
                  <tr>
                    <td colSpan={names.length}>
                      未找到相关行，请更换关键词。{" "}
                      <button onClick={() => searchRows("")}>清除筛选</button>
                    </td>
                  </tr>
                )}
                {visibleRows.map((a, i) => (
                  <tr key={i}>
                    {names.map((k) => (
                      <td key={k}>{value(a[k])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {matches.length > 200 && (
            <div className="wsline">
              <button disabled={!page} onClick={() => goPage(page - 1)}>
                <ArrowLeft />
                上一页
              </button>
              <small>
                第 {page + 1} / {Math.ceil(matches.length / 200)} 页
              </small>
              <button
                disabled={(page + 1) * 200 >= matches.length}
                onClick={() => goPage(page + 1)}
              >
                下一页
                <ArrowRight />
              </button>
            </div>
          )}
        </>
      )}
      {run.op === "x101" &&
        visibleRows.map((item: any, i: number) => (
          <div className="wsProof" key={i}>
            <section>
              <small>
                原文 · P{item.页码}　L{item.行号}
              </small>
              <p>
                <mark>{item.摘录}</mark>
              </p>
              <small>
                {item.定位.box_pt?.join(" · ") ||
                  "文本偏移 " + item.定位.start + "–" + item.定位.end}
              </small>
            </section>
            <section>
              <small>
                {item.镜号}　F{item.入帧}–{item.出帧}
              </small>
              <p>{item.朗读}</p>
              <small>{item.题目}</small>
            </section>
          </div>
        ))}

      <details className="wsRaw">
        <summary>输入、结果与文件指纹</summary>
        <pre tabIndex={0} role="region" aria-label="运行结果原文">
          {pretty(run)}
        </pre>
      </details>
    </>
  );
}
function Work(props: Props & { tool: Tool; choose: (s: string) => void }) {
  const { p, tool, locked, dirty } = props,
    prefix = base(p);
  const [inputs, edit] = useState<Dict>({}),
    [history, list] = useState<Dict[]>([]),
    [r, show] = useState<Dict>(),
    [note, say] = useState(""),
    [error, fail] = useState("");
  const [running, wait] = useState(false),
    [ready, init] = useState(false),
    [rev, bump] = useState(0);
  const output = useRef<HTMLDivElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const [reading, setReading] = useState(false);
  const [focusChanges, setFocusChanges] = useState(false);
  const [undo, setUndo] = useState<Dict>();
  const [reload, retry] = useState(0);
  const [unavailable, setUnavailable] = useState(false);
  const [problem, setProblem] = useState("");
  const [pane, setPane] = useState("inputs");
  const jump = useRef<HTMLDivElement>(null);
  function move(to: string) {
    setPane(to);
    requestAnimationFrame(() => {
      const el = to === "result" ? output.current : formRef.current;
      if (!el) return;
      el.scrollTo(0, 0);
      if (matchMedia("(max-width:650px)").matches)
        el.scrollIntoView({ block: "start" });
    });
  }
  const reset = () =>
    Object.fromEntries(
      tool.fields.map((f) => [f.key, structuredClone(f.default)]),
    );
  const cache = "ws86." + p.pid + "." + p.v + "." + tool.id;
  const changed = useRef(false);
  const [corrupt, setCorrupt] = useState(false);
  const [storageWarning, setStorageWarning] = useState(false);
  const [skipDraft, bypass] = useState(false);
  const draftKey = skipDraft ? cache + ".repair" : cache;
  const eligible = mayCache(tool.id);
  const discard = () => {
    changed.current = false;
    setStorageWarning(false);
    if (eligible)
      try {
        sessionStorage.removeItem(draftKey);
      } catch {
        setStorageWarning(true);
      }
  };
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (changed.current) e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [cache]);
  const put = (key: string, v: any) => {
    if (problem === key) {
      setProblem("");
      fail("");
    }
    setUndo(undefined);
    const revoked =
      tool.fields.some((f) => confirmation(f) && inputs[f.key] === true) &&
      !tool.fields.some((f) => f.key === key && confirmation(f));
    say(revoked ? "内容已变更，请重新核对本次确认项。" : "");
    saveDraft({ ...inputs, [key]: v }, key);
  };
  const saveDraft = (next: Dict, key?: string) => {
    const clean = freshInputs(tool.fields, next, key);
    edit(clean);
    changed.current = true;
    if (eligible)
      setStorageWarning(!storeDraft(draftKey, encodeDraft(tool.fields, clean)));
  };
  const refresh = () => api(prefix + "/history?op=" + tool.id);
  const result = (id: string) => api(prefix + "/runs/" + id);
  useEffect(() => {
    let active = true;
    setUnavailable(false);
    setCorrupt(false);
    setStorageWarning(false);
    init(false);
    fail("");
    (async () => {
      const a = reset();
      const h = await refresh();
      if (!active) return;
      let linked = false;
      const dependencies = new Map<string, Dict>();
      for (const f of tool.fields) {
        if (!f.from_op || !f.from_key) continue;
        if (!dependencies.has(f.from_op)) {
          const prior = await api(prefix + "/history?op=" + f.from_op);
          if (!active) return;
          dependencies.set(
            f.from_op,
            prior.length ? (await result(prior[0].rid)).result : {},
          );
          if (!active) return;
        }
        const x = f.from_key
          .split(".")
          .reduce((v, k) => v?.[k], dependencies.get(f.from_op));
        if (x != null) {
          a[f.key] = x;
          linked = true;
        }
      }
      const { rid: desired, available } = requestedRun(p.pid);
      if (!available) setStorageWarning(true);
      const targeted = h.find((x: Dict) => x.rid === desired);
      const item = desired ? targeted : h[0];
      const recent = item ? await result(item.rid) : undefined;
      if (active && desired && !targetRun(p.pid, null))
        setStorageWarning(true);
      if (active) {
        list(h);
        const crossKey = "ft.approval." + p.pid + "." + p.v;
        let selection: string | null = null;
        if (tool.id === "x601") {
          try {
            selection = sessionStorage.getItem(crossKey);
          } catch {
            setStorageWarning(true);
          }
        }
        if (selection) {
          if (!forgetSession(crossKey))
            throw Error("无法清除核验关联，已暂停读取。请恢复存储后重试。");
          const picked = JSON.parse(selection);
          a.build = picked.build;
          a.gate = picked.gate;
          linked = true;
        }
        let draft: string | null = null;
        let inputsFromDraft: Dict = {};
        if (!selection && eligible) {
          try {
            draft = sessionStorage.getItem(draftKey);
          } catch {
            setStorageWarning(true);
          }
          if (draft !== null) {
            try {
              inputsFromDraft = decodeDraft(tool.fields, draft);
            } catch {
              setCorrupt(true);
              return;
            }
          }
        }
        changed.current = draft !== null;
        edit(freshInputs(tool.fields, { ...a, ...inputsFromDraft }));
        init(true);
        show(recent);
        if (desired && !targeted) fail("指定结果不在当前记录中，请手动选择。");
        if (draft !== null) say("已恢复本窗口草稿，附件和确认项请重新核对。");
        else if (linked) say("已带入本修订的前置结果，请复核。");
      }
    })().catch((e) => {
      if (active) {
        fail(e.message);
        setUnavailable(true);
      }
    });
    return () => {
      active = false;
    };
  }, [tool.id, p.pid, p.v, reload, skipDraft]);
  function restore() {
    if (!r) return;
    setUndo(inputs);
    setFocusChanges(false);
    saveDraft(
      Object.fromEntries(
        tool.fields.map((f) => [
          f.key,
          f.type === "file" ? null : (r.inputs[f.key] ?? f.default),
        ]),
      ),
    );
    bump((n) => n + 1);
    setProblem("");
    fail("");
    move("inputs");
    say("已恢复本次输入。上传文件请重新选择。");
  }
  async function run(e: React.FormEvent) {
    e.preventDefault();
    if (running || reading || locked || dirty || !ready) return;
    let invalid = "";
    setFocusChanges(false);
    wait(true);
    setProblem("");
    fail("");
    say("");
    try {
      const form = new FormData();
      const d: Dict = {};
      for (const f of tool.fields) {
        if (hiddenByMode(f)) continue;
        invalid = f.key;
        const x = inputs[f.key];
        if (f.type === "file") {
          if (x) form.append(f.key, x);
          else if (f.required || f.requiredWhenVisible)
            throw Error("请选择文件 · " + f.label);
          continue;
        }
        if (f.type === "json" && typeof x === "string") {
          try {
            d[f.key] = JSON.parse(x);
          } catch {
            throw Error("请检查 JSON · " + f.label);
          }
        } else if (f.type === "number") {
          if (x === "" || !Number.isFinite(Number(x)))
            throw Error("请填写数值 · " + f.label);
          d[f.key] = Number(x);
        } else d[f.key] = x;
      }
      invalid = "";
      form.append("input", JSON.stringify(d));
      const receipt = await api(prefix + "/run/" + tool.id, "POST", form);
      discard();
      setUndo(undefined);
      show(receipt);
      edit(freshInputs(tool.fields, inputs));
      move("result");
      say("结果已保存至 R" + p.v);
      try {
        list(await refresh());
      } catch {
        say("结果已保存，历史列表更新失败，请重新打开本工具。");
      }
    } catch (e: any) {
      fail(e.message);
      if (invalid) {
        setProblem(invalid);
        requestAnimationFrame(() => {
          const field = formRef.current?.querySelector<HTMLElement>(
            ".wsInvalid :is(input,textarea,select)",
          );
          field?.focus();
          field?.scrollIntoView({ block: "center" });
        });
      }
    } finally {
      wait(false);
    }
  }
  const off = running || locked || dirty;
  function hiddenByMode(f: Field) {
    if (f.visibleWhen) {
      const { key, value } = f.visibleWhen;
      const options = Array.isArray(value) ? value : [value];
      if (!options.includes(inputs[key])) return true;
    }
    return f.hiddenWhen && inputs[f.hiddenWhen.key] === f.hiddenWhen.value;
  }
  const fields = tool.fields.filter(
    (f) =>
      !hiddenByMode(f) &&
      !(["v513", "v514"].includes(tool.id) && f.key === "events"),
  );
  const changes = ready
    ? fields.filter((f) => {
        const v = inputs[f.key];
        if (f.type === "file") return !!v;
        if (f.type === "number" && v !== "")
          return Number(v) !== Number(f.default);
        return value(v) !== value(f.default);
      })
    : [];
  const diffOnly = focusChanges && !!changes.length;
  function revealField(i: number) {
    setFocusChanges(false);
    const focus = () => {
      const node =
        formRef.current?.querySelectorAll<HTMLElement>(".wsParam")[i];
      const field = node?.querySelector<HTMLElement>("input,select,textarea");
      field?.focus();
      node?.scrollIntoView({ block: "start" });
    };
    if (diffOnly) requestAnimationFrame(focus);
    else focus();
  }
  return (
    <div
      className={storageWarning ? "wswork wsNoStorage" : "wswork"}
      onScroll={(e) => {
        if (!jump.current?.offsetHeight || !output.current) return;
        const enough =
          output.current.getBoundingClientRect().top <
          e.currentTarget.getBoundingClientRect().top +
            e.currentTarget.clientHeight * 0.5;
        const bottom =
          e.currentTarget.scrollHeight -
            e.currentTarget.scrollTop -
            e.currentTarget.clientHeight <
          2;
        const selected = enough || bottom ? "result" : "inputs";
        if (selected !== pane) setPane(selected);
      }}
    >
      <div className="wsJump" ref={jump}>
        <button aria-pressed={pane === "inputs"} onClick={() => move("inputs")}>
          <Settings2 />
          配置参数
        </button>
        <button aria-pressed={pane === "result"} onClick={() => move("result")}>
          <FolderOutput />
          工作成果{history.length ? " · " + history.length : ""}
        </button>
        {storageWarning && (
          <p role="alert">无法保存草稿，离开前请复制重要输入。</p>
        )}
      </div>
      <DockPanel title="配置参数"><form
        ref={formRef}
        onSubmit={run}
        aria-busy={running}
        onInvalid={() => setFocusChanges(false)}
      >
        <div className="wsconfig">
          <div className="wsline">
            <small className="wsid">
              {tool.version}　/　{groups[group(tool.id)]}{" "}
              <span>{tool.id.toUpperCase()}</span>
            </small>
            <button
              type="button"
              disabled={off || !ready}
              onClick={() => {
                setUndo(inputs);
                setFocusChanges(false);
                discard();
                edit(reset());
                bump((n) => n + 1);
                fail("");
                setProblem("");
                say("已还原初始参数");
              }}
              title="重置本页输入"
              aria-label="重置本页输入"
            >
              <RotateCcw />
            </button>
          </div>
          <h3>{tool.title}</h3>
          <p>{tool.hint}</p>
          {tool.fields.some((f) => f.type === "file") && (
            <small>每件最多 40 MiB · 合计最多 96 MiB</small>
          )}
          {corrupt ? (
            <div className="wsRecover" role="alert">
              <p>
                草稿格式与当前工具不兼容，已暂停载入。原稿保留在本窗口，重试不会提交任务。
              </p>
              <button type="button" onClick={() => retry((n) => n + 1)}>
                <RefreshCcw />
                重新读取
              </button>
              <button
                type="button"
                onClick={() => {
                  if (skipDraft) {
                    try {
                      sessionStorage.removeItem(draftKey);
                    } catch {
                      setStorageWarning(true);
                      return;
                    }
                    retry((n) => n + 1);
                  } else bypass(true);
                }}
              >
                <RotateCcw />
                {skipDraft ? "重置损坏的临时副本" : "保留原稿，使用初始参数"}
              </button>
            </div>
          ) : unavailable ? (
            <div className="wsRecover">
              <p>
                前置结果或历史记录暂时无法读取。为避免默认值覆盖草稿，请重试。
              </p>
              <button type="button" onClick={() => retry((n) => n + 1)}>
                <RefreshCcw />
                重新读取
              </button>
            </div>
          ) : (
            !ready && <p role="status">正在读取参数和历史成果…</p>
          )}
          {ready && skipDraft && (
            <p className="wsDraftNotice" role="status">
              正在使用独立副本。原草稿未改动，重新进入可继续使用副本。
            </p>
          )}
          {ready && !!fields.length && (
            <div className="wsCompare">
              <small>{fields.length} 项参数</small>
              <button
                type="button"
                aria-pressed={diffOnly}
                disabled={!changes.length}
                onClick={() => setFocusChanges(!diffOnly)}
              >
                <ListFilter />
                {diffOnly ? "显示全部" : "与默认值不同"} · {changes.length}
              </button>
            </div>
          )}
          {ready && fields.length >= 5 && (
            <label className="wsLocator">
              <Crosshair />
              <select
                aria-label="快速定位参数"
                value=""
                onChange={(e) => revealField(+e.target.value)}
              >
                <option value="" disabled>
                  定位参数 · 共 {fields.length} 项
                </option>
                {fields.map((f, i) => (
                  <option value={i} key={f.key}>
                    {i + 1}. {f.label}
                    {changes.includes(f) ? " · 已改" : ""}
                  </option>
                ))}
              </select>
            </label>
          )}
          {ready && (
            <fieldset disabled={off} key={rev}>
              {["n017", "n018"].includes(tool.id) && (
                <Folder8
                  onFile={(f) =>
                    put(tool.id === "n017" ? "source" : "target", f)
                  }
                />
              )}
              {fields.map((f) => (
                <div
                  key={f.key}
                  data-modified={changes.includes(f)}
                  hidden={diffOnly && !changes.includes(f)}
                  className={
                    "wsParam" + (f.key === problem ? " wsInvalid" : "")
                  }
                >
                  <Editor f={f} x={inputs[f.key]} set={(v) => put(f.key, v)} />
                  {problem === f.key && error && (
                    <small role="alert">{error}</small>
                  )}
                  {changes.includes(f) && f.type !== "file" && (
                    <button
                      type="button"
                      className="wsDefault"
                      title={"恢复默认值 · " + f.label}
                      onClick={() => {
                        setUndo(inputs);
                        saveDraft({
                          ...inputs,
                          [f.key]: structuredClone(f.default),
                        });
                        setProblem("");
                        fail("");
                        say("已还原 " + f.label);
                      }}
                    >
                      <RotateCcw />
                      <span>
                        默认值 · {value(f.default).slice(0, 54) || "空"}
                      </span>
                    </button>
                  )}
                </div>
              ))}
              {!tool.fields.length && (
                <p>操作对象为当前已保存修订，无需另填参数。</p>
              )}
              {["v512", "v513", "v514"].includes(tool.id) && (
                <Capture key={tool.id} op={tool.id} put={put} disabled={off} />
              )}
            </fieldset>
          )}
        </div>
        {undo && (
          <div className="wsUndo">
            <button
              type="button"
              disabled={off}
              onClick={() => {
                const copy = { ...undo };
                for (const f of tool.fields)
                  if (f.type === "file") copy[f.key] = null;
                saveDraft(copy);
                setUndo(undefined);
                bump((n) => n + 1);
                setFocusChanges(false);
                fail("");
                setProblem("");
                say("已恢复先前参数。附件请重新选择。");
              }}
            >
              <RotateCcw />
              撤销参数替换
            </button>
          </div>
        )}
        <div className="wsgo">
          {storageWarning && (
            <p className="wserr wsDraftNotice" role="alert">
              浏览器无法保存草稿。请先复制重要输入，离开本页可能丢失修改。
            </p>
          )}
          {(error || note || dirty || locked) && (
            <p role="status" className={error ? "wserr" : ""}>
              {error ||
                (dirty
                  ? "请先保存修订再执行。"
                  : locked
                    ? "此刻仅可查阅记录。"
                    : note)}
            </p>
          )}
          <button
            type="submit"
            disabled={off || !ready || reading}
            className="primary"
          >
            {running ? <RefreshCcw className="spin" /> : <Play />}
            {running ? "本机处理中…" : "执行并保存结果"}
          </button>
        </div>
      </form></DockPanel>
      <DockPanel title="工作成果"><div
        className="wsout"
        ref={output}
        aria-busy={reading}
        role="region"
        aria-label="工作成果"
        tabIndex={0}
      >
        <div className="wsline wsohead">
          <b>
            <FolderOutput />
            工作成果
          </b>
          <label>
            <History />
            <select
              aria-label="历史结果"
              disabled={!history.length || running || reading}
              value={r?.rid || ""}
              onChange={async (e) => {
                setReading(true);
                try {
                  show(await result(e.target.value));
                  fail("");
                  move("result");
                } catch (e: any) {
                  fail(e.message);
                } finally {
                  setReading(false);
                }
              }}
            >
              {!r && (
                <option value="" disabled>
                  {history.length ? "请选择历史记录" : "暂无记录"}
                </option>
              )}
              {history.map((h) => (
                <option value={h.rid} key={h.rid}>
                  #{h.seq}　{h.summary.slice(0, 19)}
                </option>
              ))}
            </select>
          </label>
        </div>
        {reading && <p role="status">正在读取历史结果…</p>}
        {["n045", "n046"].includes(tool.id) && (
          <Timeline8
            key={p.pid + p.v + (r?.rid || "")}
            p={p}
            locked={off || reading}
            onRun={async (rid) => {
              try {
                if (tool.id !== "n046") {
                  targetRun(p.pid, rid);
                  props.choose("n046");
                } else {
                  show(await result(rid));
                  list(await refresh());
                }
              } catch (e: any) {
                fail(e.message);
              }
            }}
          />
        )}
        {r ? (
          <Output
            {...props}
            key={r.rid}
            run={r}
            restore={restore}
            locked={off || reading}
          />
        ) : (
          <div className="wsblank">
            {p.status !== "ready" && (
              <div className="wsEmpty">
                <FileSearch />
                <h3>等待首次执行</h3>
              </div>
            )}
            {p.status === "ready" && (
              <img
                alt="当前工程参考"
                src={fileURL(
                  p,
                  p.data.kind === "film" ? "poster.jpg" : "drawing.svg",
                )}
              />
            )}
            <div className="wsline">
              <b>
                {p.data.title}　·　R{p.v}
              </b>
              <small>当前工程</small>
            </div>
            <p>执行后在这里核对明细、预览和下载文件。新结果单独保存。</p>
          </div>
        )}
      </div></DockPanel>
    </div>
  );
}
export default function Workshop(props: Props) {
  const { p } = props;
  const [tools, catalog] = useState<Tool[]>([]),
    [k, select] = useState(""),
    [query, search] = useState(""),
    [error, fail] = useState(""),
    [attempt, retry] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const categories = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const filter = query.trim();
  const clearSearch = () => {
    search("");
    input.current?.focus();
  };
  useEffect(() => {
    const shortcut = (e: KeyboardEvent) => {
      if (
        e.key !== "/" ||
        e.isComposing ||
        e.defaultPrevented ||
        e.ctrlKey ||
        e.metaKey ||
        e.altKey ||
        document.querySelector("dialog[open]") ||
        !input.current?.getClientRects().length ||
        (e.target as HTMLElement)?.closest?.(
          "input,textarea,select,[contenteditable]",
        )
      )
        return;
      e.preventDefault();
      input.current.focus();
      input.current.select();
    };
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);
  useEffect(() => {
    if (filter) {
      list.current?.scrollTo(0, 0);
      return;
    }
    // The same picker changes from a vertical list to a horizontal strip.
    const align = () => {
      for (const container of [categories.current, list.current]) {
        const selected = container?.querySelector<HTMLElement>(
          "button[aria-pressed=true]",
        );
        if (!selected || !container) continue;
        if (container.scrollWidth > container.clientWidth) {
          container.scrollLeft =
            selected.offsetLeft -
            (container.clientWidth - selected.offsetWidth) / 2;
        } else if (
          selected.offsetTop < container.scrollTop ||
          selected.offsetTop + selected.offsetHeight >
            container.scrollTop + container.clientHeight
        ) {
          container.scrollTop =
            selected.offsetTop -
            (container.clientHeight - selected.offsetHeight) / 2;
        }
      }
    };
    align();
    const observer = new ResizeObserver(align);
    if (categories.current) observer.observe(categories.current);
    if (list.current) observer.observe(list.current);
    return () => observer.disconnect();
  }, [k, filter]);
  const allowed = (t: Tool) => t.kind === "all" || t.kind === p.data.kind;
  useEffect(() => {
    let live = true;
    fail("");
    api("studio/catalog")
      .then((d) => {
        if (!live) return;
        d.tools.sort(
          (a: Tool, b: Tool) =>
            Number(b.id.startsWith("n")) - Number(a.id.startsWith("n")),
        );
        catalog(d.tools);
        const available = d.tools.filter(allowed);
        if (!available.length) {
          fail("没有适用于当前工程的制作工具。");
          return;
        }
        const order = [
          location.hash.slice(1),
          preference(`ws.${p.data.kind}`),
          p.data.kind === "cad" ? "v200" : "v400",
        ];
        select(
          order.find((id) => available.some((x: Tool) => x.id === id)) ||
            available[0].id,
        );
      })
      .catch((e) => live && fail(e.message));
    return () => {
      live = false;
    };
  }, [attempt, p.data.kind]);
  const t = tools.find((a) => a.id === k && allowed(a));
  if (!t)
    return error ? (
      <div className="missing wsUnavailable" role="alert">
        <AlertTriangle />
        <b>工具目录暂不可用</b>
        <p>{error}</p>
        <button onClick={() => retry((n) => n + 1)}>
          <RotateCcw />
          重新加载
        </button>
      </div>
    ) : (
      <div className="missing" role="status">
        载入工具目录…
      </div>
    );
  const current = group(t.id);
  const choose = (id: string) => {
    if (tools.some((a) => allowed(a) && a.id === id)) {
      select(id);
      search("");
      fail("");
      remember(`ws.${p.data.kind}`, id);
    } else fail("该操作不适用于当前工程。");
  };
  const available = tools.filter(allowed);
  const categoriesOfTools = groups.map((_, i) =>
    available.filter((a) => group(a.id) === i),
  );
  const hit = filter
    ? rankedMatches(available, filter, (a) => [
        a.id,
        a.title,
        a.hint,
        a.version,
        groups[group(a.id)],
      ])
    : categoriesOfTools[current];
  // Navigation only moves focus. Switching tools resets their form, so
  // require Enter or a click to commit a highlighted choice.
  const moveFocus = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const inList = e.currentTarget === list.current;
    if (inList && e.key === "Escape") {
      e.stopPropagation();
      clearSearch();
      return;
    }
    if (
      ![
        "ArrowUp",
        "ArrowDown",
        "ArrowLeft",
        "ArrowRight",
        "Home",
        "End",
      ].includes(e.key)
    )
      return;
    const buttons = [...e.currentTarget.querySelectorAll("button")];
    const index = buttons.indexOf(e.target as HTMLButtonElement);
    if (index < 0) return;
    e.preventDefault();
    if (inList && index === 0 && e.key === "ArrowUp") {
      input.current?.focus();
      return;
    }
    const next =
      e.key === "Home"
        ? 0
        : e.key === "End"
          ? buttons.length - 1
          : index + (e.key === "ArrowUp" || e.key === "ArrowLeft" ? -1 : 1);
    buttons[next]?.focus();
  };
  return (
    <DockSurface name="workspace" title="工坊面板" scope={"workshop." + p.data.kind} groupClass="ws wswork">
    <div className="ws">
      <div
        className="wstabs"
        ref={categories}
        role="group"
        aria-label="工具分类"
        onKeyDown={moveFocus}
      >
        {groups.slice(1).map((g, i) => {
          const Icon = icons[i + 1],
            first = categoriesOfTools[i + 1][0];
          return (
            first && (
              <button
                key={i}
                aria-pressed={!filter && current === i + 1}
                onClick={() => choose(current === i + 1 ? k : first.id)}
              >
                <Icon />
                {g}
                <small aria-hidden="true">
                  {categoriesOfTools[i + 1].length}
                </small>
              </button>
            )
          );
        })}
      </div>
      <div className="wsbody">
        <DockPanel title="工坊工具库"><div className="wsnav">
          <div className="wsSearch">
            <label>
              <Search />
              <input
                ref={input}
                type="search"
                placeholder="搜索名称或编号"
                aria-keyshortcuts="/"
                title="支持名称、编号、版本和用途，用空格组合搜索。按 ↓ 选择。"
                aria-label="查找当前项目工具"
                value={query}
                onChange={(e) => search(e.target.value)}
                onKeyDown={(e) => {
                  if (e.nativeEvent.isComposing) return;
                  if (e.key === "Escape") {
                    e.preventDefault();
                    e.stopPropagation();
                    if (query) clearSearch();
                    else input.current?.blur();
                  }
                  if (e.key === "Enter" && filter && hit.length)
                    choose(hit[0].id);
                  if (e.key === "ArrowDown" && hit.length) {
                    e.preventDefault();
                    list.current?.querySelector("button")?.focus();
                  }
                }}
              />
            </label>
            {query ? (
              <button aria-label="清空工具搜索" onClick={clearSearch}>
                <X />
              </button>
            ) : (
              <kbd aria-hidden="true">/</kbd>
            )}
          </div>
          <div className="wsCount" role="status">
            {filter ? "匹配结果" : "工具名称"}
            <small>{filter ? hit.length + " 项" : "编号 / 版本"}</small>
          </div>
          <div className="wslist" ref={list} onKeyDown={moveFocus}>
            {hit.map((a) => (
              <button
                title={a.hint + " · " + a.id.toUpperCase() + " · " + a.version}
                key={a.id}
                tabIndex={a.id === (filter ? hit[0]?.id : k) ? 0 : -1}
                aria-pressed={k === a.id}
                onClick={() => choose(a.id)}
              >
                <span>{a.title}</span>
                <small>
                  {filter || a.id.startsWith("n")
                    ? a.id.toUpperCase()
                    : a.version.split(".").slice(0, 2).join(".")}
                </small>
              </button>
            ))}
            {!hit.length && (
              <div className="wsNoMatch">
                <small>没有匹配的工具。请核对项目类型或搜索词。</small>
                <button onClick={clearSearch}>
                  <RotateCcw />
                  清除搜索
                </button>
              </div>
            )}
          </div>
        </div></DockPanel>
        {error ? (
          <div className="missing">{error}</div>
        ) : (
          <Work
            {...props}
            key={p.pid + "." + p.v + "." + k}
            tool={t}
            choose={choose}
          />
        )}
      </div>
    </div>
    </DockSurface>
  );
}
