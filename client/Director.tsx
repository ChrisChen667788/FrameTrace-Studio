import { isLocalACE } from "./AceScore";
import PhotoLibrary from "./PhotoLibrary";
import { changesOnUse, readOriginal, type LibraryPhoto } from "./PhotoUse";
import EvidencePanel from "./EvidencePanel";
import { BriefReview } from "./BriefReview";
import { deliveries, examples, type CasePreview } from "./EntryCases";
import { useEffect, useLayoutEffect, useRef, useState, useId } from "react";
import {
  Layers3,
  FileImage,
  Focus,
  Check,
  SlidersHorizontal,
  ArrowRight,
  ArrowDownToLine,
  RefreshCcw,
  ShieldCheck,
  FileText,
  Workflow,
  Clapperboard,
  ChevronLeft,
  ChevronRight,
  X,
  Upload,
  Send,
  ArrowUpRight,
  ListChecks,
  ClipboardList,
  ArrowDown,
  ScanLine,
  ZoomIn,
  AlertTriangle,
  LoaderCircle,
  CheckCircle2,
  Plus,
  LockKeyhole,
  Search,
  Save,
  ChevronDown,
} from "lucide-react";
import { api, Project } from "./model";
import "./director.css";
import { DraftBackup } from "./DraftBackup";
import { ServicePanel } from "./ServicePanel";
import BlindPanel, { ResumePanel, type SeatReview } from "./BlindPanel";
import { TransferPanel } from "./TransferPanel";
import { Server, ShieldEllipsis } from "lucide-react";

const providers = {
  codex: "Codex Image",
  seedream: "Seedream",
  minimax: "MiniMax",
};
const shotLimit = (s: Project["data"]["shots"][number]) =>
  s.locked
    ? "锁定"
    : s.in_frame
      ? "有视频入点"
      : s.motion && s.motion !== "auto"
        ? "分步动效"
        : "";
const weights = {
  fidelity: "工程保真 · 40%",
  material: "材质表现 · 25%",
  light: "光照 · 20%",
  composition: "构图 · 15%",
};
type Channel = {
  source?: string;
  version?: string;
  media?: string[];
  id: string;
  label: string;
  model: string;
  protocol: string;
  enabled: boolean;
  reason: string;
  zone: string;
};
type Step = {
  id: string;
  title: string;
  choices: Channel[];
  selected: string[];
  status: string;
  reason: string;
  outbound: string[];
};
type Settings = {
  profile: string;
  revision: number;
  catalog_revision: number;
  constraints: string[];
  steps: Step[];
  art_dispatch: { allowed: boolean; reason: string };
};
type Card = {
  id: string;
  preview: string;
  width: number;
  height: number;
  issues: string[];
};
type Decision = {
  votes?: { seat: number; winner: string | null; status: string }[];
  status: string;
  issues: string[];
  winner: string | null;
  ranking: {
    provider: string;
    id: string;
    score: number;
    issues: string[];
    ratings: Record<string, number>;
  }[];
};
export type Batch = {
  panel?: SeatReview;
  batch: string;
  contract: string;
  issues: string[];
  status: string;
  mode: string;
  reservation?: string;
  reservedCents?: number;
  cards: Card[];
  decision?: Decision;
};
type Draft = {
  prompt: string;
  camera: string;
  constraints: string;
  width: number;
  height: number;
  task: string;
  box: string;
};
const empty: Draft = {
  prompt: "",
  task: "",
  camera: "正视 · 固定机位",
  constraints: "以原机位、设备结构和标记为准，只调整环境与光线。",
  width: 1920,
  height: 1080,
  box: "",
};
const message = (e: unknown) =>
  e instanceof Error ? e.message : "请求未完成，请核对工程状态";
function useDraft<T extends object>(
  key: string | null,
  start: T,
): [T, (change: Partial<T>) => void, boolean] {
  const [ok, available] = useState(true);
  const [value, set] = useState<T>(() => {
    if (!key) return start;
    try {
      return { ...start, ...JSON.parse(sessionStorage.getItem(key) || "{}") };
    } catch {
      return start;
    }
  });
  return [
    value,
    (patch) => {
      const next = { ...value, ...patch };
      set(next);
      if (!key) return;
      try {
        sessionStorage.setItem(key, JSON.stringify(next));
        available(true);
      } catch {
        available(false);
      }
    },
    ok,
  ];
}
function readImage(file: File) {
  return new Promise<string>((resolve, reject) => {
    const issue = imageError(file);
    if (issue) {
      reject(Error(issue));
      return;
    }
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(Error("读图失败"));
    r.readAsDataURL(file);
  });
}

function imageError(f: File) {
  if (!["image/png", "image/jpeg", "image/webp"].includes(f.type))
    return "请选择 PNG、JPEG 或 WebP";
  if (f.size > 6 * 1024 ** 2) return "文件超过 6 MiB";
  if (!f.size) return "文件为空，请重新选择";
  return "";
}
function ImageInput({
  label,
  file,
  onFile,
  width,
  height,
}: {
  label: string;
  file?: File;
  onFile: (f?: File) => void;
  width: number;
  height: number;
}) {
  const uid = useId();
  const [dragging, drag] = useState(false);
  const [preview, setPreview] = useState("");
  const [size, measure] = useState("");
  const [mismatch, warn] = useState(false);
  const [problem, notify] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!file) {
      setPreview("");
      measure("");
      warn(false);
      return;
    }
    const object = URL.createObjectURL(file);
    setPreview(object);
    return () => URL.revokeObjectURL(object);
  }, [file]);
  function pick(files: FileList | null) {
    if (!files?.length || input.current?.matches(":disabled")) return;
    const f = files[0];
    const error = files.length === 1 ? imageError(f) : "每个渠道只接收一张图片";
    if (error) {
      notify(error + (file ? "，已保留原图" : ""));
      return;
    }
    onFile(f);
    setPreview("");
    measure("");
    warn(false);
    notify(error);
  }
  return (
    <div className="ftFileRow">
      <div className="ftDropLine">
        <label
          className="ftFile"
          data-drag={dragging}
          data-ready={!!file}
          data-mismatch={mismatch || !!problem}
          onDragOver={(e) => {
            e.preventDefault();
            if (!input.current?.matches(":disabled")) drag(true);
          }}
          onDragLeave={(e) => {
            if (
              !(e.relatedTarget instanceof Node) ||
              !e.currentTarget.contains(e.relatedTarget)
            )
              drag(false);
          }}
          onDrop={(e) => {
            e.preventDefault();
            drag(false);
            pick(e.dataTransfer.files);
          }}
        >
          <span className="ftFileIcon" aria-hidden="true">
            {preview ? (
              <img
                key={preview + width + "x" + height}
                src={preview}
                alt=""
                onLoad={(e) => {
                  const { naturalWidth: w, naturalHeight: h } = e.currentTarget;
                  measure(`${w} × ${h}`);
                  warn(w !== width || h !== height);
                }}
                onError={() => {
                  onFile(undefined);
                  setPreview("");
                  notify("无法读取图片，请重新选择");
                }}
              />
            ) : (
              <FileImage />
            )}
          </span>
          <span className="ftFileName">
            <span>{label}</span>
            {file && (
              <small id={uid} title={file.name}>
                {file.name}
              </small>
            )}
          </span>
          <span className="ftFileAction">
            {file ? (
              <>
                <small className={mismatch ? "ftFlag" : ""}>{size}</small>
                <RefreshCcw />
              </>
            ) : (
              <>
                <Upload />
                选择图片
              </>
            )}
          </span>
          <input
            ref={input}
            aria-label={label}
            aria-describedby={file ? uid : undefined}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            onChange={(e) => {
              pick(e.currentTarget.files);
              e.currentTarget.value = "";
            }}
          />
        </label>
        {file && (
          <button
            className="ftIconOnly"
            title="移除图片"
            aria-label={"移除" + label}
            onClick={() => {
              onFile();
              setPreview("");
              measure("");
              warn(false);
              notify("");
              input.current?.focus();
            }}
          >
            <X />
          </button>
        )}
      </div>
      {(problem || mismatch) && (
        <small role="alert" className="ftFlag">
          {problem || `尺寸不符，请使用 ${width} × ${height} 原图`}
        </small>
      )}
    </div>
  );
}

