import { useState, useRef } from "react";
import {
  Plus,
  Trash2,
  ScanLine,
  Download,
  RotateCcw,
  ClipboardList,
} from "lucide-react";
import { api } from "./model";
import "./slurry.css";

const empty = (direction: string) => ({
  id: "",
  direction,
  kg_s: "",
  solids_pct: "",
  source: "",
});
const fresh = () => ({
  condition: "",
  start: "",
  end: "",
  steady: false,
  tolerance_kg_s: "0",
  streams: [empty("in"), empty("out")],
});
type Table = ReturnType<typeof fresh>;

export function SlurryForm({
  seed,
  onChange,
  onSave,
}: {
  seed?: Record<string, string>;
  onChange: (v: Record<string, string>) => void;
  onSave: (o: any) => void;
}) {
  const t: Table = seed?.table ? JSON.parse(seed.table) : fresh();
  const set = (patch: Partial<Table>) =>
    onChange({ table: JSON.stringify({ ...t, steady: false, ...patch }) });
  const update = (i: number, field: string, value: string) =>
    set({
      streams: t.streams.map((r, j) =>
        i === j ? { ...r, [field]: value } : r,
      ),
    });
  return (
    <form
      className="slurryForm"
      onSubmit={(e) => {
        e.preventDefault();
        e.stopPropagation();
        const { condition, start, end, steady, tolerance_kg_s, streams } = t;
        onSave({
          plant_slurry: {
            steady,
            tolerance_kg_s,
            streams: streams.map((r) => ({ ...r, condition, start, end })),
          },
        });
      }}
    >
      <h4>
        <ClipboardList />
        矿浆流股表
      </h4>
      <p>
        同一边界内，按同一时段的平均流量填表。请用脱敏代号，原表和行号会保留在本机。
      </p>
      {(
        [
          ["condition", "工况代号", "如 工况 A"],
          ["start", "开始 · 含时区", "2026-01-01T08:00:00+08:00"],
          ["end", "结束 · 含时区", "2026-01-01T08:10:00+08:00"],
          ["tolerance_kg_s", "绝对容差 · kg/s", "0.01"],
        ] as const
      ).map(([k, title, hint]) => (
        <label key={k}>
          {title}
          <input
            required
            autoComplete="off"
            value={t[k]}
            placeholder={hint}
            onChange={(e) => set({ [k]: e.target.value })}
          />
        </label>
      ))}
      {t.streams.map((r, i) => (
        <fieldset key={i}>
          <legend>流股 {i + 1}</legend>
          <div className="slurryPair">
            <label>
              代号
              <input
                required
                value={r.id}
                maxLength={64}
                onChange={(e) => update(i, "id", e.target.value)}
              />
            </label>
            <label>
              方向
              <select
                value={r.direction}
                onChange={(e) => update(i, "direction", e.target.value)}
              >
                <option value="in">入口</option>
                <option value="out">出口</option>
              </select>
            </label>
            <label>
              矿浆 · kg/s
              <input
                required
                inputMode="decimal"
                value={r.kg_s}
                onChange={(e) => update(i, "kg_s", e.target.value)}
              />
            </label>
            <label>
              含固率 · %
              <input
                required
                inputMode="decimal"
                value={r.solids_pct}
                onChange={(e) => update(i, "solids_pct", e.target.value)}
              />
            </label>
          </div>
          <label>
            来源定位
            <input
              required
              placeholder="表号、修订与行号"
              value={r.source}
              maxLength={120}
              onChange={(e) => update(i, "source", e.target.value)}
            />
          </label>
          {t.streams.length > 2 && (
            <button
              type="button"
              onClick={() =>
                set({ streams: t.streams.filter((_, j) => j !== i) })
              }
            >
              <Trash2 />
              删除流股 {i + 1}
            </button>
          )}
        </fieldset>
      ))}
      <button
        type="button"
        disabled={t.streams.length >= 300}
        onClick={() => set({ streams: [...t.streams, empty("out")] })}
      >
        <Plus />
        增加流股
      </button>
      <label className="slurryConfirm">
        <input
          type="checkbox"
          required
          checked={t.steady}
          onChange={(e) => set({ steady: e.target.checked })}
        />
        已核对各行的工况和时间窗相同，稳态、无积累、无相变
      </label>
      <button type="submit" className="primary">
        应用流股表
      </button>
    </form>
  );
}

