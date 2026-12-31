import { useState } from "react";
import { ChevronRight, ClipboardCheck, Plus, Trash2 } from "lucide-react";
import { api } from "./model";
import "./decisionEvidence.css";

export type Scene = { user: string; stage: string; evidence: string };
type Action = { id: string; title: string };
type Fee = { id: string; quantity: string; unit: string };
type Props = {
  root: string;
  task: string;
  epoch: number;
  raw: string;
  actions: Action[];
  plan: any;
  scene?: Scene;
  changeScene: (s?: Scene) => void;
  busy: boolean;
  canCheck: boolean;
  wait: (v: boolean) => void;
  refresh: () => void;
  saved: (rules: any) => void;
  feedback: (row: any[]) => void;
};
export const reasons: Record<string, string> = {
  budget: "预算过高",
  quality: "质检失败",
  wrong: "误选",
  style: "审美不符",
  permission: "权限待核验",
};
export const outcomes: Record<string, string> = {
  ok: "通过",
  review: "需复核",
  invalid: "输入无效",
  missing: "缺少原件",
  revision: "版本变化",
  changed: "材料变化",
};
const cny = (n: number) =>
  (n / 100).toLocaleString("zh-CN", { style: "currency", currency: "CNY" });
const date = (n: number) =>
  new Date(n * 1000).toLocaleString("zh-CN", { hour12: false });
function SourceSummary({ sheet, issue }: { sheet: any; issue?: string }) {
  const source = sheet?.source;
  if (!source) return <small>手填估算 · 不能解除正式任务的预算反馈</small>;
  return (
    <div className="deSource">
      <b>
        {issue
          ? "来源待复核"
          : source.mode === "reviewed"
            ? "本机原件已核对"
            : "演练记录 · 非正式报价"}
      </b>
      <small>
        {issue ||
          (source.ledger === "matched"
            ? "已核对项目账本"
            : "未配置项目账本")}{" "}
        · 不代表已扣款
      </small>
      <details>
        <summary>查看 {source.origins.length} 条报价依据</summary>
        {source.origins.map((r: any) => (
          <div key={r.digest}>
            <strong>
              {r.provider} · {r.ref}
            </strong>
            <span>
              {r.unit_yuan !== undefined ? "¥" + r.unit_yuan : cny(r.unit)} ×{" "}
              {r.quantity} ={" "}
              {r.total_yuan !== undefined ? "¥" + r.total_yuan : cny(r.total)}
            </span>
            <small>
              {r.id} · 来源 {r.digest.slice(0, 12)} · 有效至 {date(r.expires)}
            </small>
          </div>
        ))}
        <small>
          复核人 {source.reviewer} · 核对时间 {date(source.checked)}
          <br />
          报价簿 {source.digest.slice(0, 16)}
        </small>
      </details>
    </div>
  );
}
function fen(s: string) {
  if (!/^(0|[1-9]\d{0,7})(\.\d{1,2})?$/.test(s))
    throw Error("请输入非负金额，精确到分");
  const [whole, part = ""] = s.split(".");
  return Number(whole) * 100 + Number(part.padEnd(2, "0"));
}
function count(s: string) {
  if (!/^[1-9]\d{0,6}$/.test(s)) throw Error("数量和有效期须为正整数");
  return Number(s);
}

