import { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown,
  Download,
  Headphones,
  Music2,
  RefreshCw,
  AudioLines,
  FileUp,
} from "lucide-react";
import {
  attachDialogue,
  audioDigest,
  type ScoreInput,
  authorize,
  bound,
  isTrack,
  receiptLabel,
  scoreAccess,
  scoreWorksheets,
  dialogueIssue,
  readInput,
  type Track,
} from "./AceScore";
import "./ace-music.css";

type Catalog = {
  ready: boolean;
  selected: boolean;
  reason: string;
  tracks: Track[];
  active_job?: string | null;
};
type Props = {
  pid: string;
  v: number;
  body: string;
  locked: boolean;
  validEditor: () => boolean;
  expanded: boolean;
  replace: (input: unknown) => void;
};
type Sound = { blob: Blob; meter?: string; pcm?: string; receipt?: string };
async function request(path: string, payload?: unknown, signal?: AbortSignal) {
  const res = await fetch(path, {
    method: payload ? "POST" : "GET",
    headers: {
      "x-frametrace": "local",
      ...(payload ? { "Content-Type": "application/json" } : {}),
    },
    body: JSON.stringify(payload),
    signal,
    cache: "no-store",
  });
  if (!res.ok) {
    const error = await res.json().catch(() => null);
    throw Error(
      typeof error?.detail === "string"
        ? error.detail
        : "本机请求未完成，请检查管线和输入后重试。",
    );
  }
  return res;
}
async function wave(res: Response): Promise<Sound> {
  const blob = await res.blob();
  if (!blob.type.startsWith("audio/") || blob.size < 44)
    throw Error("未收到可试听的 WAV 文件。");
  const lufs = res.headers.get("X-Score-LUFS");
  const peak = res.headers.get("X-Score-DBTP");
  return {
    blob,
    pcm: res.headers.get("X-Score-PCM-SHA256") || undefined,
    receipt: res.headers.get("X-Score-Receipt") || undefined,
    meter: lufs && peak ? lufs + " LUFS · " + peak + " dBTP" : undefined,
  };
}

function Player({
  sound,
  label,
  name,
  canSave = true,
}: {
  sound: Sound;
  label: string;
  name: string;
  canSave?: boolean;
}) {
  const [src, set] = useState("");
  const sheets =
    canSave &&
    sound.receipt &&
    name.startsWith("ACE-mix-") &&
    scoreWorksheets(sound.receipt, sound.pcm);
  useEffect(() => {
    const url = URL.createObjectURL(sound.blob);
    set(url);
    return () => URL.revokeObjectURL(url);
  }, [sound]);
  return src ? (
    <div className="ace-player">
      <audio
        controls
        controlsList="nodownload"
        preload="metadata"
        src={src}
        aria-label={label}
        onContextMenu={canSave ? undefined : (e) => e.preventDefault()}
      />
      {canSave ? (
        <a href={src} download={name + ".wav"}>
          <Download />
          {label} WAV
        </a>
      ) : (
        <small>核对成片及源轨授权并写入引用后可另存</small>
      )}
      {canSave && sound.receipt && (
        <a
          href={
            "data:application/json;charset=utf-8," +
            encodeURIComponent(sound.receipt)
          }
          download={name + ".json"}
        >
          <Download />
          混音回执 JSON
        </a>
      )}
      <small>本机试听 · 非交付件</small>
      {sound.meter && <small>{sound.meter}</small>}
      {sound.pcm && name.startsWith("ACE-mix-") && (
        <details className="ace-proof">
          <summary>核对成片音轨 · 第 69 项</summary>
          <small>
            复制样点 SHA-256 到「母带与配乐复核」，仅适用于原样封装的 PCM24
            MOV。
          </small>
          <code>{sound.pcm}</code>
        </details>
      )}
      {sheets && (
        <div className="ace-rights" role="group" aria-label="许可核对">
          <strong>许可核对</strong>
          {([89, 97] as const).map((n) => (
            <a
              key={n}
              href={
                "data:application/json;charset=utf-8," +
                encodeURIComponent(JSON.stringify(sheets[n], null, 2))
              }
              download={name + "-" + n + ".json"}
            >
              <Download />第 {n} 项待填工作单 JSON
            </a>
          ))}
          <small>
            请按授权原件填写配乐与旁白的日期、地区及许可，再导入对应工序。第 97
            项另填第 69 项从成片回读的样点 SHA-256。
          </small>
        </div>
      )}
    </div>
  ) : null;
}

