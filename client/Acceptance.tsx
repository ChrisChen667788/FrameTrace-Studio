import { useEffect, useRef, useState } from "react";
import {
  ShieldCheck,
  X,
  ArrowUpRight,
  CheckCircle2,
  Clock3,
  ChevronRight,
  RotateCw,
  FileCheck2,
  LockKeyhole,
  ListFilter,
  ArrowLeft,
  ArrowRight,
} from "lucide-react";
import { api, Project } from "./model";
import "./acceptance.css";
type Gate = {
  项目: string;
  通过: boolean;
  状态: string;
  依据: string;
  工具: string;
  criterion: string;
};
type State = { build: string; rows: Gate[]; regression: boolean };
const clusters = ["全部", "生产能力", "企业环境", "客户验收", "评测与发行"];
export default function Acceptance({
  p,
  launch,
  disabled,
  ids,
}: {
  p: Project;
  launch: (id: string) => void;
  disabled: boolean;
  ids: string[];
}) {
  const dlg = useRef<HTMLDialogElement>(null),
    token = useRef(0);
  const [state, set] = useState<State>(),
    [error, fail] = useState(""),
    [loading, load] = useState(false),
    [tab, filter] = useState(0),
    [pending, onlyPending] = useState(false),
    [index, choose] = useState(0);
  async function query() {
    const i = ++token.current;
    load(true);
    fail("");
    // Keep the last readout in place while refreshing. Actions stay disabled until verified.
    try {
      const data = await api("studio/" + p.pid + "/" + p.v + "/acceptance");
      if (i === token.current) set(data);
    } catch (e: any) {
      if (i === token.current) fail(e.message);
    } finally {
      if (i === token.current) load(false);
    }
  }
  const rows = state?.rows || [];
  const stale = loading || !!error;
  const waiting = rows.filter((r) => !r.通过 && r.状态 === "缺回执").length;
  const recheck = rows.filter((r) => !r.通过 && r.状态 !== "缺回执").length;
  const complete = rows.filter((r) => r.通过).length;
  const visible = rows
    .map((_, i) => i)
    .filter(
      (i) =>
        (!tab || Math.floor(i / 3) + 1 === tab) && (!pending || !rows[i].通过),
    );
  const current = visible.includes(index) ? index : visible[0];
  const at = visible.indexOf(current);
  const row = rows[current];
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = list.current?.querySelector<HTMLButtonElement>(
      "button[aria-pressed=true]",
    );
    if (!el || !list.current) return;
    const parent = list.current;
    if (
      el.offsetTop < parent.scrollTop ||
      el.offsetTop + el.offsetHeight > parent.scrollTop + parent.clientHeight
    )
      parent.scrollTop = el.offsetTop - 12;
  }, [current, tab, pending, state]);
  function jump(id: string) {
    if (id === "x601" && row) {
      try {
        sessionStorage.setItem(
          "ft.approval." + p.pid + "." + p.v,
          JSON.stringify({ gate: row.项目, build: state?.build || "" }),
        );
      } catch {
        fail("浏览器暂存不可用，未传递核验项目。请恢复存储后重试。");
        return;
      }
    }
    dlg.current?.close();
    launch(id);
  }
  return (
    <>
      <button
        aria-label="交付核验"
        title="交付核验"
        onClick={() => {
          dlg.current?.showModal();
          query();
        }}
      >
        <ShieldCheck />
        <span>交付核验</span>
      </button>
      <dialog className="ftReview" ref={dlg} aria-labelledby="reviewTitle">
        <div className="frHeader">
          <div>
            <small>
              R{String(p.v).padStart(2, "0")}　/　{p.data.title}
            </small>
            <h2 id="reviewTitle">商业交付核验</h2>
          </div>
          <button
            title="重新复核"
            aria-label="重新复核"
            disabled={loading}
            onClick={query}
          >
            <RotateCw className={loading ? "spin" : ""} />
          </button>
          <button
            title="关闭"
            aria-label="关闭核验"
            onClick={() => dlg.current?.close()}
          >
            <X />
          </button>
        </div>
        {loading && (
          <p className="frAlert" role="status">
            正在核对当前修订的签收与撤权记录…
          </p>
        )}
        {error && (
          <p className="frAlert" role="alert">
            {state ? "显示上次核验结果，操作已暂停。" : ""}
            {error}
            <button onClick={query}>重试</button>
          </p>
        )}
        {state && (
          <>
            <div className="frStrip">
              <LockKeyhole />
              <strong>暂缓发布</strong>
              <span>
                {state.regression ? "两轮回归记录通过" : "回归记录待核"}
              </span>
              <span>
                独立回执　
                <b>
                  {complete} / {state.rows.length}
                </b>
              </span>
              <button disabled={disabled || stale} onClick={() => jump("n100")}>
                {state.build ? "复查构建" : "绑定构建"}
                <ArrowUpRight />
              </button>
            </div>
            <div className="frProgress">
              <span>
                已复核 <b>{complete}</b>
              </span>
              <span>
                缺回执 <b>{waiting}</b>
              </span>
              <span>
                需复查 <b>{recheck}</b>
              </span>
              <div className="frIndicators" aria-hidden="true">
                {rows.map((r, i) => (
                  <i
                    key={i}
                    data-mark={
                      r.通过 ? "ok" : r.状态 === "缺回执" ? "waiting" : "check"
                    }
                  />
                ))}
              </div>
            </div>
            <div className="frTabs" role="group" aria-label="核验分类">
              {clusters.map((name, k) => (
                <button
                  key={k}
                  aria-pressed={tab === k}
                  onClick={() => {
                    filter(k);
                    choose(Math.max(0, (k - 1) * 3));
                  }}
                >
                  {name}
                </button>
              ))}
              <button
                className="frPending"
                aria-label="仅看待核"
                title="仅看待核"
                aria-pressed={pending}
                onClick={() => onlyPending(!pending)}
              >
                <ListFilter />
                待核
              </button>
            </div>
            {row ? (
              <div className="frContent">
                <div
                  className="frCases"
                  ref={list}
                  onKeyDown={(e) => {
                    if (
                      !["ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)
                    )
                      return;
                    const nodes = [
                      ...e.currentTarget.querySelectorAll("button"),
                    ];
                    const focused = nodes.indexOf(
                      e.target as HTMLButtonElement,
                    );
                    if (focused < 0) return;
                    e.preventDefault();
                    const next =
                      e.key === "Home"
                        ? 0
                        : e.key === "End"
                          ? nodes.length - 1
                          : focused + (e.key === "ArrowDown" ? 1 : -1);
                    if (nodes[next]) {
                      choose(visible[next]);
                      nodes[next].focus();
                    }
                  }}
                >
                  {state.rows.map(
                    (entry, k) =>
                      visible.includes(k) && (
                        <button
                          key={k}
                          aria-pressed={current === k}
                          data-ready={entry.通过}
                          onClick={() => choose(k)}
                        >
                          {entry.通过 ? <CheckCircle2 /> : <Clock3 />}
                          {entry.项目}
                          <span>
                            {entry.通过
                              ? "已复核"
                              : entry.状态 === "缺回执"
                                ? "缺回执"
                                : "需复查"}
                          </span>
                          <ChevronRight />
                        </button>
                      ),
                  )}
                </div>
                <div className="frDetails">
                  <div className="frPager">
                    <small>
                      核验项　{String(current + 1).padStart(2, "0")} /{" "}
                      {state.rows.length}
                    </small>
                    <button
                      aria-label="上一核验项"
                      title="上一核验项"
                      onClick={() => choose(visible[at - 1])}
                      disabled={at <= 0}
                    >
                      <ArrowLeft />
                    </button>
                    <button
                      aria-label="下一核验项"
                      title="下一核验项"
                      onClick={() => choose(visible[at + 1])}
                      disabled={at >= visible.length - 1}
                    >
                      <ArrowRight />
                    </button>
                  </div>
                  <h3 aria-live="polite">{row.项目}</h3>
                  <p>{row.criterion}</p>
                  <div className="frDocs">
                    <b>
                      <FileCheck2 />
                      签收需要的原件
                    </b>
                    {row.依据.split(" · ").map((name, i) => (
                      <div key={name}>
                        0{i + 1}　{name}
                      </div>
                    ))}
                  </div>
                  <p>
                    <strong>{row.状态}</strong>　
                    {!state.build ? (
                      "尚未绑定本修订的构建，请先导入发行包及两轮回归日志。"
                    ) : (
                      <span title={state.build}>
                        构建 {state.build.slice(0, 16)}…
                      </span>
                    )}
                  </p>
                  {disabled && <p>请先保存草稿，或切换至可编辑工作区。</p>}
                  <div className="frActions">
                    {ids.includes(row.工具) && (
                      <button
                        disabled={disabled || stale}
                        onClick={() => jump(row.工具)}
                      >
                        打开 {row.工具}
                        <ArrowUpRight />
                      </button>
                    )}
                    <button
                      className="primary"
                      disabled={disabled || stale}
                      onClick={() => jump("x601")}
                    >
                      处理回执
                      <ChevronRight />
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              <div className="frEmpty">
                <ShieldCheck />
                <p role="status">
                  {pending ? "当前分类没有待核项目" : "当前分类暂无核验项目"}
                </p>
                <button
                  onClick={() => {
                    filter(0);
                    onlyPending(false);
                  }}
                >
                  查看全部
                </button>
              </div>
            )}
          </>
        )}
      </dialog>
    </>
  );
}