export function Rationale({ data, actions }: { data: any; actions: Action[] }) {
  if (!data) return null;
  const title = (k: string) => actions.find((a) => a.id === k)?.title || k;
  const sheet = data.quote?.sheet;
  const issue = ([id, why]: [string, string]) => (
    <p key={id}>
      {title(id)} · {why}
    </p>
  );
  const issues = Object.entries<string>(data.issues);
  const alternatives = issues.filter(([id]) => !data.selected.includes(id));
  return (
    <aside className="deWhy" aria-label="决策依据">
      <strong>决策依据</strong>
      {sheet && (
        <p>
          {sheet.ref} · 预留上限{" "}
          {data.total === null ? "待定" : cny(data.total)} ／ 可用{" "}
          {cny(sheet.cap - sheet.spent)}
          <br />
          {data.quote.expired ? "已失效 · 原有效期至" : "有效至"}{" "}
          {date(sheet.expires)}
        </p>
      )}
      {sheet && <SourceSummary sheet={sheet} issue={data.quote.source_issue} />}
      {issues.filter(([id]) => data.selected.includes(id)).map(issue)}
      {Object.entries<any>(data.checks).map(([id, c]) => (
        <p key={id}>
          #{c.n} {title(id)} · 复检{outcomes[c.status]} ·{" "}
          {c.material.slice(0, 10)}
        </p>
      ))}
      {!!data.recovered.length && (
        <p>
          新依据已替代反馈{" "}
          {data.recovered.map((n: number) => "#" + n).join("、")}
        </p>
      )}
      <details>
        <summary>
          查看原始排序和调整记录
          {alternatives.length > 0
            ? " · 排除 " + alternatives.length + " 项"
            : ""}
        </summary>
        <p>原始候选 · {data.before.map(title).join("、") || "无"}</p>
        <p>本次选择 · {data.selected.map(title).join("、") || "待确认"}</p>
        {data.feedback.map((e: any) => (
          <p key={e.n}>
            #{e.n} {e.reason === "prefer" ? "首选" : reasons[e.reason]} ·{" "}
            {title(e.id)}
            {e.panel && (
              <small>
                盲评 {e.panel.batch.slice(0, 10)} · {e.panel.judges} 席 · 未采用{" "}
                {e.rejected} · 报价 #{e.quote_n} · 仅此任务
              </small>
            )}
          </p>
        ))}
        {alternatives.map(issue)}
      </details>
    </aside>
  );
}

