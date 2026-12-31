import { ReviewPins, useMasterProof } from "./ReviewPins";
import { Audience, navigateSections } from "./Revision";
import { useEffect, useState, useRef } from "react";
import {
  BookOpen,
  Check,
  ClipboardCheck,
  Download,
  FileInput,
  FileSearch,
  MessageSquare,
  Search,
  X,
  RefreshCcw,
  ShieldCheck,
  CircleAlert,
  CircleCheck,
  Inbox,
  MessageSquarePlus,
  Trash2,
} from "lucide-react";
import { api, Data, fileURL, labels, Project } from "./model";
import "./handoff.css";

type Props = {
  p: Project;
  d: Data;
  locked: boolean;
  open: (id: string) => void;
};
type Tab = "receive" | "issues" | "deliver" | "course";
type Action = { id: number; at: string; note: string; type: string };
type Issue = {
  id: number;
  at: string;
  level: string;
  target: string;
  value?: number;
  absolute?: number;
  text: string;
  latest: number;
  changes: Action[];
  closed: boolean;
};
type RecordSet = {
  issues: Issue[];
  block: string[];
  flags: string[];
  artifact: string;
  sequence: number;
  today: string;
  questions: { id: number; shot: string; prompt: string; answer: string }[];
  source?: { original: string };
  relink: boolean;
  review?: { id: number; reviewer: string; audience: string; until: string };
  photo: boolean;
  exports: { at: string; image: string }[];
};
const save = (file: Blob, name: string) => {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
};
async function binary(path: string, json?: object) {
  const response = await fetch(
    "/api/" + path,
    json
      ? {
          method: "POST",
          headers: {
            "x-frametrace": "local",
            "content-type": "application/json",
          },
          body: JSON.stringify(json),
        }
      : {},
  );
  if (!response.ok) throw Error((await response.json()).detail || "下载失败");
  return { blob: await response.blob(), headers: response.headers };
}
function localTime(time: string) {
  return new Date(time.replace(" ", "T") + "Z").toLocaleString();
}

export default function Handoff(props: Props) {
  return <Desk key={props.p.pid + "-" + props.p.v} {...props} />;
}

