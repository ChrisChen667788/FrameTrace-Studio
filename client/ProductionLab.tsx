import { useState, useEffect, useRef, useMemo } from "react";
import { createPortal } from "react-dom";
import {
  Activity,
  Archive,
  ArrowDownToLine,
  ArrowLeft,
  ArrowRight,
  Box,
  Check,
  CircleAlert,
  ClipboardCheck,
  Clapperboard,
  Clock3,
  Copy,
  Download,
  Eye,
  FileCheck2,
  FlaskConical,
  FolderOpen,
  History,
  LoaderCircle,
  Play,
  RefreshCw,
  RotateCcw,
  Search,
  Star,
  X,
} from "lucide-react";
import { api, type Project } from "./model";
import {
  type LabRecord,
  type LabDraft,
  type LabStep,
  type LabCatalog,
  type LabRecipe,
  type LabHistory,
  type LabFile,
  matchLab,
  fieldsOf,
  draftOf,
  example,
  importDraft,
  changedFields,
  sameScope,
} from "./LabModel";
import { download, Field, Results, size, UploadInput } from "./LabFields";
import LabPreview from "./LabPreview";
import { WorkshopRail } from "./WorkshopRail";
import { SceneDirector } from "./SceneDirector";
import { AssemblyDirector } from "./AssemblyDirector";
import "./productionLab.css";

const pinKey = "ft.productionLab.stars.1";
function pins(): Set<number> {
  try {
    const v = JSON.parse(localStorage.getItem(pinKey) || "[]");
    return new Set(
      Array.isArray(v)
        ? v.filter((x) => Number.isInteger(x) && x >= 101 && x <= 550)
        : [],
    );
  } catch {
    return new Set();
  }
}
function saveJson(value: unknown, name: string) {
  download(
    new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }),
    name + ".json",
  );
}
type DraftState = { fields: LabDraft; answer?: LabRecord; client: string };
function initial(item: LabStep): DraftState {
  return { fields: draftOf(example(item)), client: crypto.randomUUID() };
}

