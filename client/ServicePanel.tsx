import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  Boxes,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Cloud,
  History,
  Monitor,
  RefreshCcw,
  Search,
  Server,
  X,
  Columns2,
} from "lucide-react";
import { api } from "./model";
import {
  areas,
  deltaLabel,
  filterServices,
  originName,
  togglePair,
  type ServiceRow,
} from "./ServiceIndex";
import "./servicePanel.css";
type Catalog = {
  revision: number;
  endpoints: ServiceRow[];
  capabilities: { id: string; title: string; media: string }[];
  changes: {
    revision: number;
    source: string;
    created: string;
    added: string[];
    changed: string[];
    removed: string[];
    art_external: boolean;
    restored_from: number | null;
  }[];
};
type Props = {
  prefix: string;
  version: number;
  selection: string[];
  close: () => void;
};
const pageSize = 8;
export function ServicePanel({ prefix, version, selection, close }: Props) {
  const comparison = useRef<HTMLTableElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [catalog, store] = useState<Catalog>(),
    [loading, load] = useState(true),
    [error, fail] = useState(false),
    [tick, retry] = useState(0);
  const [search, setSearch] = useState(""),
    [zone, network] = useState(""),
    [step, stage] = useState(""),
    [pair, select] = useState<string[]>([]),
    [page, turn] = useState(0),
    [history, showLog] = useState(false);
  useEffect(() => {
    let live = true;
    load(true);
    fail(false);
    api(prefix + "catalog")
      .then((d: Catalog) => {
        if (live) {
          store(d);
          select((prev) =>
            prev.filter((id) => d.endpoints.some((x) => x.id === id)),
          );
        }
      })
      .catch(() => {
        if (live) fail(true);
      })
      .finally(() => {
        if (live) load(false);
      });
    return () => {
      live = false;
    };
  }, [prefix, tick]);
  const names = useMemo(
    () =>
      Object.fromEntries(
        (catalog?.capabilities || []).map((x) => [x.id, x.title]),
      ),
    [catalog],
  );
  const rows = useMemo(
    () => filterServices(catalog?.endpoints || [], names, search, zone, step),
    [catalog, names, search, zone, step],
  );
  const pages = Math.max(1, Math.ceil(rows.length / pageSize)),
    index = Math.min(page, pages - 1);
  const selected = pair
    .map((id) => catalog?.endpoints.find((x) => x.id === id))
    .filter((x): x is ServiceRow => !!x);
  function clear() {
    network("");
    stage("");
    setSearch("");
    turn(0);
  }
  function pick(id: string) {
    const adding = !pair.includes(id);
    select((prev) => togglePair(prev, id));
    // After the second selection the table may be several screens above the cursor.
    if (adding && pair.length === 1)
      requestAnimationFrame(() => {
        comparison.current?.focus({ preventScroll: true });
        comparison.current?.scrollIntoView({ block: "start" });
      });
    if (!adding)
      requestAnimationFrame(() =>
        list.current?.querySelector("input")?.focus(),
      );
  }
  const fields: [string, (x: ServiceRow) => string][] = [
    ["登记来源", originName],
    ["连接范围", (x) => areas[x.zone]],
    ["协议", (x) => x.protocol],
    ["模型", (x) => x.model],
    ["版本", (x) => x.version],
    ["工序", (x) => x.steps.map((s) => names[s] || s).join("、")],
    ["媒体类型", (x) => x.media.join(" · ")],
    ["超时 / 并发", (x) => x.timeout_s + " 秒 / " + x.max_inflight + " 路"],
    [
      "手动探测",
      (x) =>
        x.probe === "http_head"
          ? "HTTP HEAD"
          : x.probe === "binary"
            ? "本机程序"
            : "不支持",
    ],
    ["登记状态", (x) => (x.enabled ? "启用" : "停用")],
  ];
  return (
    <section className="svPanel" aria-label="服务目录">
      <div className="svHead">
        <button onClick={close}>
          <ArrowLeft />
          返回工序
        </button>
        <h3>服务目录{catalog && <code> R{catalog.revision}</code>}</h3>
        <div className="svRight">
          <button aria-pressed={history} onClick={() => showLog(!history)}>
            <History />
            {history ? "查看服务" : "变更记录"}
          </button>
          <button
            disabled={loading}
            className="ftIconOnly"
            aria-label="刷新目录"
            onClick={() => retry((n) => n + 1)}
          >
            <RefreshCcw />
          </button>
        </div>
      </div>
      {loading ? (
        <p role="status">正在读取本机服务目录…</p>
      ) : error || !catalog ? (
        <p role="alert">目录读取失败。请确认工作台运行正常后刷新。</p>
      ) : (
        <>
          {catalog.revision !== version && (
            <p role="alert" className="ftFlag">
              目录已更新。请重新打开制作管线，核对新服务后再保存。
            </p>
          )}
          {history ? (
            <>
              <p>最近 20 次登记与回退。时间按 UTC 展示。</p>
              {!catalog.changes.length && <p>当前使用内置目录，尚无变更。</p>}
              {catalog.changes.map((c) => (
                <details className="svChange" key={c.revision}>
                  <summary>
                    <code>R{c.revision}</code> {deltaLabel(c)}{" "}
                    <small>
                      {c.created} ·{" "}
                      {c.source === "legacy" ? "历史导入" : "管理员操作"}
                    </small>
                  </summary>
                  <p>
                    美术外发许可　
                    {c.art_external ? "已开启，仍需逐次授权" : "关闭"}
                  </p>
                  {(
                    [
                      ["新增", c.added],
                      ["移除", c.removed],
                      ["更改", c.changed],
                    ] as const
                  ).map(
                    ([k, v]) =>
                      v.length > 0 && (
                        <p key={k}>
                          {k}　<code>{v.join(" · ")}</code>
                        </p>
                      ),
                  )}
                </details>
              ))}
            </>
          ) : (
            <>
              <p>
                点选一项查看登记信息，选两项并排比较。仅在本机查看，不发起连通测试。
              </p>
              <div className="svFilters" ref={list}>
                <div>
                  <Search />
                  <input
                    aria-label="搜索服务目录"
                    type="search"
                    placeholder="服务、协议、版本或媒体类型"
                    value={search}
                    onChange={(e) => {
                      setSearch(e.target.value);
                      turn(0);
                    }}
                  />
                </div>
                <select
                  aria-label="按连接范围筛选"
                  value={zone}
                  onChange={(e) => {
                    network(e.target.value);
                    turn(0);
                  }}
                >
                  <option value="">全部范围</option>
                  {Object.entries(areas).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="按制作工序筛选"
                  value={step}
                  onChange={(e) => {
                    stage(e.target.value);
                    turn(0);
                  }}
                >
                  <option value="">全部工序</option>
                  {catalog.capabilities.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.title}
                    </option>
                  ))}
                </select>
              </div>
              <div className="svCount">
                <small role="status">
                  {rows.length} / {catalog.endpoints.length} 个服务　·　已选{" "}
                  {pair.length} / 2
                </small>
                {pair.length > 0 && (
                  <button
                    onClick={() => {
                      select([]);
                      list.current?.querySelector("input")?.focus();
                    }}
                  >
                    <X />
                    清空对比
                  </button>
                )}
              </div>
              {selected.length > 0 && (
                <table className="svCompare" ref={comparison} tabIndex={-1}>
                  <caption className="ftScreenReader">执行端登记信息</caption>
                  <thead>
                    <tr>
                      <th scope="col">
                        <Columns2 />
                        {selected.length === 2 ? "对比" : "详情"}
                      </th>
                      {selected.map((x) => (
                        <th scope="col" key={x.id}>
                          <button
                            aria-label={"移除 " + x.id}
                            onClick={() => pick(x.id)}
                          >
                            {x.label}
                            <X />
                          </button>
                          <code>{x.id}</code>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {fields.map(([k, read]) => {
                      const values = selected.map(read);
                      return (
                        <tr
                          key={k}
                          data-diff={
                            selected.length === 2 && values[0] !== values[1]
                          }
                        >
                          <th scope="row">{k}</th>
                          {values.map((v, i) => (
                            <td key={selected[i].id}>{v}</td>
                          ))}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
              {pair.length === 2 && (
                <small>已选两项。移除其中一项即可与其他服务比较。</small>
              )}
              {!rows.length && (
                <div className="svEmpty">
                  <Boxes />
                  <span>没有匹配的服务</span>
                  <button onClick={clear}>清除筛选</button>
                </div>
              )}
              {rows.slice(index * pageSize, (index + 1) * pageSize).map((x) => {
                const Icon =
                  x.zone === "machine"
                    ? Monitor
                    : x.zone === "lan"
                      ? Server
                      : Cloud;
                const chosen = pair.includes(x.id);
                return (
                  <button
                    key={x.id}
                    className="svRow"
                    aria-pressed={chosen}
                    disabled={!chosen && pair.length >= 2}
                    onClick={() => pick(x.id)}
                  >
                    <Icon />
                    <span>
                      <strong>{x.label}</strong>{" "}
                      {selection.includes(x.id) &&
                        catalog.revision === version && <em>已选用</em>}
                      <code>{x.id}</code>
                    </span>
                    <span>
                      {x.model}
                      <small>
                        {x.version} · {x.protocol}
                      </small>
                    </span>
                    <span>
                      {areas[x.zone]} · {originName(x)}
                      {!x.enabled ? " · 停用" : ""}
                      <small>{x.media.join(" · ")}</small>
                    </span>
                    {chosen ? <Check /> : <ChevronDown />}
                  </button>
                );
              })}
              {pages > 1 && (
                <div className="svPages">
                  <button
                    aria-label="上一页服务"
                    disabled={!index}
                    onClick={() => turn(index - 1)}
                  >
                    <ChevronLeft />
                  </button>
                  <span>
                    {index + 1} / {pages}
                  </span>
                  <button
                    aria-label="下一页服务"
                    disabled={index + 1 === pages}
                    onClick={() => turn(index + 1)}
                  >
                    <ChevronRight />
                  </button>
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
