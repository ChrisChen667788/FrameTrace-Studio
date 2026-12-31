import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Columns3,
  FileCode2,
  ListFilter,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  X,
} from "lucide-react";
import { api } from "./model";
import { catalogueSearch } from "./ToolSearch";
import {
  activityView,
  current,
  displayTarget,
  matchesActivity,
  modes,
  readRecords,
  tagChoices,
  targetOptions,
  type Observation,
  uniqueLabels,
} from "./ToolActivity";
import "./tool-explorer.css";

type Tool = {
  id: string;
  title: string;
  kind: string;
  hint: string;
  version: string;
  target: string;
  topic: string;
  tags: string[];
  domains: string[];
  fields: string[];
  actions: { id: string; title: string }[];
  access: { files: string[]; decisions: string[] };
  output_hints: string[];
  output_writer?: string;
  result_hint?: string;
  special_review?: { version: string; state: string } | null;
  source: string;
  source_sha256: string;
  history: {
    state: string;
    basis: string;
    count: number;
    ticket: string;
    recheck: string;
    criterion: string;
  };
};
type Catalog = {
  total: number;
  linked: number;
  revision: string;
  items: Tool[];
  kinds: Record<string, string>;
  domains: Record<string, string>;
};
type Props = { pid?: string; v?: number };

const pageSize = 7;
const blank = {
  query: "",
  topic: "",
  domain: "",
  version: "",
  kind: "",
  activity: "",
  activityKey: "",
  tag: "",
};
const joined = (items: string[]) => items.join("、") || "无";

function prior(t: Tool) {
  const { state, basis, count } = t.history;
  return [
    state === "verified" ? "历史回读通过" : state,
    basis,
    `${count} 件`,
  ].join(" · ");
}
function Trace({
  t,
  status,
  info,
  onTag,
}: {
  t: Tool;
  status: string;
  info: Catalog;
  onTag: (s: string) => void;
}) {
  const [expanded, expand] = useState(false);
  const { visible, extra } = tagChoices(t.tags, expanded);
  return (
    <article className="te-trace" aria-label={t.title + " 详情"}>
      <div className="te-eyebrow">
        <code>{t.id}</code>
        <span>
          {t.topic} · {info.kinds[t.kind]}
        </span>
      </div>
      <h4>{t.title}</h4>
      <p>{t.hint}</p>
      <div className="te-tags">
        {visible.map((tag) => (
          <button
            type="button"
            key={tag}
            onClick={() => onTag(tag)}
            aria-label={"按标签查找 " + tag}
          >
            {tag}
          </button>
        ))}
        {extra > 0 && (
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => expand(!expanded)}
          >
            {expanded ? "收起标签" : "展开其余 " + extra + " 个标签"}
          </button>
        )}
      </div>
      <dl>
        <dt>当前修订</dt>
        <dd>{status}</dd>
        <dt>输入</dt>
        <dd>{joined(t.fields)}</dd>
        <dt>材料与确认</dt>
        <dd>
          {t.access.files.length
            ? "本机文件 · " + joined(t.access.files)
            : "无文件字段"}
          {t.access.decisions.length
            ? "。开关 · " + joined(t.access.decisions)
            : ""}
          。此页只读，不授予外发权限。
        </dd>
        <dt>{t.output_hints.length ? "产物示例" : "返回内容"}</dt>
        <dd>
          {t.output_hints.length
            ? joined(t.output_hints)
            : t.result_hint || "查阅运行结果表及历史件数"}
        </dd>
        <dt>历史回归</dt>
        <dd>{prior(t)}</dd>
        <dt>目标版本</dt>
        <dd>
          {displayTarget(t.target)} · 目录 {t.version}
        </dd>
        {!t.target && t.special_review && (
          <>
            <dt>专项复测</dt>
            <dd>
              {t.special_review.version} · {t.special_review.state}
            </dd>
          </>
        )}
      </dl>
      <details key={t.id}>
        <summary>
          <FileCode2 aria-hidden /> 复测要求与实现来源
        </summary>
        <p>{t.history.recheck || "未附专项复测材料"}</p>
        {t.output_writer && <p>产物由 {t.output_writer} 写出</p>}
        {t.history.criterion && <p>需核对{t.history.criterion}</p>}
        {t.history.ticket && <p>建议联测 {t.history.ticket}</p>}
        <p>
          直接关联动作 ·{" "}
          {joined(t.actions.map((m) => m.title + " (" + m.id + ")"))}
        </p>
        <code>{t.source}</code>
        <code>SHA-256　{t.source_sha256}</code>
      </details>
    </article>
  );
}