function LabTask({
  p,
  item,
  recipe,
  revision,
  state,
  save,
  disabled,
  onBusy,
}: {
  p: Project;
  item: LabStep;
  recipe?: LabRecipe;
  revision: string;
  state: DraftState;
  save: (s: DraftState) => void;
  disabled: boolean;
  onBusy: (value: boolean) => void;
}) {
  const pathFor = (v: number) => "lab/" + p.pid + "/" + v;
  const tasksFor = (v: number) =>
    (item.step >= 401 ? "workshop/" : item.step >= 251 ? "plus/" : "lab/") +
    p.pid +
    "/" +
    v;
  const base = tasksFor(p.v);
  const [manifest, setManifest] = useState<{
    job: string;
    pin: string;
    lesson: boolean;
  } | null>(null);
  const [viewV, setViewV] = useState(p.v);
  const [asset, setAsset] = useState<{
    job: string;
    name: string;
    bytes: ArrayBuffer;
  } | null>(null);
  const [error, fail] = useState(""),
    [busy, wait] = useState(""),
    [history, showHistory] = useState(false),
    [list, store] = useState<LabHistory>({
      items: [],
      next: null,
      versions: [],
    });
  const [preview, inspect] = useState<LabRecord | null>(null),
    [epoch, reset] = useState(0);
  const live = useRef(true),
    params = useRef<HTMLFieldSetElement>(null),
    seq = useRef(0),
    resultPane = useRef<HTMLDivElement>(null);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      seq.current++;
    };
  }, []);
  const answer = state.answer;
  const current = preview || answer;
  useEffect(() => {
    setAsset(null);
  }, [current?.job, history]);
  const differences = useMemo(() => {
    if (!current) return [];
    try {
      return changedFields(current.inputs, fieldsOf(item, state.fields));
    } catch {
      return ["尚有无效输入"];
    }
  }, [state.fields, current, item]);
  function set(fields: LabDraft) {
    if (!live.current) return;
    save({ ...state, fields, client: crypto.randomUUID() });
    fail("");
  }
  function replace(fields: LabDraft) {
    if (!live.current) return;
    set(fields);
    reset((n) => n + 1);
  }
  async function operation(label: string, fn: () => Promise<void>) {
    if (busy) return;
    const id = ++seq.current;
    wait(label);
    onBusy(true);
    fail("");
    try {
      await fn();
    } catch (e) {
      if (live.current && id === seq.current) fail((e as Error).message);
    } finally {
      if (live.current && id === seq.current) {
        wait("");
        onBusy(false);
      }
    }
  }
  function restore(row: LabRecord) {
    if (!sameScope(p, item.step, row) || row.result.catalog !== revision) {
      fail("版本或工具已变化，请用当前样例重新填写");
      return;
    }
    save({
      fields: draftOf(row.inputs),
      client: crypto.randomUUID(),
      answer: row,
    });
    inspect(null);
    showHistory(false);
    fail("");
    reset((n) => n + 1);
  }
  async function loadHistory(before = 0, version = before ? viewV : p.v) {
    await operation("读取记录", async () => {
      const page: LabHistory = await api(
        tasksFor(version) + "/history?step=" + item.step + "&before=" + before,
      );
      setViewV(version);
      store((prev) =>
        before ? { ...page, items: [...prev.items, ...page.items] } : page,
      );
      inspect(null);
      showHistory(true);
    });
  }
  function openRow(id: string) {
    void operation("读取结果", async () => {
      const row: LabRecord = await api(pathFor(viewV) + "/runs/" + id);
      if (
        !sameScope({ pid: p.pid, v: viewV }, item.step, row) ||
        row.job !== id
      )
        throw Error("回读记录与当前任务不同");
      inspect(row);
      showHistory(false);
    });
  }
  function run() {
    if (!validTable()) return;
    void operation("运行并保存", async () => {
      const inputs = fieldsOf(item, state.fields);
      const record: LabRecord = await api(base + "/run", "POST", {
        catalog: revision,
        step: item.step,
        inputs,
        parent: answer?.job ?? null,
        client_id: state.client,
      });
      if (
        !sameScope(p, item.step, record) ||
        revision !== record.result.catalog
      )
        throw Error("工程或目录已更新，请重新复核");
      if (!live.current) return;
      save({ ...state, answer: record, client: crypto.randomUUID() });
      inspect(null);
      showHistory(false);
      requestAnimationFrame(() => {
        // A fast operator can already be entering the next tool number.
        // A delayed focus change would steal Enter from the search box.
        if (
          live.current &&
          resultPane.current &&
          !document.activeElement?.closest(".labSide")
        ) {
          resultPane.current.scrollTop = 0;
          resultPane.current.focus({ preventScroll: true });
          resultPane.current.scrollIntoView({ block: "nearest" });
        }
      });
    });
  }
  function validTable() {
    const bad = params.current?.querySelector<HTMLInputElement>(
      ".labGrid input:invalid",
    );
    if (!bad) return true;
    bad.focus();
    bad.reportValidity();
    fail((bad.getAttribute("aria-label") || "表格") + " · 请填写有效数字");
    return false;
  }
  function fetchFile(row: LabRecord, file: LabFile, display = false) {
    void operation("核对文件", async () => {
      const res = await fetch(
        "/api/" +
          pathFor(row.v) +
          "/runs/" +
          row.job +
          "/file/" +
          encodeURIComponent(file.name),
      );
      if (!res.ok) throw Error((await res.json()).detail || "无法读取文件");
      const bytes = await res.arrayBuffer();
      const digest = Array.from(
        new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
        (n) => n.toString(16).padStart(2, "0"),
      ).join("");
      if (bytes.byteLength !== file.size || digest !== file.sha256)
        throw Error("文件大小或指纹不符，已取消下载");
      if (live.current && display) {
        setAsset({ job: row.job, name: file.name, bytes });
        requestAnimationFrame(() =>
          resultPane.current
            ?.querySelector(".labPreview")
            ?.scrollIntoView({ block: "nearest" }),
        );
      } else if (live.current)
        download(
          new Blob([bytes], { type: "application/octet-stream" }),
          file.name,
        );
    });
  }
  function exportCase(row: LabRecord, lesson = false) {
    void operation(
      lesson ? "生成图表、讲稿和字幕" : "打包复演资料",
      async () => {
        const gateway = item.step >= 401 ? "/api/workshop/" : "/api/plus/";
        const url =
          gateway +
          p.pid +
          "/" +
          row.v +
          "/cases/" +
          row.job +
          "?result_sha256=" +
          row.result.result_sha256;
        const res = lesson
          ? await fetch(gateway + p.pid + "/" + row.v + "/lesson", {
              redirect: "error",
              method: "POST",
              headers: {
                "Content-Type": "application/json",
                "x-frametrace": "local",
              },
              body: JSON.stringify({
                catalog: revision,
                recipe: recipe?.id,
                job: row.job,
                result_sha256: row.result.result_sha256,
              }),
            })
          : await fetch(url, { redirect: "error" });
        if (!res.ok) throw Error((await res.json()).detail || "无法读取复演包");
        const bytes = await res.arrayBuffer();
        const pin = res.headers.get("X-Manifest-SHA256") || "";
        const hash = Array.from(
          new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
          (n) => n.toString(16).padStart(2, "0"),
        ).join("");
        if (
          !/^[0-9a-f]{64}$/.test(pin) ||
          hash !== res.headers.get("X-Content-SHA256")
        )
          throw Error("复演包指纹不符，已停止下载");
        if (live.current) {
          setManifest({ job: row.job, pin, lesson });
          download(
            new Blob([bytes], { type: "application/zip" }),
            (lesson ? "FT-lesson-" : "FT-") +
              item.step +
              "-" +
              row.job.slice(0, 8) +
              ".zip",
          );
        }
      },
    );
  }
  function exportReport(row: LabRecord) {
    void operation("复核授权", async () => {
      const check: LabRecord = await api(pathFor(row.v) + "/runs/" + row.job);
      if (
        !sameScope({ pid: p.pid, v: row.v }, item.step, check) ||
        check.job !== row.job ||
        row.result.result_sha256 !== check.result.result_sha256
      )
        throw Error("记录已变化，已停止导出");
      saveJson(check.result, "FT-" + item.step + "-" + row.job.slice(0, 8));
    });
  }
  const lock = disabled || !!busy;
  return (
    <div className="labTask">
      <header>
        <div>
          <small>
            {item.group}　/　#{item.step}
          </small>
          <h2>{item.title}</h2>
          <p>{item.goal}</p>
        </div>
        <button
          disabled={lock}
          aria-pressed={history}
          onClick={() => (history ? showHistory(false) : void loadHistory())}
        >
          <History />
          运行记录
        </button>
      </header>
      {error && (
        <div className="labError" role="alert">
          <CircleAlert />
          {error}
          <button onClick={() => fail("")} aria-label="关闭错误">
            <X />
          </button>
        </div>
      )}
      <div className="labSplit">
        <div className="labInputs">
          <div className="labBar">
            <h3>输入参数</h3>
            <button
              type="button"
              title="恢复样例输入，保留运行记录"
              disabled={lock}
              onClick={() => replace(initial(item).fields)}
            >
              <RotateCcw />
              恢复样例
            </button>
          </div>
          {(item.step === 401 || item.step === 404) && (
            <SceneDirector step={item.step} key={item.step} />
          )}
          {(item.step === 461 || item.step === 477) && (
            <AssemblyDirector step={item.step} key={item.step} />
          )}
          <fieldset disabled={lock} key={epoch} ref={params}>
            {item.fields.map((f) => (
              <Field
                key={f.key}
                field={f}
                text={state.fields[f.key]}
                set={(s) => set({ ...state.fields, [f.key]: s })}
                fail={fail}
              />
            ))}
            <div className="labBar">
              <UploadInput
                load={(s) => replace(importDraft(item, s))}
                fail={fail}
              />
              <button
                type="button"
                onClick={() => {
                  try {
                    if (!validTable()) return;
                    saveJson(
                      fieldsOf(item, state.fields),
                      "FT-" + item.step + "-input",
                    );
                  } catch (e) {
                    fail((e as Error).message);
                  }
                }}
              >
                <Download />
                保存输入
              </button>
            </div>
          </fieldset>
          <details className="labCriteria">
            <summary>查看验收和反例</summary>
            <p>
              <Check />
              {item.acceptance}
            </p>
            <p>
              <CircleAlert />
              {item.negative}
            </p>
          </details>
        </div>
        <div
          className="labResult"
          aria-label="输出与记录"
          role="region"
          tabIndex={-1}
          ref={resultPane}
        >
          {history ? (
            <>
              <div className="labBar">
                <h3>运行记录</h3>
                <select
                  disabled={lock}
                  aria-label="记录所属修订"
                  value={viewV}
                  onChange={(e) => void loadHistory(0, Number(e.target.value))}
                >
                  {[...new Set([p.v, ...list.versions])].map((v) => (
                    <option key={v} value={v}>
                      R{v}
                      {v === p.v ? " · 当前" : " · 只读"}
                    </option>
                  ))}
                </select>
                <button disabled={lock} onClick={() => showHistory(false)}>
                  <ArrowLeft />
                  返回结果
                </button>
              </div>
              {list.items.length === 0 ? (
                <p>本修订还没有运行记录。</p>
              ) : (
                list.items.map((row) => (
                  <button
                    className="labPast"
                    disabled={lock}
                    key={row.job}
                    onClick={() => openRow(row.job)}
                  >
                    <Clock3 />
                    <span>
                      #{row.id} · {row.origin === "example" ? "样例" : "自填"}
                      <small>
                        {row.stamp} UTC · {size(row.bytes)}
                      </small>
                    </span>
                    <ArrowRight />
                  </button>
                ))
              )}
              {list.next !== null && (
                <button
                  onClick={() => void loadHistory(list.next!)}
                  disabled={lock}
                >
                  更早记录
                </button>
              )}
            </>
          ) : current ? (
            <>
              <div className="labBar">
                <h3>{preview ? "历史结果 · R" + current.v : "本次结果"}</h3>
                <span className="labBadge">
                  {current.origin === "example" ? "样例输入" : "自填输入"}
                </span>
              </div>
              <p className="labSummary" aria-live="polite">
                {current.result.summary}
              </p>
              {item.step === 461 && (
                <WorkshopRail key={current.job} data={current.result.data} />
              )}
              {recipe &&
                current.v === p.v &&
                !differences.length &&
                current.result.catalog === revision && (
                  <section className="labRecipe">
                    <strong>{recipe.title}</strong>
                    <p>
                      复算当前记录，联动生成
                      {recipe.id === "part" ? "尺寸动效" : "数据图"}
                      、讲稿和字幕。
                    </p>
                    <div className="labBar">
                      {current.result.files
                        .filter((f) => f.name === "brief.svg")
                        .map((f) => (
                          <button
                            key={f.name}
                            disabled={lock}
                            onClick={() => fetchFile(current, f, true)}
                          >
                            <Eye />
                            图表预览
                          </button>
                        ))}
                      <button
                        disabled={lock}
                        onClick={() => exportCase(current, true)}
                      >
                        <Clapperboard />
                        下载讲解素材包
                      </button>
                    </div>
                  </section>
                )}
              {differences.length > 0 && (
                <div className="labWarn">
                  当前输入与此结果不同 · {differences.join("、")}
                </div>
              )}
              {preview && answer && preview.job !== answer.job && (
                <div className="labWarn">
                  与本次结果的差异字段 ·{" "}
                  {changedFields(answer.result.data, preview.result.data).join(
                    "、",
                  ) || "无"}
                </div>
              )}
              {(preview || differences.length > 0) && (
                <div className="labBar">
                  {current.v === p.v && current.result.catalog === revision ? (
                    <button
                      type="button"
                      disabled={lock}
                      onClick={() => restore(current)}
                    >
                      <Copy />
                      复用这次输入
                    </button>
                  ) : (
                    <small>历史修订或旧工具 · 仅可回看</small>
                  )}
                  {preview && (
                    <button onClick={() => inspect(null)}>
                      <ArrowLeft />
                      退出回看
                    </button>
                  )}
                </div>
              )}
              {current.result.warnings.map((w, i) => (
                <div key={i} className="labWarn">
                  <CircleAlert />
                  {w}
                </div>
              ))}
              <div className="labFiles">
                {current.result.files.map((file) => (
                  <div className="labFilePair" key={file.name}>
                    <button
                      disabled={lock}
                      title={file.sha256}
                      onClick={() => fetchFile(current, file)}
                    >
                      <ArrowDownToLine />
                      <span>{file.name}</span>
                      <small>{size(file.size)}</small>
                    </button>
                    <button
                      aria-label={"预览 " + file.name}
                      title="预览"
                      disabled={lock}
                      onClick={() => fetchFile(current, file, true)}
                    >
                      <Eye />
                      预览
                    </button>
                  </div>
                ))}
                <button disabled={lock} onClick={() => exportReport(current)}>
                  <FileCheck2 />
                  下载核稿报告<small>JSON</small>
                </button>
                <button disabled={lock} onClick={() => exportCase(current)}>
                  <Archive />
                  下载完整复演包<small>ZIP</small>
                </button>
                {manifest?.job === current.job && (
                  <div className="labPin" role="status">
                    {manifest.lesson
                      ? "讲解包 index.json"
                      : "复演包 manifest.json"}{" "}
                    · 请单独保留指纹
                    <code>{manifest.pin}</code>
                  </div>
                )}
              </div>
              {asset && asset.job === current.job && (
                <LabPreview
                  key={asset.name}
                  name={asset.name}
                  bytes={asset.bytes}
                  close={() => setAsset(null)}
                />
              )}
              <Results data={current.result.data} />
              <details className="labCriteria">
                <summary>来源与指纹</summary>
                <p>{current.stamp} UTC</p>
                <p>
                  输入 SHA-256
                  <br />
                  {current.result.input_sha256}
                </p>
                <p>
                  输出 SHA-256
                  <br />
                  {current.result.result_sha256}
                </p>
                <p>上次记录　{current.parent || "无"}</p>
              </details>
            </>
          ) : (
            <>
              <h3>核稿依据</h3>
              <section className="labHint">
                <ClipboardCheck />
                <h4>验收条件</h4>
                <p>{item.acceptance}</p>
              </section>
              <section className="labHint caution">
                <CircleAlert />
                <h4>重点排查</h4>
                <p>{item.negative}</p>
              </section>
              <p className="labInfo">
                <FolderOpen />
                可用样例试跑。原始输入与结果将保存在本机当前修订中。请先脱敏并核实素材许可。
              </p>
            </>
          )}
        </div>
      </div>
      <footer>
        <small>
          {busy ? (
            <>
              <LoaderCircle className="labSpin" />
              {busy}…
            </>
          ) : (
            <>
              <Activity />
              本机核稿 · 不自动外发或签收
            </>
          )}
        </small>
        <button
          className="labRun"
          disabled={lock || !!preview}
          title={preview ? "请先退出回看或复用输入" : undefined}
          onClick={run}
        >
          <Play />
          运行并保存
        </button>
      </footer>
    </div>
  );
}