function Desk({ p, locked, open }: Props) {
  const code = "handoff/" + p.pid + "/" + p.v,
    film = p.data.kind === "film";
  const [tab, select] = useState<Tab>(p.report ? "issues" : "receive"),
    [busy, setBusy] = useState(false);
  const [message, notify] = useState(""),
    [failure, warn] = useState("");
  const [record, set] = useState<RecordSet>();
  const [incoming, choose] = useState<File>(),
    [verified, show] = useState<any>();
  const [audience, forUse] = useState("internal");
  const [accepted, allow] = useState(false);
  const [image, preview] = useState<{ url: string; key: string }>();
  const [fingerprint, keep] = useState("");
  const [notes, note] = useState<Record<number, string>>({});
  const opts: string[] = film
    ? p.data.shots.map((x) => x.id)
    : Object.keys(p.data.params).filter((x) => !["kind", "unit"].includes(x));
  const [target, point] = useState(opts[0]),
    [filter, mode] = useState("open");
  const [frame, seek] = useState("0");
  const [severity, setSeverity] = useState("normal");
  const clip = p.report?.shots?.find((s: any) => s.id === target);
  const validFrame =
    !!clip &&
    frame !== "" &&
    Number.isInteger(Number(frame)) &&
    Number(frame) >= 0 &&
    Number(frame) < clip.end_frame - clip.start_frame;
  const player = useRef<HTMLVideoElement>(null);
  const proof = useMasterProof(
    p,
    film && tab === "issues" && !!record?.artifact,
  );
  const box = useRef<HTMLDivElement>(null);
  const [issueText, edit] = useState("");
  const frozen = busy || locked;
  const refresh = async () => {
    const data = await api(code);
    set(data);
    allow(false);
  };
  const run = async (job: () => Promise<void>, label = "") => {
    setBusy(true);
    notify("");
    warn("");
    try {
      await job();
      notify(label);
    } catch (e) {
      warn(e instanceof Error ? e.message : "操作未完成");
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    run(refresh);
  }, [p.status]);
  useEffect(
    () => () => {
      if (image) URL.revokeObjectURL(image.url);
    },
    [image],
  );
  const post = async (suffix: string, data: object) => {
    await api(code + suffix, "POST", data);
    await refresh();
  };
  const getFile = async (suffix: string, name: string) => {
    const result = await binary(code + suffix);
    save(result.blob, name);
    return result.headers;
  };
  const selected = (n: Tab, label: string, icon: React.ReactNode) => (
    <button
      disabled={busy}
      type="button"
      onClick={() => {
        select(n);
        if (n !== "deliver") allow(false);
        notify("");
        warn("");
        if (box.current) box.current.scrollTop = 0;
      }}
      aria-pressed={n === tab}
    >
      {icon}
      {label}
    </button>
  );
  const fileField = (f: File) => {
    const form = new FormData();
    form.set("file", f);
    return form;
  };
  const inspect = (f?: File) => {
    choose(f);
    show(undefined);
    if (f) {
      if (f.size > 40 * 1024 ** 2) {
        notify("");
        warn("文件超过 40 MiB。请压缩或拆分后重新选择。");
        return;
      }
      run(async () => {
        show(await api("handoff/inspect", "POST", fileField(f)));
      });
    }
  };
  function jump(n: number) {
    if (!player.current) return;
    player.current.pause();
    player.current.currentTime = (n + 0.5) / p.report.fps;
    player.current.scrollIntoView({ block: "nearest" });
  }
  const noMedia = record ? (
    <article className="ho-empty">
      <Inbox />
      <h3>本版还没有可复核的成品</h3>
      <p>生成当前版本后可复核、登记意见及准备交付。也可以先核验收到的文件。</p>
      <button
        disabled={busy}
        onClick={() => {
          select("receive");
          notify("");
          warn("");
        }}
      >
        <FileInput />
        前往收件
      </button>
    </article>
  ) : null;
  const blocking =
    record?.issues.filter((x) => !x.closed && x.level === "blocker").length ??
    0;
  const [query, find] = useState("");
  const queryRef = useRef<HTMLInputElement>(null);
  const scopedIssues =
    record?.issues.filter(
      (x) =>
        filter === "all" ||
        (filter === "blocker"
          ? !x.closed && x.level === "blocker"
          : x.closed === (filter === "closed")),
    ) ?? [];
  const terms = query.normalize("NFKC").toLowerCase().trim().split(/\s+/);
  const visibleIssues = query.trim()
    ? scopedIssues.filter((x) => {
        const content = [
          "#" + x.id,
          labels[x.target],
          x.target,
          x.text,
          ...x.changes.map((change) => change.note),
        ]
          .join(" ")
          .normalize("NFKC")
          .toLowerCase();
        return terms.every((term) => content.includes(term));
      })
    : scopedIssues;
  const openIssues = record?.issues.filter((x) => !x.closed).length ?? 0;
  const blocked = record?.block ?? [];
  const [drawingMissing, setDrawingMissing] = useState(false);
  const [enlarged, enlarge] = useState(false);
  const issueList = useRef<HTMLDivElement>(null);
  const canExport =
    !!record?.review && !blocked.length && !!record?.photo && !!image?.key;
  function showIssues(type: string) {
    select("issues");
    allow(false);
    mode(type);
    find("");
    warn("");
    notify("");
    requestAnimationFrame(() => issueList.current?.focus());
  }
  return (
    <section className="ho" aria-label="项目交接">
      <div
        className="ho-tabs"
        role="group"
        aria-label="交接环节"
        onKeyDown={navigateSections}
      >
        {selected("receive", "收件", <FileInput />)}
        {selected("issues", "复核", <MessageSquare />)}
        {selected("deliver", "交付", <ShieldCheck />)}
        {film && selected("course", "课程", <BookOpen />)}
        <button
          aria-label="刷新交接记录"
          title="刷新交接记录"
          disabled={busy}
          onClick={() => run(refresh, "交接记录已刷新")}
        >
          <RefreshCcw className={busy ? "spin" : undefined} />
        </button>
      </div>
      {(failure || message || busy) && (
        <div
          role={failure ? "alert" : "status"}
          className={failure ? "ho-err" : "ho-info"}
        >
          {failure ? (
            <CircleAlert />
          ) : busy ? (
            <RefreshCcw className="spin" />
          ) : (
            <CircleCheck />
          )}
          {failure || (busy ? "正在核对本机文件…" : message)}
        </div>
      )}
      <div className="ho-inner" ref={box}>
        <div className="ho-top ho-heading">
          <span>
            {p.data.title} · R{p.v}
          </span>
          <small data-ready={!!record?.artifact && !record.relink && !locked}>
            {!record
              ? busy
                ? "正在读取"
                : "记录不可用"
              : locked
                ? "只读已存版本"
                : record?.relink
                  ? "缺图待连"
                  : record?.artifact
                    ? "已校验主件"
                    : "未生成"}
          </small>
        </div>
        {record?.artifact && (tab === "issues" || tab === "deliver") && (
          <div className="ho-brief" role="group" aria-label="本版复核进度">
            <button disabled={busy} onClick={() => showIssues("open")}>
              <MessageSquare />
              待处理 <b>{openIssues}</b>
            </button>
            <button
              data-alert={blocking > 0}
              disabled={busy}
              onClick={() => showIssues("blocker")}
            >
              <CircleAlert />
              阻断交付 <b>{blocking}</b>
            </button>
            <button
              disabled={busy}
              onClick={() => {
                select("deliver");
                warn("");
                notify("");
                if (box.current) box.current.scrollTop = 0;
              }}
            >
              <ClipboardCheck />
              本地自检{" "}
              <b>
                {blocked.length
                  ? "待处理"
                  : record.review
                    ? "已记录"
                    : "未记录"}
              </b>
            </button>
          </div>
        )}
        {!record && !busy && failure && (
          <article className="ho-empty">
            <CircleAlert />
            <h3>交接记录未能载入</h3>
            <button onClick={() => run(refresh)}>
              <RefreshCcw />
              重新加载
            </button>
          </article>
        )}
        {tab === "receive" && (
          <>
            {record?.source && (
              <article>
                <h3>来源工程</h3>
                <code>{record.source.original}</code>
                {record.relink ? (
                  <>
                    <p>
                      原包未附对照图。请选择原先上传的图片。系统核对缩略代理摘要，保留本版标注坐标。修改参数前完成此步。
                    </p>
                    <label>
                      重连原图
                      <input
                        type="file"
                        disabled={frozen}
                        accept=".jpg,.jpeg,.png,.webp"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          e.target.value = "";
                          if (f)
                            run(async () => {
                              const r = await api(
                                code + "/relink",
                                "POST",
                                fileField(f),
                              );
                              open(r.pid);
                            });
                        }}
                      />
                    </label>
                  </>
                ) : (
                  <p>项目已独立接管。来件代码、审批结论和旧成品状态未导入。</p>
                )}
              </article>
            )}
            <article>
              <h3>
                <FileSearch />
                收件核验
              </h3>
              <p>
                仅接收可信来源的本机文件。上传上限 40
                MiB。代码包只读核验，清单一致不能证明来源真实。
              </p>
              <label>
                选择工程 ZIP、MP4 或 Markdown
                <input
                  type="file"
                  accept=".zip,.mp4,.md"
                  disabled={busy}
                  onChange={(e) => inspect(e.target.files?.[0])}
                />
              </label>
              {verified && incoming && (
                <div className="ho-result">
                  <h3>
                    <Check />
                    {verified.kind === "bundle"
                      ? "清单一致 · " + verified.title
                      : verified.kind === "movie"
                        ? "已识别视频轨 · 可预览"
                        : "已识别讲稿 · 可核稿"}
                  </h3>
                  <small>
                    {incoming.name} · {verified.size.toLocaleString()} B
                  </small>
                  <code>{verified.sha256}</code>
                  {verified.kind === "movie" && (
                    <>
                      <p>
                        {verified.width} × {verified.height} · {verified.codec}{" "}
                        · {verified.seconds} 秒。无分镜工程，无法直接改镜。
                      </p>
                      <Incoming file={incoming} />
                    </>
                  )}
                  {verified.kind === "script" && (
                    <>
                      <p>
                        共 {verified.characters}{" "}
                        字，以下仅展示开头。可从新建项目导入全文。
                      </p>
                      <blockquote>{verified.preview}</blockquote>
                    </>
                  )}
                  {verified.kind === "bundle" && (
                    <>
                      <details>
                        <summary>
                          {verified.items.length} 个文件 · {verified.assets}{" "}
                          个嵌入素材
                        </summary>
                        {verified.items.map((n: string) => (
                          <code key={n}>{n}</code>
                        ))}
                      </details>
                      {verified.missing_reference && (
                        <p className="ho-warn">
                          需另行重连对照图，导入后再提供原件。
                        </p>
                      )}
                      <p>
                        仅将参数、分镜与引用素材恢复为独立项目。不会运行包内脚本。
                      </p>
                      <button
                        disabled={frozen}
                        className="primary"
                        onClick={() =>
                          run(async () => {
                            const body = fileField(incoming);
                            body.set("expected", verified.sha256);
                            const data = await api(
                              "handoff/import",
                              "POST",
                              body,
                            );
                            open(data.pid);
                          })
                        }
                      >
                        <FileInput />
                        建立独立副本
                      </button>
                    </>
                  )}
                </div>
              )}
            </article>
          </>
        )}
        {tab === "issues" &&
          (record?.artifact ? (
            <>
              <article className={"ho-compose" + (enlarged ? " ho-wide" : "")}>
                <h3>
                  <MessageSquarePlus />
                  提出复核意见
                </h3>
                {!film && (
                  <figure>
                    {drawingMissing ? (
                      <p role="alert">未能读取本版图纸，请核对工程文件。</p>
                    ) : (
                      <button
                        type="button"
                        aria-label={enlarged ? "恢复图纸大小" : "放大图纸"}
                        aria-pressed={enlarged}
                        onClick={() => enlarge((v) => !v)}
                      >
                        <img
                          src={fileURL(p, "drawing.svg")}
                          alt={p.data.title + "标称尺寸图"}
                          onError={() => setDrawingMissing(true)}
                        />
                      </button>
                    )}
                    <figcaption>
                      R{p.v} 标称尺寸图
                      {!drawingMissing &&
                        (enlarged ? " · 点击恢复" : " · 点击放大")}
                    </figcaption>
                  </figure>
                )}
                {film && p.report && (
                  <ReviewPins
                    proof={proof}
                    project={p}
                    frames={p.report.frames}
                    fps={p.report.fps}
                    target="master"
                    media={player}
                    view="交接"
                    seek={(f) => {
                      const shot = p.report.shots.find(
                        (x: any) => f >= x.start_frame && f < x.end_frame,
                      );
                      if (shot) {
                        point(shot.id);
                        seek(String(f - shot.start_frame));
                        jump(f);
                      }
                    }}
                  />
                )}
                {film && (
                  <video
                    aria-label="批注定位预览"
                    ref={player}
                    controls
                    src={proof.src}
                    preload="metadata"
                  />
                )}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const form = new FormData(e.currentTarget);
                    run(async () => {
                      await post("/issues", {
                        target,
                        frame: film ? Number(frame) : 0,
                        level: form.get("level"),
                        text: issueText,
                      });
                      edit("");
                      setSeverity("normal");
                      mode("open");
                      find("");
                    }, "意见已记录");
                  }}
                >
                  <div className="ho-grid">
                    <label>
                      {film ? "镜号" : "尺寸"}
                      <select
                        disabled={frozen}
                        value={target}
                        onChange={(e) => {
                          point(e.target.value);
                          seek("0");
                        }}
                      >
                        {opts.map((k, i) => (
                          <option value={k} key={k}>
                            {film
                              ? k + " · " + p.data.shots[i].title
                              : (labels[k] || k) + " · " + p.data.params[k]}
                          </option>
                        ))}
                      </select>
                    </label>
                    {film && clip && (
                      <label>
                        镜内帧 0–{clip.end_frame - clip.start_frame - 1}
                        <input
                          disabled={frozen}
                          required
                          type="number"
                          min={0}
                          max={clip.end_frame - clip.start_frame - 1}
                          value={frame}
                          onChange={(e) => seek(e.target.value)}
                        />
                      </label>
                    )}
                    <label>
                      等级
                      <select
                        disabled={frozen}
                        name="level"
                        value={severity}
                        onChange={(e) => setSeverity(e.target.value)}
                      >
                        <option value="normal">一般</option>
                        <option value="blocker">阻断交付</option>
                      </select>
                    </label>
                  </div>
                  {!film && (
                    <div className="ho-selection">
                      {labels[target] || target}{" "}
                      <strong>
                        {p.data.params[target]}{" "}
                        {["hole_count", "rows"].includes(target) ? "个" : "mm"}
                      </strong>
                    </div>
                  )}
                  {film && clip && !validFrame && (
                    <p role="alert" className="ho-warn">
                      请输入 0 至 {clip.end_frame - clip.start_frame - 1}{" "}
                      之间的整数帧号。
                    </p>
                  )}
                  {severity === "blocker" && (
                    <p className="ho-warn" role="status">
                      登记后需关闭此意见，方可继续交付自检。
                    </p>
                  )}
                  <label>
                    <span className="ho-count" aria-hidden="true">
                      {issueText.length} / 500
                    </span>
                    具体意见
                    <textarea
                      required
                      rows={2}
                      disabled={frozen}
                      value={issueText}
                      onChange={(e) => edit(e.target.value)}
                      maxLength={500}
                      placeholder={
                        film
                          ? "哪句话或哪一帧需要复核？"
                          : "需要复核的尺寸、位置或依据"
                      }
                    />
                  </label>
                  <div className="ho-row">
                    <button
                      className="primary"
                      disabled={
                        frozen || !issueText.trim() || (film && !validFrame)
                      }
                    >
                      登记意见
                    </button>
                    {film && clip && (
                      <>
                        <button
                          type="button"
                          disabled={!validFrame}
                          onClick={() => jump(clip.start_frame + Number(frame))}
                        >
                          定位画面
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            const f = Math.floor(
                              (player.current?.currentTime || 0) *
                                p.report.fps +
                                1e-5,
                            );
                            const item = p.report.shots.find(
                              (x: any) => f >= x.start_frame && f < x.end_frame,
                            );
                            if (item) {
                              player.current?.pause();
                              point(item.id);
                              seek(String(f - item.start_frame));
                            }
                          }}
                        >
                          取播放帧
                        </button>
                      </>
                    )}
                  </div>
                </form>
              </article>
              <div className="ho-top" ref={issueList} tabIndex={-1}>
                <h3>问题清单 · {openIssues} 项待处理</h3>
                <select
                  aria-label="筛选意见"
                  value={filter}
                  onChange={(e) => mode(e.target.value)}
                >
                  <option value="open">待处理</option>
                  <option value="blocker">未关闭的阻断意见</option>
                  <option value="closed">已关闭</option>
                  <option value="all">全部意见</option>
                </select>
              </div>
              {!!record.issues.length && (
                <div className="hoSearch">
                  <Search />
                  <input
                    aria-label="检索复核意见"
                    placeholder="查编号、尺寸、镜号、意见或处理说明"
                    ref={queryRef}
                    value={query}
                    onChange={(e) => find(e.target.value)}
                    onKeyDown={(e) => {
                      if (
                        e.key === "Escape" &&
                        !e.nativeEvent.isComposing &&
                        query
                      ) {
                        e.preventDefault();
                        e.stopPropagation();
                        find("");
                      }
                    }}
                  />
                  <small role="status">
                    {visibleIssues.length} / {scopedIssues.length}
                  </small>
                  {query && (
                    <button
                      aria-label="清空意见检索"
                      onClick={() => {
                        find("");
                        queryRef.current?.focus();
                      }}
                    >
                      <X />
                    </button>
                  )}
                </div>
              )}
              {!visibleIssues.length && (
                <article className="ho-none" role="status">
                  <MessageSquare />
                  {!record.issues.length
                    ? "还没有复核意见"
                    : query.trim()
                      ? "当前范围没有匹配意见"
                      : filter === "blocker"
                        ? "没有未关闭的阻断意见"
                        : filter === "closed"
                          ? "暂无已关闭的意见"
                          : "暂无待处理的意见"}
                  {!!record.issues.length && (
                    <button
                      onClick={() => {
                        mode("all");
                        find("");
                      }}
                    >
                      查看全部意见
                    </button>
                  )}
                </article>
              )}
              {visibleIssues.map((x) => (
                <article
                  key={x.id}
                  className={
                    x.level === "blocker" && !x.closed
                      ? "ho-blocker"
                      : undefined
                  }
                >
                  <div className="ho-row">
                    <strong className={x.level === "blocker" ? "ho-warn" : ""}>
                      {x.level === "blocker" ? "阻断" : "一般"} ·{" "}
                      {x.closed ? "已关闭" : "待处理"}
                    </strong>
                    {x.absolute != null ? (
                      <button onClick={() => jump(x.absolute!)}>
                        {x.target} · 第 {x.absolute} 帧
                      </button>
                    ) : (
                      <span>
                        {labels[x.target] || x.target} · {x.value}
                      </span>
                    )}
                    <small>{localTime(x.at)}</small>
                  </div>
                  <p className="ho-note">{x.text}</p>
                  {x.changes.length > 0 && (
                    <details>
                      <summary>处理记录 · {x.changes.length}</summary>
                      {x.changes.map((a) => (
                        <p key={a.id}>
                          {localTime(a.at)} ·{" "}
                          {a.type === "close" ? "关闭" : "复开"} · {a.note}
                        </p>
                      ))}
                    </details>
                  )}
                  <form
                    className="ho-row"
                    onSubmit={(e) => {
                      e.preventDefault();
                      run(async () => {
                        await post("/issues/" + x.id, {
                          action: x.closed ? "reopen" : "close",
                          previous: x.latest,
                          note: notes[x.id],
                        });
                        note({ ...notes, [x.id]: "" });
                        mode("all");
                      }, "已更新问题状态");
                    }}
                  >
                    <input
                      disabled={frozen}
                      required
                      maxLength={500}
                      aria-label={"意见 " + x.id + " 处理说明"}
                      value={notes[x.id] || ""}
                      onChange={(e) =>
                        note({ ...notes, [x.id]: e.target.value })
                      }
                      placeholder="处理说明"
                    />
                    <button disabled={frozen || !notes[x.id]?.trim()}>
                      {x.closed ? "重新打开" : "关闭问题"}
                    </button>
                  </form>
                </article>
              ))}
            </>
          ) : (
            noMedia
          ))}
        {tab === "deliver" && record && (
          <>
            <article>
              <h3>
                <ClipboardCheck />
                本地交付条件
              </h3>
              <p>
                只控制本页提供的展示图候选。内部工程及内容自检记录不能视为客户批准或对外授权。
              </p>
              {record.artifact && (
                <details>
                  <summary>核对本版主件指纹</summary>
                  <code>{record.artifact}</code>
                </details>
              )}
              {blocked.map((x) => (
                <p key={x} className="ho-warn ho-block">
                  <CircleAlert />
                  {x}
                </p>
              ))}
              {record.flags.map((s, i) => (
                <p key={i}>{s}</p>
              ))}
              {record.review ? (
                <div className="ho-row">
                  <span>
                    {record.review.reviewer} · {record.review.audience} · 至{" "}
                    {record.review.until}
                  </span>
                  <button
                    disabled={frozen}
                    onClick={() =>
                      run(
                        () =>
                          post("/review/" + record.review!.id + "/revoke", {}),
                        "本地确认已撤回",
                      )
                    }
                  >
                    撤回确认
                  </button>
                </div>
              ) : (
                !blocked.length && (
                  <form
                    key={record.sequence}
                    onSubmit={(e) => {
                      e.preventDefault();
                      const fields = new FormData(e.currentTarget);
                      run(
                        () =>
                          post("/review", {
                            reviewer: fields.get("reviewer"),
                            audience: fields.get("audience"),
                            until: fields.get("until"),
                            media: fields.has("media"),
                            technical: fields.has("tech"),
                            rights: fields.has("rights"),
                            sequence: record.sequence,
                            artifact: record.artifact,
                          }),
                        "本版已完成本地自检",
                      );
                    }}
                  >
                    <fieldset disabled={frozen}>
                      <div className="ho-grid">
                        <label>
                          复核人
                          <input required name="reviewer" maxLength={48} />
                        </label>
                        <label>
                          接收范围
                          <input required name="audience" maxLength={80} />
                        </label>
                        <label>
                          有效至
                          <input
                            required
                            type="date"
                            name="until"
                            min={record.today}
                            defaultValue={record.today}
                          />
                        </label>
                      </div>
                      <label>
                        <input required type="checkbox" name="media" />
                        已核对展示效果、媒体质量及提示项
                      </label>
                      <label>
                        <input required type="checkbox" name="tech" />
                        已核对技术内容、原始依据和单位
                      </label>
                      <label>
                        <input required type="checkbox" name="rights" />
                        已核对用途、素材权属及接收范围
                      </label>
                      <button className="primary">记录本地自检</button>
                    </fieldset>
                  </form>
                )
              )}
            </article>
            {record.artifact && (
              <>
                <article>
                  <h3>展示图候选</h3>
                  <p>
                    仅保存重编码的 RGB
                    图片。图中仍可能有标识、数字、字幕等信息，需逐项检查。
                  </p>
                  {!record.photo ? (
                    <p>请先生成本版棚拍图。</p>
                  ) : (
                    <button
                      disabled={busy}
                      onClick={() =>
                        run(async () => {
                          const response = await binary(code + "/preview");
                          preview({
                            url: URL.createObjectURL(response.blob),
                            key: response.headers.get("X-Image-SHA256") || "",
                          });
                          allow(false);
                        })
                      }
                    >
                      核对{film ? "视频海报" : "棚拍图"}
                    </button>
                  )}
                  {image && (
                    <>
                      <img src={image.url} alt="待核对的展示图" />
                      {!canExport && (
                        <p role="status" className="ho-warn">
                          {!image.key
                            ? "缺少展示图指纹，请重新核对。"
                            : blocked.length
                              ? "请先处理上方交付条件。"
                              : "请先在上方完成本地自检。"}
                        </p>
                      )}
                      <Audience
                        value={audience}
                        set={(v) => {
                          allow(false);
                          forUse(v);
                        }}
                      />
                      <label>
                        <input
                          type="checkbox"
                          checked={accepted}
                          disabled={frozen || !canExport}
                          onChange={(e) => allow(e.target.checked)}
                        />
                        已确认图中可见内容允许提供给指定接收人
                      </label>
                      <button
                        className="primary"
                        disabled={frozen || !accepted || !canExport}
                        onClick={() =>
                          run(async () => {
                            const result = await binary(
                              code + "/preview?audience=" + audience,
                              {
                                image: image.key,
                                review_id: record.review?.id,
                                checked_pixels: accepted,
                              },
                            );
                            save(result.blob, "display.png");
                            await refresh();
                          }, "仅下载到本机")
                        }
                      >
                        导出单张展示图
                      </button>
                    </>
                  )}
                </article>
                <article>
                  <h3>交接记录</h3>
                  <p>
                    已导出展示图 {record.exports.length}{" "}
                    次。复盘记录含批注、复核人及接收范围，仅供内部留存。
                  </p>
                  <button
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        await getFile("/receipt.json", "receipt.json");
                      })
                    }
                  >
                    <Download />
                    本地复盘记录
                  </button>
                </article>
              </>
            )}
          </>
        )}
        {tab === "course" &&
          (record?.artifact ? (
            <>
              <article>
                <h3>
                  <BookOpen />
                  讲师离线复课
                </h3>
                <p>
                  内部包包含原文摘录、章节、讲师提示、MP4 与字幕。解压后打开
                  index.html，不需要在线账户。
                </p>
                <div className="ho-row">
                  <button
                    disabled={busy}
                    className="primary"
                    onClick={() =>
                      run(async () => {
                        const headers = await getFile(
                          "/course.zip",
                          "course.zip",
                        );
                        keep(headers.get("X-Manifest-SHA256") || "");
                      })
                    }
                  >
                    <Download />
                    取得讲师包
                  </button>
                  <a href="/api/handoff/verifier.py" download>
                    独立验包脚本
                  </a>
                </div>
                {fingerprint && (
                  <div className="ho-result">
                    <p>
                      请将清单摘要单独交给接收方，在课程目录外运行以下命令。仅使用自行核对的
                      Python 3.10+ 脚本。
                    </p>
                    <code>python3 verify_course.py ./course {fingerprint}</code>
                  </div>
                )}
              </article>
              <article>
                <h3>本版练习 · {record.questions.length} 题</h3>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const form = e.currentTarget;
                    const fields = new FormData(form);
                    run(async () => {
                      await post("/questions", {
                        shot: fields.get("shot"),
                        prompt: fields.get("prompt"),
                        answer: fields.get("answer"),
                      });
                      form.reset();
                    }, "新题已保存至本版");
                  }}
                >
                  <fieldset disabled={frozen}>
                    <label>
                      出题镜头
                      <select name="shot">
                        {p.data.shots.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.id} · {s.title}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      题目
                      <input name="prompt" required maxLength={300} />
                    </label>
                    <label>
                      教师参考答案
                      <textarea
                        rows={2}
                        name="answer"
                        required
                        maxLength={600}
                      />
                    </label>
                    <button>保存练习题</button>
                  </fieldset>
                </form>
                {record.questions.map((q) => (
                  <details key={q.id}>
                    <summary>
                      {q.shot} · {q.prompt}
                    </summary>
                    <p>{q.answer}</p>
                    <button
                      disabled={frozen}
                      onClick={() =>
                        run(
                          () => post("/questions/" + q.id + "/remove", {}),
                          "已从当前练习移除",
                        )
                      }
                    >
                      <Trash2 />
                      移除题目
                    </button>
                  </details>
                ))}
                {record.questions.length > 0 && (
                  <div className="ho-row">
                    {["student", "teacher"].map((type, i) => (
                      <button
                        disabled={busy}
                        key={type}
                        onClick={() =>
                          run(async () => {
                            await getFile("/worksheet/" + type, type + ".html");
                          })
                        }
                      >
                        <Download />
                        {i ? "讲师答案册" : "学员练习单"}
                      </button>
                    ))}
                  </div>
                )}
              </article>
            </>
          ) : (
            noMedia
          ))}
      </div>
    </section>
  );
}

function Incoming({ file }: { file: File }) {
  const [url, set] = useState("");
  useEffect(() => {
    const u = URL.createObjectURL(file);
    set(u);
    return () => URL.revokeObjectURL(u);
  }, [file]);
  return url ? <video controls src={url} aria-label="收到的视频" /> : null;
}
