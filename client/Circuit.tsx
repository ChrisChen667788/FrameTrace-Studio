import { useEffect, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Download,
  GitBranch,
  Play,
  Pause,
  Undo2,
  Plus,
  Trash2,
  ZoomIn,
  ZoomOut,
  ArrowRightLeft,
  TriangleAlert,
} from "lucide-react";
import { api } from "./model";
import "./circuit.css";

type Pair = [string, string];
type Flow = { stages: string[]; main: Pair[]; recycle: Pair[] };
type Binding = {
  review: string;
  boundary: string;
  edges: Record<string, Pair>;
};
type Frame = {
  flow: Flow;
  theme: "graphite" | "midnight";
  binding: Binding | null;
};
const splitStages = (s: string) => s.split(/[，,\s]+/).filter(Boolean);
const rows = (s: string) =>
  s
    .split(/\r?\n/)
    .filter((x) => x.trim())
    .map((x) => x.split(/\s*(?:→|->)\s*/).map((v) => v.trim()));
const labels = { main: "主线", recycle: "返料" };
const demo = {
  stages: "给料 磨机 分级机 溢流 浮选",
  main: "给料 → 磨机\n磨机 → 分级机\n分级机 → 溢流\n溢流 → 浮选",
  recycle: "分级机 → 磨机",
};

export function CircuitForm({
  seed,
  onChange,
  onSave,
}: {
  seed?: Record<string, string>;
  onChange: (v: Record<string, string>) => void;
  onSave: (o: any) => void;
}) {
  const value = seed || { stages: "", main: "", recycle: "" };
  const [error, fail] = useState("");
  return (
    <form
      className="ftFlow ftFlowForm"
      onSubmit={(e) => {
        e.preventDefault();
        const flow = {
          stages: splitStages(value.stages),
          main: rows(value.main),
          recycle: rows(value.recycle),
        };
        if (
          flow.stages.length < 2 ||
          !flow.main.length ||
          [...flow.main, ...flow.recycle].some(
            (r) => r.length !== 2 || r.some((s) => !flow.stages.includes(s)),
          )
        ) {
          fail("每行填一条连接，例如「分级机 → 磨机」。两端都要在工序中。");
          return;
        }
        fail("");
        onSave({ plant_circuit: flow });
      }}
    >
      <div className="adRow">
        <GitBranch />
        <b>工艺回路</b>
        <button
          type="button"
          className="adEnd"
          onClick={() => {
            if (
              !Object.values(value).some(Boolean) ||
              confirm("用教学示例替换当前连线？")
            ) {
              fail("");
              onChange(demo);
            }
          }}
        >
          载入教学示例
        </button>
      </div>
      <p>
        先按正向工艺顺序列出节点。主线与返料分开填，每行一条，支持 → 或
        -&gt;。请使用脱敏代号。
      </p>
      {(["stages", "main", "recycle"] as const).map((k) => (
        <label key={k}>
          {k === "stages" ? "工序 · 空格或逗号分隔" : labels[k] + "连接"}
          <textarea
            className={"flowInput " + k}
            required={k !== "recycle"}
            placeholder={demo[k]}
            value={value[k]}
            onChange={(e) => {
              fail("");
              onChange({ ...value, [k]: e.target.value });
            }}
          />
        </label>
      ))}
      {error && (
        <p role="alert" className="adWarn">
          {error}
        </p>
      )}
      <button className="primary">应用回路</button>
    </form>
  );
}

function Issues({ audit: a }: { audit: any }) {
  if (!a || a.ok) return null;
  const groups = [
    ["wrong_direction", "逆向主线"],
    ["broken_loops", "返料缺少正向回程"],
    ["isolated", "孤立节点"],
    ["unreachable", "入口不可达"],
    ["no_exit", "无法抵达终点"],
    ["duplicate_edges", "重复连线"],
  ];
  return (
    <div className="flowIssues" role="alert">
      <b>
        <TriangleAlert />
        暂停出图
      </b>
      {a.missing_recycle && <p>至少需要一条返料闭路</p>}
      {groups.map(([k, name]) =>
        a[k]?.length ? (
          <p key={k}>
            {name}　
            {a[k]
              .map((v: string | Pair) => (Array.isArray(v) ? v.join(" → ") : v))
              .join("、")}
          </p>
        ) : null,
      )}
    </div>
  );
}