export default function DecisionEvidence({
  root,
  task,
  epoch,
  raw,
  actions,
  plan,
  scene,
  changeScene,
  busy,
  canCheck,
  wait,
  refresh,
  saved,
  feedback,
}: Props) {
  const [scope, scopeTo] = useState<Scene>(
    scene ?? { user: "", stage: "", evidence: "" },
  );
  const [choice, pick] = useState("");
  const [cause, select] = useState("budget");
  const [batch, assign] = useState("");
  const [rejected, choose] = useState("");
  const [ref, name] = useState("");
  const [cap, limit] = useState("");
  const [spent, used] = useState("0");
  const [hours, valid] = useState("24");
  const [fees, edit] = useState<Fee[]>([]);
  const [message, say] = useState("");
  const [error, warn] = useState("");
  const [trial, preview] = useState<{ key: string; sheet: any; report: any }>();
  const [upload, load] = useState<any>();
  const key = JSON.stringify([
    task,
    epoch,
    scene,
    ref,
    cap,
    spent,
    hours,
    fees,
    upload,
  ]);
  const ready = trial?.key === key ? trial : undefined;
  const selected =
    choice || plan?.steps?.[0]?.id || plan?.options?.[0]?.id || "";
  const options = actions.map((a) => (
    <option key={a.id} value={a.id}>
      {a.title}
    </option>
  ));
  const pending =
    JSON.stringify(scope) !==
    JSON.stringify(scene ?? { user: "", stage: "", evidence: "" });
  const inactive = busy || pending;
  const input = (() => {
    try {
      return JSON.parse(raw)?.[selected];
    } catch {
      return undefined;
    }
  })();
  const reset = () => {
    say("");
    warn("");
    preview(undefined);
  };
  function sheet() {
    if (upload) return upload;
    if (!ref.trim() || !fees.length)
      throw Error("请填写报价编号，并添加计价动作");
    return {
      ref: ref.trim(),
      currency: "CNY",
      cap: fen(cap),
      spent: fen(spent),
      expires: Math.floor(Date.now() / 1000) + count(hours) * 3600,
      items: fees.map((f) => ({
        id: f.id,
        unit: fen(f.unit),
        quantity: count(f.quantity),
      })),
    };
  }
  async function send(
    op: "quote" | "qc" | "style",
    test = false,
    current = false,
  ) {
    wait(true);
    warn("");
    say("");
    try {
      const spec =
        op === "style"
          ? { batch, rejected, id: selected }
          : current
            ? { current: true }
            : op === "qc"
              ? { id: selected, input }
              : { sheet: test ? sheet() : ready?.sheet };
      const answer = await api(root + "evidence", "POST", {
        op,
        task,
        scene,
        epoch,
        preview: test,
        ...spec,
      });
      if (test) {
        if (current) load(answer.sheet);
        preview({
          key: current
            ? JSON.stringify([
                task,
                epoch,
                scene,
                ref,
                cap,
                spent,
                hours,
                fees,
                answer.sheet,
              ])
            : key,
          sheet: answer.sheet ?? ("sheet" in spec ? spec.sheet : undefined),
          report: answer.evidence.sheet,
        });
        return;
      }
      saved(answer.rules);
      preview(undefined);
      say(
        op === "style"
          ? "已关联盲评，只在本任务排除所选动作。"
          : op === "qc"
            ? "材料复检" + outcomes[answer.evidence.outcome] + "，已记录依据"
            : "已采用整张报价单，原单可在偏好中恢复",
      );
    } catch (e: any) {
      warn(e.message);
      preview(undefined);
    } finally {
      wait(false);
    }
  }
  const patch = (i: number, next: Partial<Fee>) => {
    reset();
    edit(fees.map((f, j) => (j === i ? { ...f, ...next } : f)));
  };
  return (
    <details className="deBox">
      <summary>
        <ClipboardCheck /> 反馈、报价与复检{" "}
        <small>{scene ? scene.stage : "当前任务"}</small>
        <ChevronRight />
      </summary>
      <div className="deBody">
        <details>
          <summary>
            适用范围 ·{" "}
            {scene
              ? scene.user + " / " + scene.stage + " / " + scene.evidence
              : "本工程同句任务"}
          </summary>
          <div className="deFields">
            {(["user", "stage", "evidence"] as const).map((k, i) => (
              <label key={k}>
                {["本地代号", "制作阶段", "材料类别"][i]}
                <input
                  value={scope[k]}
                  maxLength={100}
                  disabled={busy}
                  onChange={(e) => scopeTo({ ...scope, [k]: e.target.value })}
                />
              </label>
            ))}
          </div>
          <div className="adRow">
            <button
              disabled={
                busy || !pending || !Object.values(scope).every((x) => x.trim())
              }
              onClick={() => {
                changeScene(scope);
                reset();
              }}
            >
              应用范围
            </button>
            <button
              disabled={busy}
              onClick={() => {
                scopeTo({ user: "", stage: "", evidence: "" });
                changeScene();
                reset();
              }}
            >
              恢复默认
            </button>
          </div>
        </details>
        {pending && <small>请先应用或恢复范围，当前匹配仍使用原范围。</small>}
        <fieldset disabled={inactive}>
          <legend>动作反馈</legend>
          <select
            aria-label="反馈动作"
            value={selected}
            onChange={(e) => {
              pick(e.target.value);
              reset();
            }}
          >
            <option value="">选择动作</option>
            {options}
          </select>
          <div className="deRow">
            <select
              aria-label="反馈原因"
              value={cause}
              onChange={(e) => {
                select(e.target.value);
                assign("");
                choose("");
                reset();
              }}
            >
              {Object.entries(reasons).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <button
              disabled={!selected || !!batch}
              onClick={() => {
                reset();
                feedback([
                  { op: "avoid", reason: cause, id: selected, task, scene },
                ]);
              }}
            >
              记录反馈
            </button>
          </div>
          {cause === "style" && (
            <details>
              <summary>关联已揭晓的多人盲评</summary>
              <small>
                须先应用场景范围并采用同题报价。此操作只排除本任务中的所选动作，不会全局禁用供应商。
              </small>
              <label>
                盲评批次号
                <input
                  spellCheck={false}
                  value={batch}
                  placeholder="主持页的 32 位批次号"
                  onChange={(e) => {
                    assign(e.target.value.trim());
                    choose("");
                    reset();
                  }}
                />
              </label>
              <label>
                未采用的候选
                <select
                  value={rejected}
                  onChange={(e) => choose(e.target.value)}
                >
                  <option value="">按主持页编号选择</option>
                  {["A", "B", "C"].map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                disabled={
                  !scene ||
                  !selected ||
                  !rejected ||
                  !/^[a-f0-9]{32}$/.test(batch)
                }
                onClick={() => send("style")}
              >
                核对盲票并记录反馈
              </button>
            </details>
          )}
          <button
            onClick={() => send("qc")}
            disabled={!selected || !input || !canCheck}
          >
            复检当前材料
          </button>
          <small>
            {!input || !canCheck
              ? "请先在材料区应用本机数据，样例不可复检。"
              : "将运行所选检查，只保存摘要与结果。"}
          </small>
        </fieldset>
        <fieldset
          disabled={inactive}
          onChange={() => {
            say("");
            warn("");
          }}
        >
          <legend>本地报价 · 人民币元</legend>
          <small>
            每次保存整张报价单，未列入的动作暂停执行。可按当前任务和场景核对管理员已登记的原件。不会下单。
          </small>
          {!upload && (
            <button
              type="button"
              disabled={!scene || !task.trim()}
              onClick={() => send("quote", true, true)}
            >
              读取并核对本机报价簿
            </button>
          )}
          {!scene && <small>应用完整范围后可读取报价簿。</small>}
          {upload ? (
            <div className="deRow">
              <span>已导入 {upload.ref}</span>
              <button
                onClick={() => {
                  load(undefined);
                  reset();
                }}
              >
                移除导入
              </button>
            </div>
          ) : (
            <>
              <label>
                报价编号
                <input
                  value={ref}
                  placeholder="如 Q-012"
                  maxLength={48}
                  onChange={(e) => name(e.target.value)}
                />
              </label>
              <div className="deFields">
                {[
                  ["总预算", cap, limit],
                  ["已用", spent, used],
                  ["有效小时", hours, valid],
                ].map(([label, value, set]) => (
                  <label key={String(label)}>
                    {String(label)}
                    <input
                      inputMode="decimal"
                      value={String(value)}
                      onChange={(e) =>
                        (set as (v: string) => void)(e.target.value)
                      }
                    />
                  </label>
                ))}
              </div>
              {fees.map((f, i) => (
                <div className="deLine" key={i}>
                  <select
                    aria-label={"计价动作 " + (i + 1)}
                    value={f.id}
                    onChange={(e) => patch(i, { id: e.target.value })}
                  >
                    {options}
                  </select>
                  <div className="deRow">
                    <label>
                      单价
                      <input
                        inputMode="decimal"
                        value={f.unit}
                        onChange={(e) => patch(i, { unit: e.target.value })}
                      />
                    </label>
                    <label>
                      数量
                      <input
                        inputMode="numeric"
                        value={f.quantity}
                        onChange={(e) => patch(i, { quantity: e.target.value })}
                      />
                    </label>
                    <button
                      aria-label={"删除计价动作 " + (i + 1)}
                      onClick={() => {
                        edit(fees.filter((_, j) => j !== i));
                        reset();
                      }}
                    >
                      <Trash2 />
                    </button>
                  </div>
                </div>
              ))}
              <button
                disabled={!selected || fees.some((f) => f.id === selected)}
                onClick={() => {
                  edit([...fees, { id: selected, quantity: "1", unit: "" }]);
                  reset();
                }}
              >
                <Plus />
                添加所选动作
              </button>
              <label>
                或导入整单 JSON（金额单位为分）
                <input
                  type="file"
                  accept=".json,application/json"
                  onChange={async (e) => {
                    const file = e.target.files?.[0];
                    e.target.value = "";
                    if (!file) return;
                    reset();
                    wait(true);
                    try {
                      if (file.size > 900000) throw Error();
                      const data = JSON.parse(await file.text());
                      if (
                        typeof data?.ref !== "string" ||
                        !Array.isArray(data.items)
                      )
                        throw Error();
                      load(data);
                    } catch {
                      warn("请导入 900 KB 内的报价单 JSON");
                    } finally {
                      wait(false);
                    }
                  }}
                />
              </label>
            </>
          )}
          {ready && (
            <div className="deWhy">
              <strong>可用 {cny(ready.report.cap - ready.report.spent)}</strong>
              <SourceSummary sheet={ready.report} />
              {Object.entries<any>(ready.report.costs).map(([k, v]) => (
                <p key={k}>
                  {actions.find((a) => a.id === k)?.title} ·{" "}
                  {v.art ? "三家同题 · " : ""}
                  {cny(v.unit)} × {v.quantity} = {cny(v.total)}
                  {v.art && ready.report.source && (
                    <small>
                      统一预留上限 {cny(v.total)} · 三家报价合计{" "}
                      {ready.report.source.quoted_yuan?.[k] !== undefined
                        ? "¥" + ready.report.source.quoted_yuan[k]
                        : cny(ready.report.source.quoted[k])}
                    </small>
                  )}
                </p>
              ))}
              <small>有效至 {date(ready.report.expires)}</small>
            </div>
          )}
          <div className="adRow">
            <button onClick={() => send("quote", true)}>预检报价</button>
            <button disabled={!ready} onClick={() => send("quote")}>
              采用整单
            </button>
          </div>
        </fieldset>
        {message && <p role="status">{message}</p>}
        {error && (
          <p role="alert">
            {error}{" "}
            <button
              disabled={busy}
              onClick={() => {
                reset();
                refresh();
              }}
            >
              刷新依据
            </button>
          </p>
        )}
      </div>
    </details>
  );
}