const validScore = (v: number) => Number.isInteger(v) && v >= 0 && v <= 100;
function scoreSummary(scores: Record<string, number> = {}) {
  const entries = Object.keys(weights);
  const done = entries.filter((k) => validScore(scores[k])).length;
  const total =
    done === entries.length
      ? (scores.fidelity * 40 +
          scores.material * 25 +
          scores.light * 20 +
          scores.composition * 15) /
        100
      : undefined;
  const issue =
    validScore(scores.fidelity) && scores.fidelity < 80
      ? "工程保真低于 80"
      : total !== undefined && total < 70
        ? "总分低于 70"
        : "";
  return { done, total, issue };
}

function LargePreview({
  cards,
  id,
  select,
}: {
  cards: Card[];
  id: string;
  select: (id: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const viewport = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);
  const lastScale = useRef(scale);
  const list = cards.filter((c) => c.preview);
  const index = list.findIndex((c) => c.id === id);
  const item = list[index];
  function move(delta: number) {
    select(list[(index + delta + list.length) % list.length].id);
  }
  useEffect(() => {
    const element = dialog.current!;
    const launcher = document.activeElement;
    element.showModal();
    return () => {
      element.close();
      if (launcher instanceof HTMLElement && launcher.isConnected)
        launcher.focus({ preventScroll: true });
    };
  }, []);
  // Keep the same patch in view while cycling between candidates.
  useLayoutEffect(() => {
    const area = viewport.current!;
    const ratio = scale / lastScale.current;
    area.scrollLeft =
      (area.scrollLeft + area.clientWidth / 2) * ratio - area.clientWidth / 2;
    area.scrollTop =
      (area.scrollTop + area.clientHeight / 2) * ratio - area.clientHeight / 2;
    lastScale.current = scale;
  }, [scale]);
  return (
    <dialog
      aria-label="放大预览"
      ref={dialog}
      className="ftLightbox"
      onCancel={(e) => {
        e.preventDefault();
        e.stopPropagation();
        select("");
      }}
      onClick={(e) => {
        if (e.target === dialog.current) select("");
      }}
      onKeyDown={(e) => {
        if (
          !e.shiftKey &&
          !e.altKey &&
          !e.ctrlKey &&
          !e.metaKey &&
          (e.key === "ArrowRight" || e.key === "ArrowLeft")
        ) {
          e.preventDefault();
          e.stopPropagation();
          move(e.key === "ArrowLeft" ? -1 : 1);
        }
      }}
    >
      <div>
        <div className="ftLightControls">
          <strong aria-live="polite">
            候选 {id}　{item.width} × {item.height}
          </strong>
          <button
            aria-label="关闭放大预览"
            className="ftIconOnly"
            onClick={() => select("")}
          >
            <X />
          </button>
        </div>
        <div
          ref={viewport}
          className="ftViewport"
          tabIndex={scale === 1 ? -1 : 0}
          role="region"
          aria-label="候选预览"
        >
          <img
            src={item.preview}
            alt={"放大候选 " + id}
            style={{ width: scale * 100 + "%", height: scale * 100 + "%" }}
          />
        </div>
        <div className="ftLightControls">
          <button
            className="ftIconOnly"
            aria-label="上一张"
            disabled={list.length < 2}
            onClick={() => move(-1)}
          >
            <ChevronLeft />
          </button>
          <div className="ftScale" role="group" aria-label="预览倍率">
            {[1, 2, 4].map((level) => (
              <button
                key={level}
                aria-pressed={scale === level}
                onClick={() => setScale(level)}
              >
                {level === 1 ? "适屏" : level + "×"}
              </button>
            ))}
          </div>
          <button
            className="ftIconOnly"
            aria-label="下一张"
            disabled={list.length < 2}
            onClick={() => move(1)}
          >
            <ChevronRight />
          </button>
        </div>
      </div>
    </dialog>
  );
}

const endpoints = [
  ["委托与分镜", Workflow],
  ["三家同题", Layers3],
  ["管线设置", SlidersHorizontal],
] as const;
type DirectorProps = {
  initialBrief?: CasePreview;
  p: Project;
  accept: (updated: Project) => void;
  blocked: boolean;
};
export default function Director(props: DirectorProps) {
  return <DirectorSession key={props.p.pid + "." + props.p.v} {...props} />;
}
function DirectorSession({ p, accept, blocked, initialBrief }: DirectorProps) {
  const prefix = "director/" + p.pid + "/" + p.v + "/",
    cache = "ft.director." + p.pid + "." + p.v + ".";
  const [tab, setTab] = useState(0),
    [busy, working] = useState(false),
    [error, report] = useState(""),
    [note, setNote] = useState("");
  const [saved, configure] = useState<Settings>(),
    [edits, patch] = useState<any>({}),
    [preview, previewConfig] = useState<Settings>();
  // A one-click case starts an isolated working copy. Neither the brief nor
  // the scene may read or overwrite the user's existing revision drafts.
  const [req, edit, briefOk] = useDraft(initialBrief ? null : cache + "brief", {
      task: "",
      source: "",
      audience: "general",
      delivery: (initialBrief?.delivery ?? "both") as string,
      codex: "",
      claude: "",
    }),
    [brief, show] = useState<any>();
  const [scene, update, sceneOk] = useDraft(
      initialBrief ? null : cache + "scene",
      empty,
    ),
    [files, upload] = useState<Record<string, File | undefined>>({}),
    [incoming, replace] = useState<LibraryPhoto>(),
    [estimate, setEstimate] = useState<any>(),
    [approve, confirm] = useState(false);
  const [review, setReview] = useState<Batch>(),
    [last, previous] = useState<Batch>(),
    [scores, rate] = useState<Record<string, Record<string, number>>>({}),
    [zoom, focus] = useState(""),
    [shot, choose] = useState(
      p.data.shots.find((s) => !shotLimit(s))?.id || "",
    );
  const [selectedCase, setCase] = useState("");
  const [loading, initialize] = useState(true);
  const [loadError, loadFailure] = useState("");
  const [attempt, refresh] = useState(0);
  const [panel, setPanel] = useState<"steps" | "services" | "transfer">(
    "steps",
  );
  function inspectPanel(next: "services" | "transfer") {
    setPanel(next);
    requestAnimationFrame(() => {
      page.current?.scrollTo({ top: 0 });
      page.current?.querySelector<HTMLButtonElement>(".svHead button")?.focus();
    });
  }
  function closePanel() {
    setPanel("steps");
    requestAnimationFrame(() =>
      page.current
        ?.querySelector<HTMLButtonElement>(
          panel === "services"
            ? ".svTools button:first-child"
            : ".svTools button:nth-child(2)",
        )
        ?.focus(),
    );
  }
  const [query, search] = useState("");
  const [filter, filterBy] = useState("any");
  const requests = useRef(false);
  const nav = useRef<HTMLDivElement>(null);
  const briefing = useRef<HTMLDivElement>(null);
  const info = useRef<HTMLDivElement>(null);
  const estimatePanel = useRef<HTMLDivElement>(null);
  const taskInput = useRef<HTMLInputElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const page = useRef<HTMLDivElement>(null);
  const [resumable, keep] = useState<Batch>();
  const previousScores = useRef<Record<string, typeof scores>>({});
  const [screenReaderMessage, announce] = useState("");
  const [promptConflict, stage] = useState(false);

  const current = preview || saved;
  const [pendingRules, setPendingRules] = useState<string[]>();
  useEffect(() => {
    page.current?.scrollTo({ top: 0 });
  }, [tab, review?.batch, review?.decision]);
  useEffect(() => {
    if (estimate) estimatePanel.current?.scrollIntoView({ block: "nearest" });
  }, [estimate]);
  useEffect(() => {
    if (!error) return;
    info.current?.focus({ preventScroll: true });
  }, [error]);
  useEffect(() => {
    if (!brief || tab !== 0) return;
    announce((brief.sample ? "本地示例" : "我的委托") + " · " + brief.reason);
    if (matchMedia("(max-width: 840px)").matches && briefing.current) {
      briefing.current.focus({ preventScroll: true });
      briefing.current.scrollIntoView({ block: "start" });
    }
  }, [brief]);
  const run = async (fn: () => Promise<void>) => {
    if (requests.current) return;
    requests.current = true;
    const focused = document.activeElement as HTMLElement | null;
    working(true);
    report("");
    setNote("");
    try {
      await fn();
    } catch (e) {
      report(message(e));
    } finally {
      working(false);
      requests.current = false;
      requestAnimationFrame(() => {
        if (document.activeElement !== document.body) return;
        const destination =
          focused?.isConnected && !focused.matches(":disabled")
            ? focused
            : nav.current?.querySelector<HTMLElement>('[aria-pressed="true"]');
        destination?.focus({ preventScroll: true });
      });
    }
  };
  useEffect(() => {
    let alive = true;
    initialize(true);
    loadFailure("");
    Promise.all([api(prefix + "settings"), api(prefix + "latest")])
      .then(([cfg, x]) => {
        if (alive) {
          configure(cfg);
          if (x.restricted) report("曾有批次素材撤权或过期，已停止展示。");
          setReview(x.last || undefined);
          keep(x.last || undefined);
          previous(x.lastWinner || undefined);
        }
      })
      .catch((e) => alive && loadFailure(message(e)))
      .finally(() => {
        if (alive) initialize(false);
      });
    return () => {
      alive = false;
    };
  }, [prefix, attempt]);
  const photoEffects = changesOnUse(files, scene.box, !!estimate);
  const libraryGroup = useRef<HTMLDivElement>(null);
  const restoreLibraryFocus = useRef(false);
  const currentEffects = useRef(photoEffects);
  useLayoutEffect(() => {
    currentEffects.current = photoEffects;
  });
  useLayoutEffect(() => {
    if (incoming) {
      libraryGroup.current
        ?.querySelector<HTMLButtonElement>(".ftReplacePhoto button")
        ?.focus();
    } else if (restoreLibraryFocus.current) {
      libraryGroup.current?.querySelector("summary")?.focus();
      restoreLibraryFocus.current = false;
    }
  }, [incoming]);
  const returnToLibrary = () => {
    restoreLibraryFocus.current = true;
  };
  function adopt(photo: LibraryPhoto) {
    clearPrice();
    upload({ reference: photo.file });
    update({ width: photo.width, height: photo.height, box: "" });
    setNote(
      "已应用原件 " +
        photo.file.name +
        " · " +
        photo.width +
        " × " +
        photo.height +
        "。展示和发送许可需另行核对。",
    );
  }
  function fromLibrary(
    id: string,
    original: string,
    width: number,
    height: number,
  ) {
    try {
      const photo = readOriginal(id, original, width, height);
      if (currentEffects.current.length) {
        replace(photo);
      } else adopt(photo);
    } catch (e) {
      report(message(e));
    }
  }
  function clearPrice() {
    replace(undefined);
    setEstimate(undefined);
    confirm(false);
    setNote("");
    report("");
  }
  function change(delta: Partial<Draft>) {
    clearPrice();
    update(delta);
  }
  function leaveBatch() {
    if (review && !review.decision && review.status === "review")
      previousScores.current[review.batch] = scores;
    setReview(undefined);
    rate({});
    focus("");
    clearPrice();
  }
  function openBatch(x: Batch) {
    leaveBatch();
    setReview(x);
    rate(previousScores.current[x.batch] || {});
    focus("");
    setTab(1);
    clearPrice();
  }
  function media(key: string, f?: File) {
    clearPrice();
    upload((old) => ({ ...old, [key]: f }));
  }
  async function request() {
    const { box, ...s } = scene;
    if (!scene.camera.trim() || !scene.constraints.trim())
      throw Error("请补充机位和技术约束后重试。");
    if (
      ![s.width, s.height].every(
        (n) => Number.isInteger(n) && n >= 16 && n <= 4096,
      ) ||
      s.width * s.height > 8847360
    )
      throw Error(
        "宽高需为 16 到 4096 之间的整数，总面积不能超过 8,847,360 像素。",
      );
    if (box.trim() && !files.reference)
      throw Error("设定锁区时请先选择同尺寸的参考图。");
    const protectedRegions = box.trim()
      ? box
          .trim()
          .split(/\n/)
          .filter((line) => line.trim())
          .map((line) =>
            line
              .trim()
              .split(/[ ,，]+/)
              .map(Number),
          )
      : [];
    return {
      ...s,
      protected: protectedRegions,
      ...(files.reference
        ? { reference: await readImage(files.reference) }
        : {}),
    };
  }
  const handoff = () =>
    run(async () => {
      const result = await api(prefix + "sheet", "POST", await request());
      const file = new Blob([result.text], {
        type: "text/plain;charset=utf-8",
      });
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = "scene-" + result.contract.slice(0, 12) + ".txt";
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 15000);
      setNote("已准备同题工作单。仅含文字与摘要，未发送原件或下单。");
    });
  const compare = (type: "plan" | "analyze" | "dispatch") =>
    run(async () => {
      let body: any = await request();
      if (type === "dispatch") {
        if (!approve || !estimate?.permission.allowed || !estimate.ready)
          throw Error("请先核对同题内容、价格和发送许可");
        body = {
          ...body,
          approved: true,
          allowSharing: true,
          planId: estimate.planId,
          maxCents: estimate.maxCents,
          fingerprint: estimate.fingerprint,
        };
        confirm(false);
      }
      if (type === "analyze") {
        const images: Record<string, string> = {};
        for (const key of Object.keys(providers)) {
          if (files[key]) images[key] = await readImage(files[key]!);
        }
        if (Object.keys(images).length !== 3)
          throw Error("请导入三张候选图。也可以先预检三家连接器。");
        body.images = images;
      }
      let data = await api(prefix + type, "POST", body);
      if (type === "plan") {
        setEstimate(data);
        confirm(false);
      } else {
        openBatch(data);
        keep(data);
        if (data.status !== "blocked") upload({});
      }
    });
  function propose(extra: Record<string, unknown>) {
    const changes = {
      ...edits,
      ...extra,
      revision: saved?.revision,
      catalog_revision: saved?.catalog_revision,
    };
    if (Array.isArray(extra.constraints)) setPendingRules(extra.constraints);
    run(async () => {
      const x = await api(prefix + "preview", "POST", changes).finally(() =>
        setPendingRules(undefined),
      );
      patch(changes);
      previewConfig(x);
      clearPrice();
    });
  }
  function make(sceneId?: string) {
    run(async () => {
      const { codex, claude, ...fields } = req;
      const drafts = Object.fromEntries(
        Object.entries({ codex, claude })
          .filter(([, v]) => v.trim())
          .map(([k, v]) => {
            const rows = v.split(/\n/);
            // Preserve leading, interior and trailing missing shots. Discard a
            // single editor-added final newline only when it is surplus.
            if (rows.length === lines.length + 1 && !rows.at(-1)?.trim())
              rows.pop();
            return [k, rows];
          }),
      );
      const r = await api(
        prefix + "brief",
        "POST",
        sceneId
          ? { case: sceneId, delivery: req.delivery, audience: req.audience }
          : { ...fields, drafts },
      );
      setCase(sceneId || "");
      stage(false);
      show(r);
    });
  }
  const ranExample = useRef(false);
  useEffect(() => {
    if (!initialBrief || ranExample.current || loading || loadError) return;
    ranExample.current = true;
    make(initialBrief.id);
  }, [initialBrief, loading, loadError]);
  function jumpToLine(line: number, span?: [number, number]) {
    const input = field.current;
    if (!input) return;
    const parts = input.value.split(/[\n\v\f\x1c-\x1e\x85\u2028\u2029]/u);
    if (parts[line - 1] === undefined) return;
    const start = parts
      .slice(0, line - 1)
      .reduce((n, s) => n + s.length + 1, 0);
    // The service counts code points. DOM selections use UTF-16 units.
    const chars = Array.from(parts[line - 1]);
    const offset = (n: number) => start + chars.slice(0, n).join("").length;
    input.focus();
    input.setSelectionRange(
      offset(span?.[0] ?? 0),
      offset(span?.[1] ?? chars.length),
    );
    input.scrollIntoView({ block: "center" });
  }
  function revise(delta: Partial<typeof req>) {
    edit(delta);
    setCase("");
    stage(false);
    show(undefined);
    report("");
  }
  const decision = review?.decision;
  const totalScores =
    review?.cards.reduce(
      (sum, card) => sum + scoreSummary(scores[card.id]).done,
      0,
    ) || 0;
  const readyCount = Object.keys(providers).filter((k) => files[k]).length;
  const lines = req.source.split(/\n/).filter((s) => s.trim());
  const longLine = lines.findIndex((l) => Array.from(l).length > 300);
  const sourceIssue =
    lines.length > 24
      ? "请拆分为不超过 24 个单元"
      : longLine >= 0
        ? `第 ${longLine + 1} 个单元超过 300 字，请拆分`
        : "";
  function visit(next: number) {
    if (tab === next || busy) return;
    clearPrice();
    if (next !== tab) setPanel("steps");
    setTab(next);
    stage(false);
    focus("");
  }
  function startScene() {
    leaveBatch();
    change({ ...empty, task: "S01", prompt: brief.units[0].quote });
    upload({});
    visit(1);
    requestAnimationFrame(() =>
      nav.current?.querySelectorAll("button")[1]?.focus(),
    );
  }
  const filtered = current?.steps.filter((s) => {
    if (filter === "blocked" && s.status !== "blocked") return false;
    if (filter === "outbound" && !s.outbound.length) return false;
    const keyword = query.trim().toLowerCase();
    return (
      !keyword ||
      [
        s.id,
        s.title,
        ...s.selected,
        ...s.choices.flatMap((c) => [
          c.model,
          c.label,
          c.id,
          c.version,
          c.protocol,
          ...(c.media || []),
        ]),
      ]
        .join(" ")
        .toLowerCase()
        .includes(keyword)
    );
  });
  function retry() {
    previewConfig(undefined);
    patch({});
    clearPrice();
    refresh((x) => x + 1);
  }
  return (
    <div className="ftDirector">
      <div className="ftBar">
        <div
          ref={nav}
          role="group"
          aria-label="制作管线模块"
          onKeyDown={(e) => {
            const next = (
              {
                ArrowLeft: (tab + 2) % 3,
                ArrowRight: (tab + 1) % 3,
                Home: 0,
                End: 2,
              } as Record<string, number>
            )[e.key];
            if (
              next === undefined ||
              busy ||
              e.altKey ||
              e.ctrlKey ||
              e.metaKey
            )
              return;
            e.preventDefault();
            visit(next);
            nav.current?.querySelectorAll("button")[next]?.focus();
          }}
        >
          {endpoints.map(([label, Icon], i) => (
            <button
              key={i}
              aria-pressed={i === tab}
              onClick={() => visit(i)}
              aria-disabled={busy}
            >
              <Icon />
              {label}
              {i === 2 && preview && (
                <span
                  className="ftUnsaved"
                  title="未保存的预演"
                  aria-label="预演未保存"
                />
              )}
            </button>
          ))}
        </div>
        <small title={p.data.title}>
          <span>{p.data.title}</span>
          <code>R{p.v}</code>
        </small>
      </div>
      <div className="ftScreenReader" role="status">
        {screenReaderMessage}
      </div>
      {blocked && (
        <div className="ftAlert">
          <LockKeyhole />
          审阅中或有未保存的修改，仅可预演。请回工作区确认后再写入。
        </div>
      )}
      {loadError && (
        <div role="alert" className="ftAlert">
          <AlertTriangle />
          {loadError}
          <button disabled={busy} onClick={retry}>
            重新加载
          </button>
        </div>
      )}
      {error && (
        <div ref={info} role="alert" tabIndex={-1} className="ftAlert">
          <AlertTriangle />
          <span>{error}</span>
          <button
            className="ftIconOnly"
            aria-label="关闭错误提示"
            onClick={() => report("")}
          >
            <X />
          </button>
        </div>
      )}
      <div role="status" className="ftMsg">
        {busy || loading ? (
          <>
            <LoaderCircle />
            {loading ? "正在读取工程…" : "正在处理，请勿重复提交…"}
          </>
        ) : note ? (
          <>
            <CheckCircle2 />
            {note}
          </>
        ) : null}
      </div>
      <div className="ftScroll" ref={page}>
        <fieldset disabled={busy || loading} aria-busy={busy || loading}>
          {tab === 0 && (
            <>
              <div className="ftTitle">
                <div>
                  <h3>这次要交付什么？</h3>
                  <small>选一个行业示例预演，或直接填入自己的材料。</small>
                </div>
                <select
                  aria-label="交付类型"
                  value={req.delivery}
                  onChange={(e) => revise({ delivery: e.target.value })}
                >
                  {deliveries.map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="ftExamples">
                {examples.map(([key, title, desc, Icon]) => (
                  <button
                    key={key}
                    onClick={() => make(key)}
                    aria-pressed={selectedCase === key}
                  >
                    <Icon />
                    <span>
                      {title}
                      <small>{desc}</small>
                    </span>
                    {selectedCase === key ? <Check /> : <ArrowUpRight />}
                  </button>
                ))}
              </div>
              <EvidencePanel
                key={prefix}
                prefix={prefix}
                first={lines[0]?.trim() || ""}
              />
              <div className="ftColumns ftBrief">
                <div>
                  <label>
                    制作要求
                    <input
                      ref={taskInput}
                      placeholder="例如，核对购电需求与净用电"
                      value={req.task}
                      onChange={(e) => revise({ task: e.target.value })}
                    />
                  </label>
                  <label>
                    <span className="ftLabelLine">
                      自有材料 · 每行一个单元
                      <small className={sourceIssue ? "ftFlag" : ""}>
                        {lines.length} / 24 单元
                      </small>
                    </span>
                    <textarea
                      className="ftSource"
                      ref={field}
                      rows={5}
                      placeholder="粘贴已获准使用的资料，示例不会自动混入"
                      value={req.source}
                      aria-invalid={!!sourceIssue}
                      onChange={(e) => revise({ source: e.target.value })}
                    />
                  </label>
                  {sourceIssue && (
                    <small className="ftFlag" role="alert">
                      {sourceIssue}
                    </small>
                  )}
                  <details>
                    <summary>
                      <ChevronDown />
                      逐句对照稿 · 可选
                    </summary>
                    <small>
                      每行对应一条非空原文。缺稿留空行。仅在本机标出数值、单位、方向和条件变化。
                    </small>
                    {(["codex", "claude"] as const).map((k) => (
                      <label key={k}>
                        {k === "codex" ? "Codex" : "Claude"}
                        <textarea
                          rows={3}
                          value={req[k]}
                          onChange={(e) => revise({ [k]: e.target.value })}
                        />
                      </label>
                    ))}
                  </details>
                  <div className="ftActions">
                    <select
                      aria-label="受众"
                      value={req.audience}
                      onChange={(e) => revise({ audience: e.target.value })}
                    >
                      <option value="general">普通观众</option>
                      <option value="procurement">采购审核</option>
                      <option value="maintenance">检修培训</option>
                    </select>
                    <button
                      className="primary"
                      disabled={!req.task.trim() || !!sourceIssue}
                      onClick={() => make()}
                    >
                      <Workflow />
                      编排我的材料
                    </button>
                  </div>
                  <small>
                    {initialBrief
                      ? "本次预演独立于项目草稿，关闭后清空临时输入。"
                      : "文字草稿仅在当前标签页按项目和修订暂存。"}
                  </small>
                  {!initialBrief && (
                    <DraftBackup
                      pid={p.pid}
                      v={p.v}
                      sessionOk={briefOk && sceneOk}
                      payload={{ brief: req, scene }}
                      apply={(copy) => {
                        leaveBatch();
                        revise(copy.brief);
                        change(copy.scene);
                        upload({});
                      }}
                    />
                  )}
                </div>
                <div ref={briefing} tabIndex={-1} className="ftPanel ftPreview">
                  {!brief ? (
                    <>
                      <div className="ftTitle">
                        <h3>制作预演</h3>
                        <small>本机处理</small>
                      </div>
                      <div className="ftPreviewPath">
                        <div>
                          <ClipboardList />
                          <span>
                            识别行业与任务
                            <small>根据制作要求匹配可用工具</small>
                          </span>
                        </div>
                        <ArrowDown />
                        <div>
                          <FileText />
                          <span>
                            逐句核对材料<small>保留原文行号、数字与单位</small>
                          </span>
                        </div>
                        <ArrowDown />
                        <div>
                          <Clapperboard />
                          <span>
                            生成分镜草稿<small>核对后，再决定是否采用</small>
                          </span>
                        </div>
                      </div>
                      <small className="ftPrivacy">
                        <ShieldCheck />
                        预演不会向外部模型发送资料。
                      </small>
                    </>
                  ) : (
                    <>
                      <div className="ftTitle">
                        <h3>{brief.sample ? "本地示例" : "我的委托"}</h3>
                        <small>{brief.outputs.join(" · ")}</small>
                      </div>
                      <strong>{brief.task}</strong>
                      <p
                        className={
                          brief.state === "draft" ? "ftBriefNotice" : "ftFlag"
                        }
                      >
                        {brief.reason}
                      </p>
                      {brief.domains.map((x: any) => (
                        <p key={x.name} className="entryRule">
                          <strong>证据域 · {x.name}</strong>
                          {x.rule}
                        </p>
                      ))}
                      {brief.steps.length > 0 && (
                        <ol>
                          {brief.steps.map((x: any) => (
                            <li key={x.id}>
                              {x.label}
                              <small>
                                {x.basis.join(" · ")}　· {x.hint}
                              </small>
                            </li>
                          ))}
                        </ol>
                      )}
                      {brief.units.map((s: any) => (
                        <div className="ftUnit" key={s.line}>
                          <small>
                            {brief.sample ? (
                              <code>L{s.line}</code>
                            ) : (
                              <button
                                className="entryAnchor"
                                aria-label={`定位原文第 ${s.line} 行`}
                                onClick={() => jumpToLine(s.line)}
                              >
                                L{s.line}
                                <ArrowUpRight />
                              </button>
                            )}{" "}
                            {s.facts.join("　")}
                          </small>
                          {s.narration}
                        </div>
                      ))}
                      {Object.entries(brief.comparisons).map(([k]) => (
                        <BriefReview
                          key={k}
                          name={k === "codex" ? "Codex" : "Claude"}
                          rows={brief.comparisons[k]}
                          locate={jumpToLine}
                        />
                      ))}
                      {(brief.alternatives.length > 0 ||
                        brief.excluded.length > 0) && (
                        <details>
                          <summary>
                            <ChevronDown />
                            其他候选与排除项
                          </summary>
                          {brief.alternatives.map((x: any) => (
                            <p key={x.id}>
                              {x.label} · {x.basis.join("、")}
                            </p>
                          ))}
                          <p>已排除　{brief.excluded.join("、") || "无"}</p>
                        </details>
                      )}
                      <div className="ftActions">
                        {brief.sample && (
                          <button
                            className="ftQuiet"
                            onClick={() => {
                              revise({});
                              const input = initialBrief
                                ? taskInput.current
                                : field.current;
                              input?.focus();
                              input?.scrollIntoView({ block: "center" });
                            }}
                          >
                            换用我的资料
                          </button>
                        )}
                        {brief.state === "materials" && (
                          <button onClick={() => field.current?.focus()}>
                            补充原文
                          </button>
                        )}
                        {brief.state === "draft" &&
                          brief.delivery !== "asset" && (
                            <button
                              disabled={blocked}
                              onClick={() =>
                                run(async () => {
                                  const form = new FormData();
                                  form.set("kind", "film");
                                  form.set(
                                    "title",
                                    (brief.sample ? "示例 · " : "") +
                                      brief.task.slice(0, 12),
                                  );
                                  form.set("text", brief.source);
                                  accept(await api("new", "POST", form));
                                })
                              }
                            >
                              从原文建立分镜
                            </button>
                          )}
                        {brief.units.length > 0 &&
                          !(initialBrief && brief.sample) && (
                            <button
                              className="primary"
                              onClick={() => {
                                if (
                                  scene.prompt.trim() ||
                                  scene.task.trim() ||
                                  scene.box.trim() ||
                                  scene.width !== empty.width ||
                                  scene.height !== empty.height ||
                                  scene.constraints !== empty.constraints ||
                                  scene.camera !== empty.camera ||
                                  Object.values(files).some(Boolean)
                                )
                                  stage(true);
                                else startScene();
                              }}
                            >
                              为首镜准备候选
                              <ArrowRight />
                            </button>
                          )}
                      </div>
                      {promptConflict && (
                        <div role="group" aria-label="已有场景草稿">
                          <small className="ftFlag">
                            已有场景草稿，替换会清除当前题面和已选文件。
                          </small>
                          <div className="ftActions">
                            <button onClick={() => stage(false)}>
                              保留草稿
                            </button>
                            <button onClick={startScene}>替换为首镜</button>
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            </>
          )}

          {tab === 1 && !review && (
            <>
              <ResumePanel
                prefix={prefix}
                disabled={blocked || busy}
                run={run}
                show={openBatch}
              />
              <div className="ftTitle">
                <div>
                  <h3>同一场景，三份候选</h3>
                  <small>
                    统一机位、参考图和锁区。三家图片通过检查后，匿名评分。
                  </small>
                </div>
                <span className="ftBadge">
                  <ShieldCheck />
                  质量优先
                </span>
              </div>
              <div ref={libraryGroup}>
                <div inert={!!incoming}>
                  <PhotoLibrary
                    key={prefix}
                    prefix={prefix}
                    onUse={fromLibrary}
                  />
                </div>
                {incoming && (
                  <div
                    className="ftReplacePhoto"
                    role="group"
                    aria-label="更换参考原件"
                  >
                    <strong>
                      使用 {incoming.file.name} · {incoming.width} ×{" "}
                      {incoming.height}？
                    </strong>
                    <small className="ftFlag">
                      确认后将清除{photoEffects.join("、")}
                      ，尺寸以新原件为准。保留场景描述和照片库原件。
                    </small>
                    <div className="ftActions">
                      <button
                        onClick={() => {
                          replace(undefined);
                          returnToLibrary();
                        }}
                      >
                        保留原设置
                      </button>
                      <button
                        className="primary"
                        onClick={() => {
                          adopt(incoming);
                          returnToLibrary();
                        }}
                      >
                        确认更换参考图
                      </button>
                    </div>
                  </div>
                )}
              </div>
              <div className="ftColumns" inert={!!incoming}>
                <div>
                  {resumable &&
                    !resumable.decision &&
                    resumable.status === "review" && (
                      <button
                        className="ftReturn"
                        onClick={() => openBatch(resumable)}
                      >
                        <ListChecks />
                        继续上次评分
                      </button>
                    )}
                  <label>
                    场景要求
                    <textarea
                      rows={3}
                      placeholder="工业仪表在深色检修台上，冷灰金属表面，窗侧自然光…"
                      value={scene.prompt}
                      onChange={(e) => change({ prompt: e.target.value })}
                    />
                  </label>
                  <div className="ftTwo">
                    <label>
                      镜号或委托号
                      <input
                        value={scene.task}
                        placeholder="S01"
                        onChange={(e) => change({ task: e.target.value })}
                      />
                    </label>
                    <label>
                      镜头与机位
                      <input
                        value={scene.camera}
                        onChange={(e) => change({ camera: e.target.value })}
                      />
                    </label>
                  </div>
                  <label>
                    技术约束
                    <textarea
                      rows={2}
                      value={scene.constraints}
                      onChange={(e) => change({ constraints: e.target.value })}
                    />
                  </label>
                  <div className="ftTwo">
                    {(["width", "height"] as const).map((k) => (
                      <label key={k}>
                        {k === "width" ? "宽度" : "高度"} · px
                        <input
                          type="number"
                          min={16}
                          max={4096}
                          value={scene[k] || ""}
                          onChange={(e) =>
                            change({ [k]: Number(e.target.value) })
                          }
                        />
                      </label>
                    ))}
                  </div>
                  <ImageInput
                    label="参考图 · 可选"
                    width={scene.width}
                    height={scene.height}
                    file={files.reference}
                    onFile={(f) => media("reference", f)}
                  />
                  <label>
                    锁定区域 · 左、上、右、下像素坐标
                    <textarea
                      rows={2}
                      placeholder="每行一个矩形，如 80, 100, 320, 460"
                      value={scene.box}
                      onChange={(e) => change({ box: e.target.value })}
                    />
                  </label>
                </div>
                <div className="ftPanel ftImports">
                  <div className="ftTitle">
                    <h3>本机导入</h3>
                    <small aria-live="polite">已选 {readyCount} / 3 张</small>
                  </div>
                  <small>
                    逐行拖入或选择 PNG、JPEG 或 WebP，每张至多 6
                    MiB。来源由导入人声明。
                  </small>
                  {Object.entries(providers).map(([k, v]) => (
                    <ImageInput
                      key={k}
                      label={v}
                      width={scene.width}
                      height={scene.height}
                      file={files[k]}
                      onFile={(f) => media(k, f)}
                    />
                  ))}
                  <button
                    className="primary"
                    disabled={
                      blocked || !scene.prompt.trim() || readyCount !== 3
                    }
                    onClick={() => compare("analyze")}
                  >
                    <Focus />
                    检查并匿名排图
                  </button>
                  <hr />
                  <h3>连接器生成</h3>
                  <p>
                    预检仅读取本机配置。确认价格并提交后，三家将收到相同的场景和参考图，每家仅请求一次。
                  </p>
                  <div className="ftActions">
                    <button
                      disabled={!scene.prompt.trim()}
                      onClick={() => compare("plan")}
                    >
                      <ScanLine />
                      检查服务与总价
                    </button>
                    <button
                      disabled={blocked || !scene.prompt.trim()}
                      onClick={handoff}
                    >
                      <ArrowDownToLine />
                      导出同题工作单
                    </button>
                  </div>
                  {estimate && (
                    <div
                      ref={estimatePanel}
                      className="ftEstimate"
                      aria-live="polite"
                    >
                      {estimate.providers.map((x: any) => (
                        <div key={x.id}>
                          {x.name}　
                          {x.configured
                            ? x.model + " · " + x.maxCents + " 分"
                            : "未配置"}
                        </div>
                      ))}
                      {!estimate.ready && (
                        <small>请先配置所有渠道，或返回本机导入。</small>
                      )}
                      {preview && (
                        <small>
                          管线配置有待确认的修改。保存或放弃预演后重新检查。
                        </small>
                      )}
                      {!estimate.permission.allowed && (
                        <small>{estimate.permission.reason}</small>
                      )}
                      {estimate.ready && estimate.permission.allowed && (
                        <>
                          <p>
                            三家合计上限 ¥{(estimate.maxCents / 100).toFixed(2)}
                            。按任务内容防止重复提交。
                          </p>
                          <label className="ftCheck">
                            <input
                              type="checkbox"
                              checked={approve}
                              onChange={(e) => confirm(e.target.checked)}
                            />
                            确认有权向三家发送以上内容并同意费用上限
                          </label>
                          <button
                            className="primary"
                            disabled={blocked || !approve || !!preview}
                            onClick={() => compare("dispatch")}
                          >
                            <Send /> 提交三家同题
                          </button>
                        </>
                      )}
                    </div>
                  )}
                  {last && (
                    <p>
                      <button onClick={() => openBatch(last)}>
                        查看上次首选
                      </button>
                    </p>
                  )}
                </div>
              </div>
            </>
          )}
          {tab === 1 && review && (
            <>
              <div className="ftTitle">
                <div>
                  <h3>
                    {decision?.winner
                      ? "首选 " + decision.winner
                      : review.status === "blocked"
                        ? "本批待补正"
                        : decision
                          ? "本批保留原稿"
                          : "匿名评图"}
                  </h3>
                  <small>
                    {review.mode === "manual" ? "本机导入" : "连接器返回"}
                    　·　批次 {review.batch.slice(0, 10)}　·　
                    {review.contract.slice(0, 12)}
                  </small>
                </div>
                <div className="ftActions">
                  {resumable &&
                    !resumable.decision &&
                    resumable.status === "review" &&
                    resumable.batch !== review.batch && (
                      <button onClick={() => openBatch(resumable)}>
                        继续上次评分
                      </button>
                    )}
                  {last && review.batch !== last.batch && (
                    <button onClick={() => openBatch(last)}>上次首选</button>
                  )}
                  <button onClick={leaveBatch}>
                    <Plus />
                    {review.status === "blocked" && review.mode === "manual"
                      ? "返回补正"
                      : "新建同题"}
                  </button>
                </div>
              </div>
              {review.reservation && (
                <p>
                  预占批次 {review.reservation} · 共 {review.reservedCents}{" "}
                  分，等待实际核销。
                </p>
              )}
              {review.status === "blocked" ? (
                <div className="ftAlert">{review.issues.join("。")}</div>
              ) : (
                <p>
                  每项 0–100 分。工程保真须至少 80 分，加权总分须至少 70
                  分。合格首位并列时暂不选图。揭晓后不能修改本批评分。
                  {!decision && !review.panel && (
                    <small>
                      按 Enter 跳至下一项。放大后，用左右方向键对照同一区域。
                    </small>
                  )}
                </p>
              )}
              {review.status === "review" && (review.panel || !decision) && (
                <BlindPanel
                  key={review.batch}
                  prefix={prefix}
                  run={run}
                  disabled={blocked || busy}
                  review={review}
                  show={(x) => {
                    setReview(x);
                    keep(x);
                    rate({});
                    delete previousScores.current[x.batch];
                    if (x.decision?.winner) previous(x);
                  }}
                />
              )}
              {decision?.issues.length ? (
                <div className="ftAlert">{decision.issues.join("。")}</div>
              ) : null}
              {zoom && (
                <LargePreview cards={review.cards} id={zoom} select={focus} />
              )}
              <div className="ftCards">
                {review.cards.map((c) => {
                  const result = decision?.ranking.find((x) => x.id === c.id);
                  const summary = scoreSummary(result?.ratings || scores[c.id]);
                  const invalid = Object.values(scores[c.id] || {}).some(
                    (x) => !validScore(x),
                  );
                  const chosen = c.id === decision?.winner;
                  return (
                    <div
                      key={c.id}
                      className={"ftPanel" + (chosen ? " ftChosen" : "")}
                    >
                      <div className="ftTitle">
                        <b>
                          {chosen && <CheckCircle2 />}
                          {c.id}　{result?.provider || "匿名候选"}
                        </b>
                        <small>
                          {c.width} × {c.height}
                        </small>
                      </div>
                      {c.preview && (
                        <button
                          className="ftShot"
                          aria-label={"放大候选 " + c.id}
                          onClick={() => focus(c.id)}
                        >
                          <img src={c.preview} alt={"候选图 " + c.id} />
                          <ZoomIn />
                        </button>
                      )}
                      {c.issues.map((x) => (
                        <p key={x} className="ftFlag">
                          {x}
                        </p>
                      ))}
                      {result?.issues.map((x) => (
                        <p key={x} className="ftFlag">
                          {x}
                        </p>
                      ))}
                      {review.status === "review" &&
                        (!review.panel || decision) && (
                          <>
                            {Object.entries(weights).map(([k, label]) => {
                              const v = result?.ratings[k] ?? scores[c.id]?.[k];
                              return (
                                <label className="ftScore" key={k}>
                                  {label}
                                  <input
                                    type="number"
                                    min={0}
                                    max={100}
                                    step={1}
                                    inputMode="numeric"
                                    placeholder="—"
                                    aria-label={c.id + " " + label}
                                    aria-invalid={
                                      v !== undefined && !validScore(v)
                                    }
                                    readOnly={!!decision}
                                    onKeyDown={(e) => {
                                      if (
                                        e.key !== "Enter" ||
                                        decision ||
                                        e.nativeEvent.isComposing
                                      )
                                        return;
                                      e.preventDefault();
                                      const fields = Array.from(
                                        page.current!.querySelectorAll<HTMLInputElement>(
                                          ".ftScore input",
                                        ),
                                      );
                                      const next =
                                        fields[
                                          fields.indexOf(e.currentTarget) +
                                            (e.shiftKey ? -1 : 1)
                                        ];
                                      next?.focus();
                                      next?.select();
                                    }}
                                    value={v ?? ""}
                                    onChange={(e) => {
                                      const row = { ...scores[c.id] };
                                      if (e.target.value === "") delete row[k];
                                      else row[k] = Number(e.target.value);
                                      rate({ ...scores, [c.id]: row });
                                    }}
                                  />
                                </label>
                              );
                            })}
                            <div
                              className="ftLabelLine ftSum"
                              aria-live="polite"
                            >
                              {result ? (
                                <b>{result.score} 分</b>
                              ) : summary.total === undefined ? (
                                <small>已评 {summary.done} / 4 项</small>
                              ) : (
                                <b>加权 {summary.total} 分</b>
                              )}
                              {!decision && (
                                <small className="ftFlag">
                                  {invalid ? "仅限 0–100 整数" : summary.issue}
                                </small>
                              )}
                            </div>
                          </>
                        )}
                    </div>
                  );
                })}
              </div>
              <div className="ftActions ftResultActions">
                {review.status === "review" && !decision && !review.panel && (
                  <>
                    <small>已评 {totalScores} / 12 项</small>
                    <button
                      className="primary"
                      disabled={blocked || totalScores !== 12}
                      onClick={() =>
                        run(async () => {
                          const d = await api(prefix + "select", "POST", {
                            batch: review.batch,
                            ratings: scores,
                          });
                          const x = { ...review, decision: d };
                          setReview(x);
                          keep(x);
                          if (d.winner) previous(x);
                          delete previousScores.current[review.batch];
                        })
                      }
                    >
                      <Check />
                      确认评分并揭晓
                    </button>
                  </>
                )}
                {decision?.winner && (
                  <>
                    <a
                      href={"/api/" + prefix + "selected/" + review.batch}
                      download="scene.png"
                    >
                      <ArrowDownToLine />
                      保存首选 PNG
                    </a>
                    {p.data.kind === "film" && !p.data.heat && (
                      <>
                        <select
                          aria-label="目标镜头"
                          value={shot}
                          onChange={(e) => choose(e.target.value)}
                        >
                          {!shot && (
                            <option value="">
                              无可用镜头，请先解锁或清除入点和动效
                            </option>
                          )}
                          {p.data.shots.map((s) => (
                            <option
                              key={s.id}
                              disabled={!!shotLimit(s)}
                              value={s.id}
                            >
                              {s.id} · {s.title}
                              {shotLimit(s) ? " · " + shotLimit(s) : ""}
                            </option>
                          ))}
                        </select>
                        <button
                          className="primary"
                          disabled={blocked || !shot}
                          onClick={() =>
                            run(async () =>
                              accept(
                                await api(prefix + "apply", "POST", {
                                  shot,
                                  batch: review.batch,
                                }),
                              ),
                            )
                          }
                        >
                          应用到镜头并保存修订
                        </button>
                      </>
                    )}
                  </>
                )}
              </div>
            </>
          )}
          {tab === 2 && current && panel === "services" && (
            <ServicePanel
              prefix={prefix}
              version={current.catalog_revision}
              selection={current.steps.flatMap((s) => s.selected)}
              close={closePanel}
            />
          )}
          {tab === 2 && current && panel === "transfer" && (
            <TransferPanel
              prefix={prefix}
              steps={current.steps}
              revision={current.revision}
              catalogRevision={current.catalog_revision}
              unsaved={!!preview}
              close={closePanel}
            />
          )}
          {tab === 2 && current && panel === "steps" && (
            <>
              <div className="ftTitle">
                <div>
                  <h3>工程制作管线</h3>
                  <small>
                    配置修订 {saved?.revision}
                    　·　可选项由管理员目录与项目权限确定
                  </small>
                </div>
                <select
                  aria-label="部署模式"
                  value={current.profile}
                  onChange={(e) => propose({ profile: e.target.value })}
                >
                  <option value="desktop">单机离线</option>
                  <option value="intranet">企业内网</option>
                  <option value="hybrid">本地与云混合</option>
                </select>
              </div>
              <div className="ftRules">
                {Object.entries({
                  no_network: "禁止联网",
                  no_voice: "不使用音色",
                  no_object_change: "禁止修改主体",
                  no_music: "不使用配乐",
                  no_external: "禁止外发",
                }).map(([key, label]) => (
                  <label className="ftCheck" key={key}>
                    <input
                      type="checkbox"
                      checked={(pendingRules ?? current.constraints).includes(
                        key,
                      )}
                      onChange={(e) =>
                        propose({
                          constraints: e.target.checked
                            ? [...current.constraints, key]
                            : current.constraints.filter((k) => k !== key),
                        })
                      }
                    />
                    {label}
                  </label>
                ))}
              </div>
              <p className="ftPrivacy">
                <ShieldCheck />
                {current.art_dispatch.reason ||
                  "已允许申请三家同题。提交前仍需确认价格和素材范围。"}
                　配置不代表服务已联通。
              </p>
              <div className="svTools">
                <button onClick={() => inspectPanel("services")}>
                  <Server />
                  服务目录
                </button>
                <button onClick={() => inspectPanel("transfer")}>
                  <ShieldEllipsis />
                  外发预检
                </button>
                <small>
                  目录 R{current.catalog_revision} · 仅查看，无需凭据
                </small>
              </div>
              <div className="ftActions ftFilters">
                <div>
                  <Search />
                  <input
                    type="search"
                    placeholder="搜索环节、模型或服务"
                    aria-label="搜索管线环节"
                    value={query}
                    onChange={(e) => search(e.target.value)}
                  />
                </div>
                <select
                  aria-label="筛选管线环节"
                  value={filter}
                  onChange={(e) => filterBy(e.target.value)}
                >
                  <option value="any">全部环节</option>
                  <option value="blocked">受限环节</option>
                  <option value="outbound">涉及传输</option>
                </select>
                <small role="status">
                  {filtered?.length} / {current.steps.length} 项
                </small>
              </div>
              {!filtered?.length && (
                <div className="ftActions">
                  没有匹配的制作环节
                  <button
                    onClick={() => {
                      search("");
                      filterBy("any");
                    }}
                  >
                    清除筛选
                  </button>
                </div>
              )}
              {filtered?.map((s) => {
                const changed =
                  saved?.steps
                    .find((step) => step.id === s.id)
                    ?.selected.join() !== s.selected.join();
                return (
                  <div className="ftStep" key={s.id}>
                    <div>
                      <b>
                        <code>
                          {String(current.steps.indexOf(s) + 1).padStart(
                            2,
                            "0",
                          )}
                        </code>
                        {s.title}
                      </b>
                      <small>
                        {s.id}
                        {changed && <span className="ftFlag"> · 已调整</span>}
                      </small>
                    </div>
                    {s.id === "still" ? (
                      <span>Codex Image · Seedream · MiniMax</span>
                    ) : (
                      <select
                        aria-label={s.title}
                        disabled={!s.choices.length}
                        value={s.selected[0] || ""}
                        onChange={(e) =>
                          propose({
                            selections: {
                              ...edits.selections,
                              [s.id]: e.target.value ? [e.target.value] : [],
                            },
                          })
                        }
                      >
                        <option
                          value=""
                          disabled={
                            ![
                              "whole",
                              "music",
                              "voice",
                              "motion",
                              "prop",
                            ].includes(s.id)
                          }
                        >
                          未选用
                        </option>
                        {s.choices.map((x) => (
                          <option key={x.id} value={x.id} disabled={!x.enabled}>
                            {x.label}
                            {!isLocalACE(x) && " · " + x.model}
                            {s.choices.some(
                              (c) => c.id !== x.id && c.label === x.label,
                            )
                              ? " · " + x.protocol + " / " + x.id
                              : ""}
                            {!x.enabled ? "（" + x.reason + "）" : ""}
                          </option>
                        ))}
                      </select>
                    )}
                    <small className={s.status === "blocked" ? "ftFlag" : ""}>
                      {s.reason ||
                        (s.status === "planned"
                          ? "已编排"
                          : s.status === "skipped"
                            ? "已跳过"
                            : "待处理")}
                      {s.id === "music" &&
                        s.status === "planned" &&
                        s.selected.length === 1 &&
                        s.choices.some(
                          (c) =>
                            c.id === s.selected[0] &&
                            c.enabled &&
                            isLocalACE(c),
                        ) && (
                          <span>
                            {preview ? " · 保存后" : " · "}在「快速前往」搜 ACE
                            Music 开始配乐
                          </span>
                        )}
                      {s.outbound.length > 0 && (
                        <span>　{s.outbound.join("、")}</span>
                      )}
                    </small>
                  </div>
                );
              })}
            </>
          )}
        </fieldset>
      </div>
      {tab === 2 && current && panel === "steps" && (
        <div className="ftConfigFooter">
          <small className={preview ? "ftFlag" : ""} role="status">
            {preview ? "预演中，尚未保存" : "配置保存于本机"}
          </small>
          <button
            disabled={busy || !preview}
            onClick={() => {
              previewConfig(undefined);
              patch({});
              clearPrice();
            }}
          >
            <RefreshCcw />
            放弃预演
          </button>
          <button
            className="primary"
            disabled={busy || !preview || blocked}
            onClick={() =>
              run(async () => {
                const x = await api(prefix + "settings", "PUT", edits);
                configure(x);
                previewConfig(undefined);
                patch({});
                setNote("工程管线已保存。未发送订单。");
              })
            }
          >
            <Save />
            保存配置
          </button>
        </div>
      )}
    </div>
  );
}