export function DialoguePreview({ base64 }: { base64: string }) {
  const [sound, load] = useState<Sound>();
  if (sound) return <Player sound={sound} label="旁白净声" name="dialogue" />;
  return (
    <button
      onClick={() => {
        const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
        load({ blob: new Blob([bytes], { type: "audio/wav" }) });
      }}
    >
      <Headphones />
      旁白净声复听
    </button>
  );
}

function Candidate({
  track,
  path,
  active,
  d,
  validEditor,
  replace,
}: {
  track: Track;
  path: string;
  active: boolean;
  d?: ScoreInput;
  validEditor: Props["validEditor"];
  replace: Props["replace"];
}) {
  const [holder, setHolder] = useState("");
  const [consent, agree] = useState(false);
  const [duck, attenuate] = useState("12");
  const [source, listen] = useState<Sound>();
  const [mix, render] = useState<Sound>();
  const [pending, start] = useState("");
  const [error, fail] = useState("");
  const upload = useRef<HTMLInputElement>(null);
  const controller = useRef<AbortController | undefined>(undefined);
  const code = holder.trim();
  const db = duck === "" ? NaN : Number(duck);
  const next = authorize(d, track, code, consent, db);
  const linked = bound(d, track, code, consent, db);
  const rangesError = d && dialogueIssue(d);
  const allowed = active && linked && !rangesError && Boolean(d?.dialogue.wav);
  const id = track.sha256.slice(0, 12);
  useEffect(() => {
    start("");
    fail("");
    return () => controller.current?.abort();
  }, [d, active, code, consent, db]);
  useEffect(() => render(undefined), [d, code, consent, db]);

  async function perform(
    name: string,
    fn: (signal: AbortSignal) => Promise<void>,
  ) {
    if (pending) return;
    const task = new AbortController();
    controller.current = task;
    start(name);
    fail("");
    try {
      await fn(task.signal);
    } catch (e) {
      if (!task.signal.aborted)
        fail(e instanceof Error ? e.message : "本机操作失败，请重试。");
    } finally {
      if (!task.signal.aborted) start("");
    }
  }
  return (
    <div className="ace-source">
      <div className="ace-row">
        <small>
          {track.bpm} BPM · {track.seconds} 秒 · 种子 {track.seed} ·{" "}
          {track.lufs} LUFS · {track.dbtp} dBTP
        </small>
        {!source && (
          <button
            disabled={!!pending}
            onClick={() =>
              perform("读取源轨", async (signal) => {
                const sound = await wave(
                  await request(
                    path + "/track/" + track.sha256,
                    undefined,
                    signal,
                  ),
                );
                const hash = await audioDigest(
                  new Uint8Array(await sound.blob.arrayBuffer()),
                );
                if (hash !== track.sha256)
                  throw Error("源轨摘要不一致，已停止载入。");
                if (!signal.aborted) listen(sound);
              })
            }
          >
            <Headphones />
            载入试听
          </button>
        )}
      </div>
      {source && (
        <Player
          sound={source}
          label="配乐源轨"
          name={"ACE-" + id}
          canSave={active && linked}
        />
      )}
      {d && d.spec.seconds !== track.seconds && (
        <p className="notice">
          当前分镜为 {d.spec.seconds} 秒，请选择等长的配乐。
        </p>
      )}
      <fieldset
        disabled={
          !active || !d || !!pending || d?.spec.seconds !== track.seconds
        }
      >
        <div className="ace-row">
          <label className="ace-holder">
            授权方代号
            <input
              value={holder}
              maxLength={48}
              placeholder="1–48 位，例 Studio-A"
              onChange={(e) => setHolder(e.target.value)}
            />
          </label>
          <label>
            对白闪避 (dB)
            <input
              type="number"
              min={0}
              max={48}
              step={1}
              required
              value={duck}
              onChange={(e) => attenuate(e.target.value)}
            />
          </label>
          <label className="ace-consent">
            <input
              type="checkbox"
              checked={consent}
              onChange={(e) => agree(e.target.checked)}
            />
            已核对该源轨及成片使用许可
          </label>
          <button
            disabled={!next || linked}
            onClick={() => next && replace(next)}
          >
            {linked ? "已写入输入" : d?.music ? "替换配乐引用" : "写入配乐引用"}
          </button>
        </div>
        {consent && !next && (
          <p className="notice">
            请核对授权代号和闪避值。代号支持中英文、数字、下划线和短横线，闪避为
            0–48 整数。
          </p>
        )}
        <div className="ace-row">
          <input
            type="file"
            accept=".wav,audio/wav"
            aria-label="选择单声道 WAV 旁白"
            hidden
            ref={upload}
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file && d)
                void perform("检查旁白", async (signal) => {
                  const data = await attachDialogue(d, file);
                  if (!signal.aborted) replace(data);
                });
            }}
          />
          <button onClick={() => upload.current?.click()}>
            <FileUp />
            {d?.dialogue.wav ? "替换旁白" : "导入旁白"}
          </button>
          <small>
            单声道 PCM16 WAV · 8–48 kHz · 与分镜等长（10–180 秒）· ≤18 MB ·
            沿用现有 {d?.dialogue.ranges.length || 0} 段对白区间
          </small>
          <button
            disabled={!allowed}
            onClick={() =>
              perform("混音", async (signal) => {
                if (!allowed || !validEditor()) return;
                render(undefined);
                const sound = await wave(
                  await request(path + "/mix", d, signal),
                );
                const proof = JSON.parse(sound.receipt || "null");
                if (
                  proof?.schema !== "frametrace.score.preview/1" ||
                  proof.music_sha256 !== track.sha256 ||
                  proof.dialogue_sha256 !== d?.dialogue.sha256 ||
                  proof.mix_pcm_sha256 !== sound.pcm ||
                  proof.mix_sha256 !==
                    (await audioDigest(
                      new Uint8Array(await sound.blob.arrayBuffer()),
                    ))
                )
                  throw Error("混音回执与当前音轨不符，请重新混音。");
                if (!signal.aborted) render(sound);
              })
            }
          >
            <AudioLines />
            试听混音
          </button>
        </div>
      </fieldset>
      {rangesError && (
        <p role="alert" className="notice">
          {rangesError} 请在下方「旁白 → 区间」修改。
        </p>
      )}
      {allowed && mix && (
        <Player sound={mix} label="试听混音" name={"ACE-mix-" + id} />
      )}
      <small>
        混音前请核对旁白区间并写入已授权引用。更改仅作用于下方输入，可撤销最近一次替换。
      </small>
      {pending && <p role="status">正在{pending}…</p>}
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
    </div>
  );
}