export default function ProductionLab({
  p,
  close,
  disabled,
}: {
  p: Project;
  close: () => void;
  disabled: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null),
    search = useRef<HTMLInputElement>(null);
  const [cat, load] = useState<LabCatalog>(),
    [plus, loadPlus] = useState<LabCatalog>(),
    [workshop, loadWorkshop] = useState<LabCatalog>(),
    [edition, setEdition] = useState<"all" | "base" | "plus" | "workshop">(
      "all",
    ),
    [failure, fail] = useState(""),
    [attempt, retry] = useState(0);
  const [stars, pin] = useState(pins),
    [q, filter] = useState(""),
    [group, chooseGroup] = useState(""),
    [only, starred] = useState(false);
  const [active, choose] = useState(p.data.kind === "cad" ? 101 : 151),
    [busy, block] = useState(false);
  const [menu, browse] = useState(false);
  const drafts = useRef(new Map<number, DraftState>());
  const [, redraw] = useState(0);
  useEffect(() => {
    const d = dialog.current!;
    d.showModal();
    return () => d.close();
  }, []);
  useEffect(() => {
    let dead = false;
    fail("");
    Promise.all([
      api("lab/catalog"),
      api("plus/catalog").catch(() => undefined),
      api("workshop/catalog").catch(() => undefined),
    ])
      .then(([c, extra, advanced]) => {
        if (!dead) {
          load(c);
          loadPlus(extra);
          loadWorkshop(advanced);
        }
      })
      .catch((e) => {
        if (!dead) fail(e.message);
      });
    return () => {
      dead = true;
    };
  }, [attempt]);
  const all = useMemo(
    () => [
      ...(cat?.items || []),
      ...(plus?.items || []),
      ...(workshop?.items || []),
    ],
    [cat, plus, workshop],
  );
  const scenes = [...(plus?.recipes || []), ...(workshop?.recipes || [])];
  const catalog =
    edition === "all"
      ? all
      : edition === "workshop"
        ? workshop?.items || []
        : edition === "plus"
          ? plus?.items || []
          : cat?.items || [];
  const visible = useMemo(
    () => matchLab(catalog, q, group, only ? stars : undefined),
    [catalog, q, group, stars, only],
  );
  const item = all.find((row) => row.step === active);
  const fresh = useMemo(() => (item ? initial(item) : undefined), [item]);
  useEffect(() => {
    if (cat)
      dialog.current
        ?.querySelector<HTMLElement>(".labRow[data-active=true]")
        ?.scrollIntoView({ block: "nearest" });
  }, [cat, menu, active, edition]);
  function save(state: DraftState) {
    drafts.current.set(active, state);
    redraw((x) => x + 1);
  }
  function pick(n: number) {
    if (!busy) {
      choose(n);
      browse(false);
    }
  }
  function cancel() {
    if (busy) return;
    if (
      cat &&
      Array.from(drafts.current.entries()).some(([step, state]) => {
        const f = all.find((r) => r.step === step)!;
        try {
          return (
            changedFields(
              fieldsOf(f, state.fields),
              state.answer?.inputs || example(f),
            ).length > 0
          );
        } catch {
          return true;
        }
      }) &&
      !window.confirm("还有未运行的输入。关闭后仅保留已保存的记录，确定关闭？")
    )
      return;
    close();
  }
  function toggle(n: number) {
    const draft = new Set(stars);
    if (draft.has(n)) draft.delete(n);
    else draft.add(n);
    pin(draft);
    try {
      localStorage.setItem(pinKey, JSON.stringify(Array.from(draft)));
    } catch {
      /* Session-only pins. */
    }
  }
  return createPortal(
    <dialog
      ref={dialog}
      className="ftLab"
      aria-label="制作实验室"
      onCancel={(e) => {
        e.preventDefault();
        cancel();
      }}
      onKeyDown={(e) => {
        if (e.nativeEvent.isComposing) return;
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
          e.preventDefault();
          browse(true);
          requestAnimationFrame(() => search.current?.focus());
        }
      }}
    >
      <header className="labTop">
        <h1>
          <FlaskConical />
          制作实验室
        </h1>
        <span>{p.data.title}</span>
        <code>R{p.v}</code>
        <a className="cgLaunch" href="/cg/index.html" target="_blank" rel="noopener" aria-label="打开工业 CG 审片台（新窗口）">
          CG 审片
        </a>
        <button
          className="labMobile"
          onClick={() => browse(!menu)}
          disabled={busy}
          aria-expanded={menu}
        >
          <Search />
          {menu ? "返回参数" : "切换工具"}
        </button>
        <button aria-label="关闭制作实验室" disabled={busy} onClick={cancel}>
          <X />
        </button>
      </header>
      {!cat || !item ? (
        <div className="labLoad" role="status">
          {failure ? (
            <>
              {failure}
              <button onClick={() => retry((i) => i + 1)}>
                <RefreshCw />
                重新加载
              </button>
            </>
          ) : (
            <>正在加载制作工具…</>
          )}
        </div>
      ) : (
        <div className="labBody" data-menu={menu}>
          <div className="labSide">
            {(plus || workshop) && (
              <div className="labEdition" role="group" aria-label="工具范围">
                {(["all", "base", "plus", "workshop"] as const).map((key) => (
                  <button
                    key={key}
                    aria-pressed={edition === key}
                    disabled={
                      busy ||
                      (key === "plus" && !plus) ||
                      (key === "workshop" && !workshop)
                    }
                    onClick={() => {
                      setEdition(key);
                      chooseGroup("");
                      filter("");
                      starred(false);
                      if (key !== "all")
                        choose(
                          { base: 101, plus: 251, workshop: 401 }[key] +
                            ((active - 101) % 150),
                        );
                    }}
                  >
                    {
                      {
                        all: "全部",
                        base: "基础",
                        plus: "进阶",
                        workshop: "工坊",
                      }[key]
                    }
                  </button>
                ))}
              </div>
            )}
            {(!plus || !workshop) && (
              <button onClick={() => retry((x) => x + 1)}>
                {plus ? "工坊" : "进阶"}工具未加载 · 重试
              </button>
            )}
            {!!scenes.length && (
              <select
                aria-label="快速进入讲解流程"
                disabled={busy}
                value=""
                onChange={(e) => {
                  const step = Number(e.target.value);
                  if (!step) return;
                  setEdition(step >= 401 ? "workshop" : "plus");
                  filter("");
                  chooseGroup("");
                  starred(false);
                  pick(step);
                }}
              >
                <option value="">讲解流程 · 选择场景</option>
                {scenes.map((r) => (
                  <option key={r.step} value={r.step}>
                    {r.title}
                  </option>
                ))}
              </select>
            )}
            <div className="labSearch">
              <Search />
              <input
                ref={search}
                placeholder="查找工具或编号"
                aria-label="查找制作工具"
                value={q}
                onChange={(e) => filter(e.target.value)}
                onKeyDown={(e) => {
                  if (
                    e.key === "Enter" &&
                    !e.nativeEvent.isComposing &&
                    visible[0]
                  )
                    pick(visible[0].step);
                }}
              />
              {q && (
                <button aria-label="清空搜索" onClick={() => filter("")}>
                  <X />
                </button>
              )}
            </div>
            <div className="labBar">
              <select
                value={group}
                onChange={(e) => chooseGroup(e.target.value)}
                aria-label="工具分组"
              >
                <option value="">全部分组 · {catalog.length}</option>
                {Array.from(new Set(catalog.map((t) => t.family))).map(
                  (fam) => (
                    <optgroup key={fam} label={fam}>
                      {Array.from(
                        new Set(
                          catalog
                            .filter((t) => t.family === fam)
                            .map((t) => t.group),
                        ),
                      ).map((g) => (
                        <option key={g} value={g}>
                          {g}
                        </option>
                      ))}
                    </optgroup>
                  ),
                )}
              </select>
              <button
                aria-label="只看收藏"
                aria-pressed={only}
                onClick={() => starred(!only)}
              >
                <Star fill={only ? "currentColor" : "none"} />
              </button>
            </div>
            <nav aria-label="制作工具列表" key={edition + q + group + only}>
              {visible.map((f, i) => {
                const Icon =
                  (f.step - 101) % 150 < 50
                    ? Box
                    : (f.step - 101) % 150 < 100
                      ? Clapperboard
                      : ClipboardCheck;
                return (
                  <div key={f.step}>
                    {visible[i - 1]?.group !== f.group && (
                      <h3>
                        <Icon />
                        {f.group}
                      </h3>
                    )}
                    <div className="labRow" data-active={active === f.step}>
                      <button
                        type="button"
                        title={f.goal}
                        aria-current={active === f.step}
                        disabled={busy}
                        onClick={() => pick(f.step)}
                      >
                        <code>{f.step}</code>
                        {f.title}
                      </button>
                      <button
                        aria-label={
                          (stars.has(f.step) ? "取消收藏" : "收藏") + f.title
                        }
                        aria-pressed={stars.has(f.step)}
                        onClick={() => toggle(f.step)}
                      >
                        <Star
                          fill={stars.has(f.step) ? "currentColor" : "none"}
                        />
                      </button>
                    </div>
                  </div>
                );
              })}
              {!visible.length && (
                <p>
                  没有匹配项。
                  <button
                    onClick={() => {
                      filter("");
                      chooseGroup("");
                      starred(false);
                    }}
                  >
                    清除筛选
                  </button>
                </p>
              )}
            </nav>
          </div>
          <LabTask
            key={item.step}
            recipe={scenes.find((r) => r.step === item.step)}
            p={p}
            item={item}
            revision={
              item.step >= 401
                ? workshop!.revision
                : item.step >= 251
                  ? plus!.revision
                  : cat.revision
            }
            disabled={disabled}
            onBusy={block}
            save={save}
            state={drafts.current.get(active) || fresh!}
          />
        </div>
      )}
    </dialog>,
    document.body,
  );
}