type Cue = { key: string; spoken: string; screen: string; evidence: string };
const phases = { total: "总量", solid: "固相", liquid: "液相" };
const channels: Record<string, string> = {
  spoken: "旁白",
  screen: "画面",
  reference: "批准表",
  key: "句号顺序",
};
export function SlurryReview({
  step,
  rid,
  root,
  studio,
  restore,
}: {
  step: any;
  rid: string;
  root: string;
  studio: string;
  restore: (source: any) => void;
}) {
  const sheet = step.worksheet,
    o = step.output;
  const [audience, choose] = useState("入门讲解");
  const original: Cue[] = sheet.lessons[audience];
  const [draft, setDraft] = useState<Record<string, Cue[]>>({});
  const lines = draft[audience] || original;
  const [run, save] = useState<any>();
  const [ref, setRef] = useState("");
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  const report = useRef<HTMLDivElement>(null);
  const clear = () => {
    save(undefined);
    fail("");
  };
  const change = (rows: Cue[]) => {
    setDraft({ ...draft, [audience]: rows });
    clear();
  };
  const check = async () => {
    clear();
    wait(true);
    try {
      const reference = ref.trim() ? JSON.parse(ref) : null;
      if (ref.trim() && !reference) throw new Error("未识别批准表");
      save(
        await api(root + "slurry", "POST", {
          rid,
          basis: sheet.basis,
          audience,
          reference,
          draft: lines.map(({ key, spoken, screen }) => ({
            key,
            spoken,
            screen,
          })),
        }),
      );
    } catch (e: any) {
      fail(e instanceof SyntaxError ? "批准表 JSON 格式错误" : e.message);
    } finally {
      wait(false);
      requestAnimationFrame(() =>
        report.current?.scrollIntoView({ block: "nearest" }),
      );
    }
  };
  const template = JSON.stringify(
    {
      basis: sheet.basis,
      record: "",
      kg_s: Object.fromEntries(
        Object.keys(phases).map((k) => [k, { in: "", out: "", residual: "" }]),
      ),
    },
    null,
    2,
  );
  return (
    <div className="slurryReview">
      <div className="slurryHead">
        <strong>{o.condition}</strong>
        <small>
          {o.seconds} 秒 · 容差 {o.tolerance_kg_s} kg/s
        </small>
      </div>
      <p>
        {o.start} 至 {o.end}
      </p>
      <table>
        <caption>质量流量 · kg/s　差额按入口减出口</caption>
        <thead>
          <tr>
            {["相别", "入口", "出口", "差额", "判定"].map((k) => (
              <th key={k}>{k}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Object.entries(phases).map(([k, label]) => {
            const t = o.totals[k];
            return (
              <tr key={k} data-fail={!t.ok}>
                <th scope="row">{label}</th>
                <td>{t.in}</td>
                <td>{t.out}</td>
                <td>{t.residual}</td>
                <td>{t.ok ? "范围内" : "超限"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className={o.ok ? "" : "adWarn"}>{original.at(-1)?.spoken}</p>
      <button disabled={busy} onClick={() => restore(sheet.source)}>
        <RotateCcw />
        载入原表复算
      </button>
      <p>
        源表 {sheet.basis.slice(0, 12)} ·
        仅限内审。含固率为质量百分比，不能据此推断品位或回收率。
      </p>
      <fieldset disabled={busy}>
        <div className="adSwitch">
          {Object.keys(sheet.lessons).map((k) => (
            <button
              key={k}
              aria-pressed={k === audience}
              onClick={() => {
                choose(k);
                clear();
              }}
            >
              {k}
            </button>
          ))}
        </div>
        <p>
          展开一句可校对旁白与画面。改字、改数或改单位都会列入差异表，需逐项复核。
        </p>
        {lines.map((line, i) => (
          <details key={line.key} id={"cue-" + line.key}>
            <summary>
              <small>
                {line.key}　{line.evidence}
              </small>
              <span>{line.spoken}</span>
            </summary>
            {(["spoken", "screen"] as const).map((channel) => (
              <label key={channel}>
                {channels[channel]} · {line.key}
                <textarea
                  maxLength={1000}
                  value={line[channel]}
                  onChange={(e) =>
                    change(
                      lines.map((r, j) =>
                        j === i ? { ...r, [channel]: e.target.value } : r,
                      ),
                    )
                  }
                />
              </label>
            ))}
            <button
              disabled={line === original[i]}
              onClick={() =>
                change(lines.map((r, j) => (j === i ? original[i] : r)))
              }
            >
              恢复原句
            </button>
          </details>
        ))}
        <details>
          <summary>对照另行批准的数字 · 可选</summary>
          <p>
            填入原表对应的审批单代号和三组 kg/s
            数字。留空时仅校对计算稿。不会验证签章。
          </p>
          <button
            disabled={!!ref}
            onClick={() => {
              setRef(template);
              clear();
            }}
          >
            插入批准表空模板
          </button>
          <textarea
            aria-label="批准表 JSON"
            className="adCode"
            value={ref}
            onChange={(e) => {
              setRef(e.target.value);
              clear();
            }}
          />
        </details>
        <button className="primary" onClick={check}>
          <ScanLine />
          {busy ? "正在核对" : "核对讲稿与画面"}
        </button>
      </fieldset>
      <div ref={report} role="status" className="slurryReport">
        {error && <p className="adWarn">{error}</p>}
        {run && (
          <>
            <b>{run.result.summary}</b>
            <p>
              {run.result.data.reference
                ? "已与输入的批准表逐项对照"
                : "仅对照冻结原表与计算稿，未提供批准表"}
            </p>
            {run.result.data.issues.map((issue: any, i: number) => (
              <div className="slurryIssue" key={i}>
                <b>
                  {issue.key} · {channels[issue.channel]}
                </b>
                　{issue.evidence}
                <p>应为　{issue.expected}</p>
                <p>现为　{issue.actual}</p>
                <button
                  onClick={() => {
                    const node = document.getElementById(
                      "cue-" + issue.key,
                    ) as HTMLDetailsElement | null;
                    if (node) {
                      node.open = true;
                      node.scrollIntoView({ block: "center" });
                      node
                        .querySelectorAll("textarea")
                        [issue.channel === "screen" ? 1 : 0]?.focus();
                    }
                  }}
                >
                  定位到原句
                </button>
              </div>
            ))}
            {run.result.data.consistent && (
              <img
                className="slurryChart"
                src={"/api/" + studio + "runs/" + run.rid + "/balance.svg"}
                alt="总量、固相、液相的进出口质量流量及其差额，详见上方表格"
              />
            )}
            <div className="adRow">
              {run.files.map((f: any) => (
                <a
                  key={f.name}
                  href={
                    "/api/" +
                    studio +
                    "runs/" +
                    run.rid +
                    "/" +
                    f.name +
                    "?download=true"
                  }
                  download
                >
                  <Download />
                  {f.name}
                </a>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