export default function AceMusic({
  pid,
  v,
  body,
  locked,
  validEditor,
  expanded,
  replace,
}: Props) {
  const path = "/api/score/" + encodeURIComponent(pid) + "/" + v;
  const [open, toggle] = useState(expanded);
  const [catalog, set] = useState<Catalog>();
  const [attempt, retry] = useState(0);
  const [query, setQuery] = useState("");
  const [bpm, tempo] = useState("96");
  const [seed, reseed] = useState("42");
  const [chosen, choose] = useState("");
  const [issuing, start] = useState(false);
  const [job, setJob] = useState<string>();
  const [elapsed, setElapsed] = useState(0);
  const pending = issuing || !!job;
  const [error, fail] = useState("");
  const [receipt, mark] = useState<Track>();
  const form = useRef<HTMLFormElement>(null);
  const d = useMemo(() => readInput(body), [body]);
  const seconds = d?.spec.seconds;
  const valid = seconds !== undefined && seconds >= 10 && seconds <= 180;
  const track =
    catalog?.tracks.find((t) => t.sha256 === chosen) ||
    catalog?.tracks.find((t) => t.sha256 === d?.music?.sha256) ||
    catalog?.tracks[0];
  const controller = useRef<AbortController | undefined>(undefined);

  useEffect(() => {
    const check = new AbortController();
    set(undefined);
    fail("");
    request(path, undefined, check.signal)
      .then((r) => r.json())
      .then((data) => {
        if (check.signal.aborted) return;
        if (
          !Array.isArray(data?.tracks) ||
          !data.tracks.every(isTrack) ||
          typeof data.ready !== "boolean" ||
          typeof data.selected !== "boolean" ||
          typeof data.reason !== "string"
        )
          throw Error("本机配乐目录格式异常。");
        set(data);
        setJob(data.active_job || undefined);
      })
      .catch((e) => {
        if (!check.signal.aborted)
          fail(e instanceof Error ? e.message : "无法读取本机服务。");
      });
    return () => {
      check.abort();
      controller.current?.abort();
    };
  }, [path, attempt]);

  useEffect(() => {
    if (!job) return;
    const req = new AbortController();
    let timer: number | undefined;
    async function poll() {
      try {
        const result = await (
          await request(
            path + "/jobs/" + encodeURIComponent(job!),
            undefined,
            req.signal,
          )
        ).json();
        if (req.signal.aborted) return;
        if (result.state === "running") {
          setElapsed(result.elapsed_s);
          timer = window.setTimeout(poll, 2500);
          return;
        }
        if (result.state !== "complete" || !isTrack(result.track))
          throw Error(result.detail || "未收到完整回片，请重新检查。");
        const t = result.track;
        set(
          (old) =>
            old && {
              ...old,
              tracks: [
                t,
                ...old.tracks.filter((item) => item.sha256 !== t.sha256),
              ],
            },
        );
        choose(t.sha256);
        mark(t);
        setJob(undefined);
      } catch (e) {
        if (req.signal.aborted) return;
        fail(e instanceof Error ? e.message : "请重新检查本机任务。");
        setJob(undefined);
      }
    }
    void poll();
    return () => {
      req.abort();
      window.clearTimeout(timer);
    };
  }, [job, path]);

  const access = scoreAccess(catalog, locked || pending);
  const enabled = access.generate && valid;
  async function generate() {
    if (
      !catalog ||
      !enabled ||
      !query.trim() ||
      !form.current?.reportValidity() ||
      !validEditor()
    )
      return;
    const task = new AbortController();
    controller.current = task;
    start(true);
    fail("");
    mark(undefined);
    try {
      const res = await request(
        path + "/generate?background=true",
        {
          prompt: query.trim(),
          seconds,
          bpm: Number(bpm),
          seed: Number(seed),
          confirm: true,
        },
        task.signal,
      );
      const data = await res.json();
      if (task.signal.aborted) return;
      if (res.status === 202 && typeof data.job === "string") {
        setElapsed(0);
        setJob(data.job);
        return;
      }
      if (
        !isTrack(data) ||
        data.seconds !== seconds ||
        data.bpm !== Number(bpm) ||
        data.seed !== Number(seed)
      )
        throw Error("返回的源轨与请求不匹配，请重新检查目录。");
      set({
        ...catalog,
        tracks: [
          data,
          ...catalog.tracks.filter((t) => t.sha256 !== data.sha256),
        ],
      });
      choose(data.sha256);
      mark(data);
    } catch (e) {
      if (!task.signal.aborted)
        fail(e instanceof Error ? e.message : "未返回源轨，请重新检查后再试。");
    } finally {
      if (!task.signal.aborted) start(false);
    }
  }

  return (
    <div className="ace-panel">
      <div className="ace-head">
        <div className="ace-title">
          <Music2 size={16} aria-hidden="true" />
          <a
            className="ace-credit"
            href="https://acemusic.ai"
            target="_blank"
            rel="noopener noreferrer"
          >
            ACE Music
          </a>
          <button
            aria-label="ACE Music v1 Flash BF16"
            aria-expanded={open}
            onClick={() => toggle(!open)}
          >
            v1 Flash BF16
            <ChevronDown />
          </button>
        </div>
        <small role="status" aria-live={pending ? "off" : "polite"}>
          {pending
            ? elapsed
              ? `校验与生成中 · ${elapsed} 秒`
              : "本机生成中…"
            : !catalog
              ? error
                ? "未连接"
                : "检查本机…"
              : catalog.ready && catalog.selected
                ? "预检通过，生成时校验权重"
                : !catalog.selected
                  ? "未启用"
                  : "本机未就绪"}
          {catalog && " · " + catalog.tracks.length + " 条源轨"}
        </small>
      </div>
      {open && (
        <>
          <div className="ace-row">
            <p>
              {!catalog?.selected
                ? "在「制作管线 → 管线设置 → 配乐」选择 ACE Music 并保存，检查是否禁用配乐或启用了整片托管。"
                : catalog.ready
                  ? "首次生成需校验 5 份权重（共约 13.6 GB），含推理可能耗时数分钟。纯音乐源轨需单独核对使用许可。"
                  : catalog.tracks.length
                    ? "暂停生成。已入库的源轨仍可试听，确认授权后可混音。"
                    : "本地模型尚未就绪。"}
              {catalog?.reason && (
                <span className="notice"> {catalog.reason}</span>
              )}
            </p>
            <button
              disabled={pending || (!catalog && !error)}
              onClick={() => retry((n) => n + 1)}
            >
              <RefreshCw />
              重新检查
            </button>
          </div>
          {body && !valid && (
            <p className="notice">
              {d
                ? "请在下方规格参数中设置 10–180 秒的整数时长。"
                : "请先核对下方输入，使用规范 JSON 避免丢失字段或数值精度。"}
            </p>
          )}
          <form ref={form} onSubmit={(e) => e.preventDefault()}>
            <fieldset disabled={!enabled}>
              <div className="ace-row">
                <label className="ace-prompt">
                  纯音乐描述 · {seconds ?? "—"} 秒
                  <input
                    placeholder="例如，克制的工业节奏，为旁白留出空间"
                    required
                    maxLength={800}
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </label>
                <label>
                  目标 BPM
                  <input
                    type="number"
                    required
                    min={40}
                    max={200}
                    value={bpm}
                    onChange={(e) => tempo(e.target.value)}
                  />
                </label>
                <label>
                  随机种子
                  <input
                    type="number"
                    required
                    min={0}
                    max={2147483647}
                    value={seed}
                    onChange={(e) => reseed(e.target.value)}
                  />
                </label>
                <button
                  className="ace-generate"
                  type="button"
                  disabled={!query.trim()}
                  onClick={generate}
                >
                  本机生成
                </button>
              </div>
            </fieldset>
          </form>
          {receipt && (
            <small role="status">
              {receiptLabel(receipt)} · {receipt.sha256.slice(0, 12)}
            </small>
          )}
          {error && (
            <p role="alert" className="notice">
              {error}
            </p>
          )}
          {pending && (
            <p role="status">
              请等待回片。离开页面可能中断接收，返回后先重新检查源轨。
            </p>
          )}
          {catalog && track && (
            <>
              <div className="ace-row">
                <label className="ace-track">
                  候选源轨
                  <select
                    value={track.sha256}
                    onChange={(e) => choose(e.target.value)}
                  >
                    {catalog.tracks.map((t) => (
                      <option key={t.sha256} value={t.sha256}>
                        {t.sha256.slice(0, 12)} · {t.seconds} 秒 · {t.bpm} BPM{" "}
                        {receipt?.sha256 === t.sha256
                          ? "· " + receiptLabel(receipt)
                          : ""}
                        {d?.music?.sha256 === t.sha256 ? " · 已引用" : ""}
                      </option>
                    ))}
                  </select>
                </label>
                {d?.music && (
                  <button
                    disabled={locked || pending}
                    onClick={() => replace({ ...d, music: null })}
                  >
                    移除配乐引用
                  </button>
                )}
              </div>
              <Candidate
                key={track.sha256}
                track={track}
                path={path}
                active={access.existing}
                d={d}
                validEditor={validEditor}
                replace={replace}
              />
            </>
          )}
        </>
      )}
    </div>
  );
}