export default function ToolExplorer({ pid, v }: Props = {}) {
  const [info, setInfo] = useState<Catalog>();
  const [load, setLoad] = useState(0);
  const [error, fail] = useState("");
  const [observed, show] = useState<Observation>();
  const [filters, set] = useState(blank);
  const [page, turn] = useState(0);
  const [selection, select] = useState("");
  const [chosen, choose] = useState<string[]>([]);
  const [compare, view] = useState(false);
  const search = useRef<HTMLInputElement>(null);
  const key =
    pid && v ? `library/${encodeURIComponent(pid)}/${v}/activity` : "";
  const activity = activityView(observed, key, load, filters);
  const { records, filter } = activity;

  useEffect(() => {
    let live = true;
    fail("");
    show(undefined);
    api("library/catalog")
      .then((data: Catalog) => {
        if (!live) return;
        setInfo(data);
        choose((old) =>
          old.filter((id) => data.items.some((t) => t.id === id)),
        );
        if (!key) return;
        return api(key)
          .then((r) => {
            if (!live) return;
            const records = readRecords(r, pid, v, data.revision, data.items);
            show({ key, load, records });
          })
          .catch(() => {
            if (live)
              show({
                key,
                load,
                error: "本修订记录未能读取。仍可查阅安装目录。",
              });
          });
      })
      .catch(() => {
        if (live) fail("未能读取工坊目录。请检查本机服务。");
      });
    return () => {
      live = false;
    };
  }, [key, pid, v, load]);

  const lists = useMemo(
    () => ({
      topics: uniqueLabels(info?.items.map((x) => x.topic) ?? []),
      targets: targetOptions(info?.items.map((x) => x.target) ?? []),
    }),
    [info],
  );
  const searchTools = useMemo(
    () =>
      info &&
      catalogueSearch(info.items, (t) => [
        t.id,
        t.title,
        t.hint,
        info.kinds[t.kind],
        t.version,
        displayTarget(t.target),
        ...t.tags,
        ...t.fields,
        ...t.domains.map((k) => info.domains[k]),
        ...t.output_hints,
        t.output_writer,
        t.result_hint,
        t.special_review?.version,
        t.special_review?.state,
        ...t.actions.flatMap((a) => [a.id, a.title]),
      ]),
    [info],
  );
  const matches = useMemo(() => {
    if (!info || !searchTools) return [];
    const group = info.items.filter(
      (t) =>
        (!filters.topic || t.topic === filters.topic) &&
        (!filters.kind || t.kind === filters.kind) &&
        (!filters.tag || t.tags.includes(filters.tag)) &&
        (!filters.version || displayTarget(t.target) === filters.version) &&
        (!filters.domain ||
          (filters.domain === "unlinked"
            ? !t.domains.length
            : t.domains.includes(filters.domain))) &&
        matchesActivity(records, t.id, filter),
    );
    return searchTools(group, filters.query);
  }, [filters, info, records, filter, searchTools]);
  function update(part: Partial<typeof blank>) {
    set((old) => ({ ...old, ...part }));
    turn(0);
    view(false);
    select("");
  }
  function clear() {
    update(blank);
    search.current?.focus();
  }
  function toggle(id: string) {
    if (chosen.includes(id)) {
      choose(chosen.filter((k) => k !== id));
      if (chosen.length < 3) view(false);
    } else if (chosen.length < 3) choose([...chosen, id]);
  }
  const pages = Math.ceil(matches.length / pageSize);
  const index = Math.min(page, Math.max(0, pages - 1));
  const visible = matches.slice(index * pageSize, (index + 1) * pageSize);
  const focus = visible.find((t) => t.id === selection) ?? visible[0];
  const pinned = chosen
    .map((k) => info?.items.find((t) => t.id === k))
    .filter((t): t is Tool => !!t);
  const retry = (
    <button
      type="button"
      onClick={() => setLoad((x) => x + 1)}
      aria-label="重新读取工具目录与本修订记录"
    >
      <RefreshCw aria-hidden /> 刷新
    </button>
  );
  if (error)
    return (
      <div className="te-alert" role="alert">
        <CircleAlert aria-hidden /> {error} {retry}
      </div>
    );
  if (!info) return <p role="status">正在读取已安装的工坊…</p>;
  const detail = (t: Tool) => (
    <Trace
      key={t.id}
      t={t}
      info={info}
      status={records ? current(records[t.id]) : activity.unavailable}
      onTag={(tag) => update({ tag })}
    />
  );

  return (
    <section className="tool-explorer" aria-label="已安装的工坊工具">
      <div className="te-header">
        <div>
          <strong>{info.total} 项本机工具</strong>
          <span> · {info.linked} 项有行业动作直接引用</span>
        </div>
        {retry}
      </div>
      {activity?.error && (
        <div className="te-alert" role="alert">
          {activity.error}
        </div>
      )}
      <div className="te-controls">
        <label className="te-query">
          <Search aria-hidden />
          <input
            ref={search}
            type="search"
            value={filters.query}
            placeholder="工具编号、任务、标签或文件"
            aria-label="检索本机工坊"
            maxLength={120}
            onChange={(e) => update({ query: e.target.value })}
          />
        </label>
        <button type="button" onClick={clear}>
          <RotateCcw aria-hidden />
          清空筛选
        </button>
      </div>
      <div className="te-filters">
        <select
          aria-label="关联行业"
          value={filters.domain}
          onChange={(e) => update({ domain: e.target.value })}
        >
          <option value="">所有行业</option>
          {Object.entries(info.domains).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
          <option value="unlinked">无直接关联</option>
        </select>
        <select
          aria-label="专题筛选"
          value={filters.topic}
          onChange={(e) => update({ topic: e.target.value })}
        >
          <option value="">所有专题</option>
          {lists.topics.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        <select
          aria-label="适用对象"
          value={filters.kind}
          onChange={(e) => update({ kind: e.target.value })}
        >
          <option value="">所有对象</option>
          {Object.entries(info.kinds).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <select
          aria-label="目标版本"
          value={filters.version}
          onChange={(e) => update({ version: e.target.value })}
        >
          <option value="">所有目标版本</option>
          {lists.targets.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        {key && (
          <select
            aria-label="本修订记录"
            disabled={!records}
            value={filter}
            onChange={(e) =>
              update({ activity: e.target.value, activityKey: key })
            }
          >
            <option value="">
              {records ? "本修订记录" : activity.unavailable}
            </option>
            <option value="used">已有可查记录</option>
            <option value="unused">暂无记录</option>
            {Object.entries(modes).map(([k, s]) => (
              <option key={k} value={k}>
                {s}
              </option>
            ))}
          </select>
        )}
      </div>
      <div className="te-pins">
        <span role="status">
          <ListFilter aria-hidden /> {matches.length} 项
        </span>
        {filters.tag && (
          <button type="button" onClick={() => update({ tag: "" })}>
            {filters.tag}
            <X aria-hidden />
          </button>
        )}
        {pinned.map((t) => (
          <button
            type="button"
            key={t.id}
            aria-label={"移出对比 " + t.title}
            onClick={() => toggle(t.id)}
          >
            {t.id}
            <X aria-hidden />
          </button>
        ))}
        <button
          className="te-mode"
          type="button"
          aria-pressed={compare}
          disabled={pinned.length < 2}
          onClick={() => view(!compare)}
        >
          {compare ? <ArrowLeft aria-hidden /> : <Columns3 aria-hidden />}
          {compare ? "返回列表" : "比较 " + pinned.length + " / 3"}
        </button>
      </div>
      {compare && pinned.length >= 2 ? (
        <div className="te-comparison">{pinned.map(detail)}</div>
      ) : visible.length && focus ? (
        <div className="te-main">
          <div>
            <ul aria-label="检索结果">
              {visible.map((t) => {
                const added = chosen.includes(t.id);
                return (
                  <li key={t.id}>
                    <button
                      type="button"
                      className="te-row"
                      onClick={() => select(t.id)}
                      aria-pressed={focus.id === t.id}
                    >
                      <code>{t.id}</code>
                      <span>{t.title}</span>
                    </button>
                    <button
                      type="button"
                      className="te-pin"
                      disabled={!added && pinned.length >= 3}
                      aria-pressed={added}
                      aria-label={"对比 " + t.title}
                      onClick={() => toggle(t.id)}
                    >
                      {added ? <Check aria-hidden /> : <Plus aria-hidden />}
                    </button>
                  </li>
                );
              })}
            </ul>
            <nav aria-label="工坊结果翻页">
              <button
                type="button"
                aria-label="上一页工具"
                disabled={index === 0}
                onClick={() => {
                  turn(index - 1);
                  select("");
                }}
              >
                <ChevronLeft aria-hidden />
              </button>
              <span>
                {index + 1} / {pages}
              </span>
              <button
                type="button"
                aria-label="下一页工具"
                disabled={index >= pages - 1}
                onClick={() => {
                  turn(index + 1);
                  select("");
                }}
              >
                <ChevronRight aria-hidden />
              </button>
            </nav>
          </div>
          {detail(focus)}
        </div>
      ) : (
        <div className="te-empty">
          <p>当前条件没有匹配的工坊。已选工具仍保留。</p>
          <button type="button" onClick={clear}>
            恢复全部工具
          </button>
        </div>
      )}
      <small>
        只读查阅 ·
        历史夹具回归与参数变化都不代表真实业务签收。清空筛选不会更改项目、草稿或比较项。
      </small>
    </section>
  );
}