export function CircuitReview({
  step,
  rid,
  root,
  studio,
  initial,
  demoMode,
  onSaved,
}: {
  step: any;
  rid: string;
  root: string;
  studio: string;
  initial?: any;
  demoMode: boolean;
  onSaved: () => void;
}) {
  const original = step.circuit.source as Flow;
  const [state, set] = useState<Frame>(
    initial?.inputs || { flow: original, theme: "graphite", binding: null },
  );
  const [undo, keep] = useState<Frame[]>([]);
  const [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [output, save] = useState<any>(initial);
  const [paused, pause] = useState(
    () => matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  const [large, zoom] = useState(false);
  const [kind, select] = useState<keyof typeof labels>("recycle");
  const [history, choices] = useState<any[]>([]),
    [proof, read] = useState<any>();
  const { flow, binding, theme } = state;
  const pairs = [...flow.main, ...flow.recycle];
  const base = "/api/" + studio + "runs/" + output?.rid + "/";
  const view = output?.result.data;
  const link = binding?.review;
  const audit =
    view?.audit || (flow === original && !output ? step.output : null);
  const change = (next: Partial<Frame>) => {
    keep([...undo.slice(-29), state]);
    save(undefined);
    fail("");
    set({ ...state, ...next });
  };
  useEffect(() => {
    let live = true;
    api(studio + "history?op=slurry")
      .then((items) => {
        if (live) choices(items);
      })
      .catch(() => {
        if (live) fail("无法读取物料衡算记录");
      });
    return () => {
      live = false;
    };
  }, [studio]);
  useEffect(() => {
    read(undefined);
    if (!link) return;
    let live = true;
    api(studio + "runs/" + link + "/review.json")
      .then((doc) => {
        if (!live) return;
        if (doc.demo !== demoMode || !doc.consistent)
          fail("请选同类材料且已核对一致的流股表");
        else read(doc);
      })
      .catch(() => {
        if (live) fail("无法回读流股记录，请核查权限与修订");
      });
    return () => {
      live = false;
    };
  }, [studio, link, demoMode]);
  const submit = async () => {
    wait(true);
    fail("");
    save(undefined);
    try {
      const row = await api(root + "circuit", "POST", {
        rid,
        basis: step.circuit.basis,
        ...state,
      });
      save(row);
      onSaved();
    } catch (e: any) {
      fail(e.message);
    } finally {
      wait(false);
    }
  };
  const update = (edges: Pair[]) => {
    const next = { ...flow, [kind]: edges };
    // Drop removed assignments immediately. Never silently attach a stream to a replacement.
    const kept = binding
      ? Object.fromEntries(
          Object.entries(binding.edges).filter(
            ([, pair]) =>
              pair &&
              [...next.main, ...next.recycle].some(
                ([a, b]) => a === pair[0] && b === pair[1],
              ),
          ),
        )
      : {};
    change({
      flow: next,
      binding: binding ? { ...binding, edges: kept } : null,
    });
  };
  const options = flow.stages.map((n) => <option key={n}>{n}</option>);
  return (
    <div className="ftFlow flowEditor">
      <div className="flowHeading">
        <div>
          <b>回路预览</b>
          <small>
            {flow.stages.length} 节点　{flow.main.length} 主线　
            {flow.recycle.length} 返料
          </small>
        </div>
        <button
          disabled={busy || !undo.length}
          onClick={() => {
            set(undo.at(-1)!);
            keep(undo.slice(0, -1));
            save(undefined);
            fail("");
          }}
        >
          <Undo2 />
          撤销
        </button>
      </div>
      <fieldset disabled={busy}>
        <div className="flowToolbar">
          <select
            aria-label="画布底色"
            value={theme}
            onChange={(e) =>
              change({ theme: e.target.value as Frame["theme"] })
            }
          >
            <option value="graphite">石墨灰</option>
            <option value="midnight">深海蓝</option>
          </select>
          <button
            onClick={() => {
              change({ flow: original, binding: null });
              pause(true);
            }}
          >
            回到原图
          </button>
          <button className="primary" onClick={submit}>
            <Play />
            {busy ? "正在校核" : "校核并预览"}
          </button>
        </div>
        {error && (
          <div role="alert" className="flowIssues">
            {error}
          </div>
        )}
        <Issues audit={audit} />
        {view?.audit.ok ? (
          <div className="flowReady" key={output.rid}>
            <div className="flowBar">
              <small>
                <CheckCircle2 /> 第 {output.seq} 次记录 · 内审
              </small>
              <button onClick={() => pause(!paused)}>
                {paused ? <Play /> : <Pause />}
                {paused ? "播放动效" : "静态图"}
              </button>
              <button onClick={() => zoom(!large)}>
                {large ? <ZoomOut /> : <ZoomIn />}
                {large ? "适应窗口" : "原始尺寸"}
              </button>
            </div>
            <div
              tabIndex={0}
              role="region"
              aria-label="工艺回路预览区"
              className={"flowCanvas" + (large ? " native" : "")}
            >
              <img
                alt={
                  paused
                    ? "主线与返料静态图，路径文字见下方讲稿"
                    : "主线与返料动效，路径文字见下方讲稿"
                }
                src={base + (paused ? "still" : "motion") + ".svg"}
                onError={() => fail("图稿读取失败，请检查来源权限或重新预览")}
              />
            </div>
            <div className="flowDownloads">
              {output.files.map((file: any) => (
                <a
                  key={file.name}
                  download
                  href={base + file.name + "?download=true"}
                >
                  <Download />
                  {
                    (
                      {
                        "motion.svg": "动效 SVG",
                        "still.svg": "静态 SVG",
                        "cues.json": "讲稿和题库",
                        "circuit.json": "源图与核验",
                      } as Record<string, string>
                    )[file.name]
                  }
                </a>
              ))}
            </div>
            <details>
              <summary>回程依据、讲稿与题库</summary>
              {view.audit.return_paths.map((r: any, i: number) => (
                <p key={i}>回程　{r.main.join(" → ")}</p>
              ))}
              {view.cues.map((c: any) => (
                <div className="flowCue" key={c.key}>
                  <strong>{c.screen}</strong>
                  <br />
                  {c.spoken}
                </div>
              ))}
              {view.quiz.map((q: any, i: number) => (
                <p key={i}>
                  {q.question}　{q.answer}
                </p>
              ))}
            </details>
          </div>
        ) : (
          !error &&
          audit?.ok !== false && (
            <p role="status">
              {busy
                ? "正在复算主线和返回路径…"
                : "校核后显示图稿，编辑连线将立即撤下旧图。"}
            </p>
          )
        )}
        <div className="adSwitch">
          {(["main", "recycle"] as const).map((k) => (
            <button key={k} aria-pressed={kind === k} onClick={() => select(k)}>
              {labels[k]} · {flow[k].length}
            </button>
          ))}
        </div>
        <div className="flowEdges">
          {flow[kind].map((pair, i) => (
            <div className="flowEdge" key={i}>
              {pair.map((node, j) => (
                <span key={j}>
                  {j === 1 && <ArrowRight />}
                  <select
                    aria-label={labels[kind] + (i + 1) + (j ? "终点" : "起点")}
                    value={node}
                    onChange={(e) => {
                      const edge: Pair = [...pair];
                      edge[j] = e.target.value;
                      update(flow[kind].map((v, a) => (a === i ? edge : v)));
                    }}
                  >
                    {options}
                  </select>
                </span>
              ))}
              <button
                title="反转"
                aria-label={"反转" + labels[kind] + (i + 1)}
                onClick={() =>
                  update(flow[kind].map((v, a) => (a === i ? [v[1], v[0]] : v)))
                }
              >
                <ArrowRightLeft />
              </button>
              <button
                title="删除"
                aria-label={"删除" + labels[kind] + (i + 1)}
                onClick={() => update(flow[kind].filter((_, a) => i !== a))}
              >
                <Trash2 />
              </button>
            </div>
          ))}
        </div>
        <button
          disabled={flow[kind].length >= (kind === "main" ? 500 : 100)}
          onClick={() => {
            const [a, b] = flow.stages;
            update([...flow[kind], kind === "main" ? [a, b] : [b, a]]);
          }}
        >
          <Plus />
          添加{labels[kind]}
        </button>
        <details open={!!binding}>
          <summary>关联第 17 项流股核稿</summary>
          <p>
            选择已核对一致的同修订记录。流量从原表重算，边界所有连接都需逐一对应。
          </p>
          <label>
            核稿记录
            <select
              value={link || ""}
              onChange={(e) =>
                change({
                  binding: e.target.value
                    ? { review: e.target.value, boundary: "", edges: {} }
                    : null,
                })
              }
            >
              <option value="">不标流量</option>
              {history.map((r) => (
                <option key={r.rid} value={r.rid}>
                  #{r.seq} · {r.summary}
                </option>
              ))}
            </select>
          </label>
          {binding && proof && (
            <>
              <p>
                {proof.balance.condition}　{proof.balance.start} 至{" "}
                {proof.balance.end}
              </p>
              <label>
                核算边界
                <select
                  value={binding.boundary}
                  onChange={(e) =>
                    change({
                      binding: {
                        ...binding,
                        boundary: e.target.value,
                        edges: {},
                      },
                    })
                  }
                >
                  <option value="">选择工序</option>
                  {options}
                </select>
              </label>
              {binding.boundary &&
                proof.balance.rows.map((r: any) => (
                  <label key={r.id}>
                    {r.id} · {r.direction === "in" ? "进" : "出"} · {r.kg_s}{" "}
                    kg/s
                    <select
                      value={JSON.stringify(binding.edges[r.id] || null)}
                      onChange={(e) =>
                        change({
                          binding: {
                            ...binding,
                            edges: {
                              ...binding.edges,
                              [r.id]: JSON.parse(e.target.value),
                            },
                          },
                        })
                      }
                    >
                      <option value="null">选择匹配的连线</option>
                      {pairs
                        .filter(
                          (pair) =>
                            pair[r.direction === "in" ? 1 : 0] ===
                            binding.boundary,
                        )
                        .map((pair, i) => (
                          <option key={i} value={JSON.stringify(pair)}>
                            {pair.join(" → ")}
                          </option>
                        ))}
                    </select>
                  </label>
                ))}
            </>
          )}
        </details>
      </fieldset>
    </div>
  );
}
