import {useReview} from "./ReviewPins";
import { DockPanel } from "./PanelGroups";
import { DockSurface } from "./Dock";
import { navigateSections } from "./Revision";
import { CutBrowser, ShotMonitor } from "./CutBrowser";
import { lazy, Suspense } from "react";
const Timeline8 = lazy(() => import("./Timeline8"));
import { useEffect, useRef, useState } from "react";
import {
  ArrowDown,
  ChevronLeft,
  ListOrdered,
  FileCheck2,
  Check,
  CircleAlert,
  ArrowUp,
  AudioLines,
  Captions,
  ChevronRight,
  Clapperboard,
  Copy,
  Download,
  Focus,
  Layers3,
  LockKeyhole,
  Plus,
  RotateCcw,
  Scissors,
  Trash2,
} from "lucide-react";
import { api, fileURL } from "./model";
import type { Data, Project, Shot } from "./model";
import "./film.css";

type Props = {
  p: Project;
  d: Data;
  idx: number;
  locked: boolean;
  apply: (next: Data) => void;
  open: (id: string) => void;
  select: (idx: number) => void;
};
type Row = { ref: string; card?: string; span?: [number, number] };
const choices = [
  ["auto", "跟随模板", "保留默认图解"],
  ["steps", "逐项呈现", "依次揭示前三项"],
  ["indexer", "工位转盘", "双视角演示 45°"],
] as const;
const names: Record<string, string> = {
  "cuts.csv": "场记表",
  "captions.vtt": "网页字幕",
  "chapters.vtt": "章节索引",
  "contact.jpg": "三帧接触表",
  "narration.wav": "旁白母带",
};
const num = (n: number) => String(n).padStart(2, "0");

function lexText(l: Record<string, string>) {
  return Object.entries(l)
    .map(([a, b]) => a + "=" + b)
    .join("\n");
}
function readback(s: Shot) {
  const entries = s.lexicon || {};
  const keys = Object.keys(entries).sort((a, b) => b.length - a.length);
  let t = s.narration,
    r = "";
  while (t) {
    const k = keys.find((k) => t.startsWith(k));
    if (k) {
      r += entries[k];
      t = t.slice(k.length);
    } else {
      r += t[0];
      t = t.slice(1);
    }
  }
  return r;
}
function Lexicon({
  text,
  edit,
  s,
  update,
}: {
  text: string;
  edit: (v: string) => void;
  s: Shot;
  update: (v: Partial<Shot>) => void;
}) {
  const [err, error] = useState("");
  const changed = text !== lexText(s.lexicon || {});
  function commit() {
    const map: Record<string, string> = Object.create(null);
    for (const l of text.split("\n").filter((x) => x.trim())) {
      const pair = l.split("=").map((x) => x.trim());
      if (
        pair.length !== 2 ||
        !pair[0] ||
        !pair[1] ||
        pair[0].length > 24 ||
        pair[1].length > 32 ||
        Object.hasOwn(map, pair[0])
      ) {
        error("每行填写一组不重复的“术语=读法”，两侧分别不超过 24 和 32 字。");
        return;
      }
      map[pair[0]] = pair[1];
    }
    if (Object.keys(map).length > 12) {
      error("单镜最多 12 组术语");
      return;
    }
    error("");
    update({ lexicon: map });
  }
  return (
    <>
      <label>
        本镜术语 · 每行一组
        <textarea
          rows={2}
          value={text}
          maxLength={700}
          aria-invalid={!!err}
          onKeyDown={(e) => {
            if (
              (e.metaKey || e.ctrlKey) &&
              e.key === "Enter" &&
              !e.nativeEvent.isComposing &&
              changed
            ) {
              e.preventDefault();
              e.stopPropagation();
              commit();
            }
          }}
          placeholder="kW/K=千瓦每开尔文"
          onChange={(e) => {
            edit(e.target.value);
            error("");
          }}
        />
      </label>
      {err && (
        <p role="alert" className="warning">
          {err}
        </p>
      )}
      {changed && (
        <div className="ft6-actions">
          <button
            className="primary"
            onClick={commit}
            title="套用词表 · ⌘ / Ctrl + Enter"
          >
            <Check />
            套用词表
          </button>
          <button
            onClick={() => {
              edit(lexText(s.lexicon || {}));
              error("");
            }}
          >
            撤回输入
          </button>
          <span role="status">仅在精剪内暂存，套用后随草稿保存</span>
        </div>
      )}
      <p className="ft6-read">
        <small>送读预览</small>
        {readback(s) || "请先填写旁白"}
      </p>
    </>
  );
}

function splitPoint(s?: Shot) {
  if (
    !s ||
    s.locked ||
    s.caption ||
    s.asset ||
    s.window ||
    (s.motion && s.motion !== "auto") ||
    s.text !== s.quote ||
    s.narration !== s.quote
  )
    return 0;
  const chars = Array.from(s.quote);
  const cut = chars.findIndex(
    (c, i) => /[，；！？。;!?,]/.test(c) && i > 0 && i + 1 < chars.length,
  );
  return cut < 0 ? 0 : cut + 1;
}

function TakeOrder({
  p,
  dirty,
  locked,
  open,
}: {
  p: Project;
  dirty: boolean;
  locked: boolean;
  open: Props["open"];
}) {
  const base = p.data.shots;
  const initial = () => base.map(({ id }) => ({ ref: id }));
  const [rows, change] = useState<Row[]>(initial);
  const [name, rename] = useState(
    Array.from(p.data.title).slice(0, 14).join("") + " · 剪辑",
  );
  const [extra, setExtra] = useState("");
  const [error, warn] = useState("");
  const [busy, wait] = useState(false);
  const moved = base.some(
    (s, n) =>
      s.locked &&
      (rows[n]?.ref !== s.id ||
        rows.filter((r) => r.ref === s.id).length !== 1),
  );
  function swap(i: number, j: number) {
    const copy = [...rows];
    [copy[i], copy[j]] = [copy[j], copy[i]];
    change(copy);
  }
  function insert(i: number, ...insert: Row[]) {
    change([...rows.slice(0, i), ...insert, ...rows.slice(i)]);
  }
  function split(i: number, s: Shot) {
    const a = splitPoint(s);
    change([
      ...rows.slice(0, i),
      { ref: s.id, span: [0, a] },
      { ref: s.id, span: [a, Array.from(s.quote).length] },
      ...rows.slice(i + 1),
    ]);
  }
  async function create() {
    warn("");
    wait(true);
    try {
      const next = await api(
        "film/" + p.pid + "/" + p.v + "/sequence",
        "POST",
        { title: name, rows },
      );
      open(next.pid);
    } catch (e: any) {
      warn(e.message);
    } finally {
      wait(false);
    }
  }
  if (p.data.heat)
    return (
      <p className="ft6-tip">
        换热算例的四镜共同完成推导，顺序已锁定。选择镜头查看原文，或进入四轨剪辑单独制作草剪。
      </p>
    );
  return (
    <fieldset disabled={locked || busy || dirty}>
      <p className="ft6-tip">
        {dirty
          ? "请先保存或撤销文案草稿，再派生剪辑。"
          : "以已保存版本创建新片，原项目不变。退出精剪前请先创建，临时顺序不会自动保存。锁定镜须保留原位。"}
      </p>
      <div className="ft6-actions">
        <input
          aria-label="剪辑项目名称"
          maxLength={18}
          value={name}
          onChange={(e) => rename(e.target.value)}
        />
        <button
          onClick={() => {
            change(initial());
            warn("");
          }}
        >
          <RotateCcw />
          还原顺序
        </button>
      </div>
      {rows.map((r, i) => {
        const s = base.find((s) => s.id === r.ref),
          cut = splitPoint(s),
          frozen = s?.locked;
        return (
          <div className="ft6-row" key={i}>
            <b>{num(i + 1)}</b>
            <div className="ft6-desc">
              <small>
                {s?.id || "新卡片"}
                {frozen ? " · 已锁定" : r.span ? " · 片段" : ""}
              </small>
              {s && r.span
                ? Array.from(s.quote)
                    .slice(...r.span)
                    .join("")
                : s?.title || r.card}
            </div>
            <div className="ft6-icons">
              <button
                aria-label={"上移第" + (i + 1) + "镜"}
                title="上移"
                disabled={!i || frozen}
                onClick={() => swap(i, i - 1)}
              >
                <ArrowUp />
              </button>
              <button
                aria-label={"下移第" + (i + 1) + "镜"}
                title="下移"
                disabled={i === rows.length - 1 || frozen}
                onClick={() => swap(i, i + 1)}
              >
                <ArrowDown />
              </button>
              <button
                aria-label={"切开第" + (i + 1) + "镜"}
                title="按首个停顿切开未改写原文"
                disabled={!cut || !!r.span || rows.length >= 24}
                onClick={() => s && split(i, s)}
              >
                <Scissors />
              </button>
              <button
                aria-label={"复制第" + (i + 1) + "镜"}
                title="就地复制"
                disabled={rows.length >= 24 || frozen}
                onClick={() => insert(i + 1, r)}
              >
                <Copy />
              </button>
              <button
                aria-label={"移除第" + (i + 1) + "镜"}
                title="移出剪辑列表"
                disabled={rows.length === 1 || frozen}
                onClick={() => change(rows.filter((_, j) => i !== j))}
              >
                <Trash2 />
              </button>
            </div>
          </div>
        );
      })}
      <div className="ft6-actions">
        <input
          aria-label="说明卡内容"
          value={extra}
          maxLength={70}
          placeholder="增加一张说明卡，可再调整位置"
          onChange={(e) => setExtra(e.target.value)}
        />
        <button
          disabled={rows.length >= 24 || !extra.trim()}
          onClick={() => {
            insert(rows.length, { ref: "", card: extra });
            setExtra("");
          }}
        >
          <Plus />
          插卡
        </button>
      </div>
      {extra.trim() && (
        <small role="status">请先插入或清空说明卡，再创建剪辑。</small>
      )}
      <p>
        剪刀按原文首个标点切开未改写的镜头，带素材、独立字幕、动效或固定时窗时不可切。
      </p>
      {(moved || error) && (
        <p role="alert" className="warning">
          {moved ? "请恢复锁定镜的位置。" : error}
        </p>
      )}
      <button
        className="primary full"
        disabled={moved || !name.trim() || !!extra.trim()}
        onClick={create}
      >
        {busy ? "创建中" : "创建独立剪辑"} · {rows.length} 镜
      </button>
    </fieldset>
  );
}

export default function Film({
  p,
  d,
  idx,
  locked,
  select,
  apply,
  open,
}: Props) {
  const [section, tab] = useState(0);
  const [panel, inspect] = useState(0);
  const [cue, setCue] = useState(0);
  const scroller = useRef<HTMLDivElement>(null);
  const strip = useRef<HTMLDivElement>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const sceneKey = (shot: Shot) => JSON.stringify([p.pid, p.v, shot.id]);
  const pending = d.shots.filter(
    (shot) => drafts[sceneKey(shot)] !== undefined,
  );
  const s = d.shots[idx];
  const [visited, setVisited] = useState(false);
  const review=useReview(p);
  useEffect(()=>{if(review?.pending)navigate(review.target==="master"?1:3)},[review]);
  useEffect(() => {
    if (section === 0) setCue(0);
  }, [section, idx]);
  useEffect(() => {
    const el = strip.current;
    const active = el?.children[idx] as HTMLElement | undefined;
    if (!el || !active || section !== 0) return;
    const item = active.getBoundingClientRect(),
      box = el.getBoundingClientRect();
    if (item.left < box.left || item.right > box.right)
      el.scrollLeft += item.left - box.left - (box.width - item.width) / 2;
  }, [idx, section]);
  function navigate(i: number) {
    if (i !== 0) setCue(0);
    if (i === 3) setVisited(true);
    scroller.current
      ?.querySelectorAll("video,audio")
      .forEach((el) => (el as HTMLMediaElement).pause());
    tab(i);
    scroller.current?.scrollTo(0, 0);
  }
  const sections = [
    { title: "镜头设置", icon: Clapperboard },
    { title: "编排序列", icon: ListOrdered },
    { title: "校对与交付", icon: FileCheck2 },
    { title: "四轨剪辑", icon: Layers3 },
  ];
  const report = p.report;
  const clip = report?.shots[idx];
  const changed = JSON.stringify(p.data) !== JSON.stringify(d);
  const disabled = locked || s.locked || p.data.shots[idx].locked;
  function patch(mod: Partial<Shot>) {
    apply({
      ...d,
      shots: d.shots.map((row, i) => (i === idx ? { ...row, ...mod } : row)),
    });
  }
  function amount(
    key: "lead" | "tail" | "window" | "wpm" | "in_frame",
    title: string,
    lo: number,
    hi: number,
    def: number,
  ) {
    const value = s[key] ?? def;
    const invalid =
      !Number.isInteger(value) ||
      value < lo ||
      value > hi ||
      (key === "window" && value !== 0 && value < 72);
    return (
      <label>
        {title}
        <input
          type="number"
          min={lo}
          max={hi}
          step="1"
          value={value}
          aria-invalid={invalid}
          onChange={(e) => patch({ [key]: Number(e.target.value) })}
        />
        {invalid && (
          <small role="alert">
            {key === "window"
              ? "填 0 或 72–1440 整帧"
              : "请输入整数 " + lo + "–" + hi}
          </small>
        )}
      </label>
    );
  }
  const total = s.window || clip?.frames || 0;
  const inFrame = s.lead ?? 5;
  const outFrame = s.tail ?? 5;
  const stats = report?.caption_alerts || [];
  return (
    <div className="ft6-edit" ref={scroller}>
      <div
        className="ft6-nav"
        onKeyDown={navigateSections}
        role="group"
        aria-label="精剪工具"
      >
        {sections.map(({ title, icon: Icon }, i) => (
          <button
            key={i}
            aria-pressed={section === i}
            onClick={() => navigate(i)}
          >
            <Icon aria-hidden="true" />
            {title}
          </button>
        ))}
      </div>
      <div className="ft6-page ft6-cut" hidden={section !== 0}>
        <DockSurface
          name="shot"
          title="镜头属性"
          scope="film"
          active={section === 0}
          before={<>
        <div className="ft6-screen">
          <div className="ft6-heading">
            <button
              aria-label="精剪上一镜"
              title="上一镜"
              onClick={() => select(idx - 1)}
              disabled={!idx}
            >
              <ChevronLeft />
            </button>
            <select
              aria-label="选择精剪镜头"
              value={idx}
              onChange={(e) => select(Number(e.target.value))}
            >
              {d.shots.map((row, n) => (
                <option key={row.id} value={n}>
                  {row.id}　{row.title}
                  {drafts[sceneKey(row)] !== undefined ? " · 词表暂存" : ""}
                </option>
              ))}
            </select>
            <button
              aria-label="精剪下一镜"
              title="下一镜"
              onClick={() => select(idx + 1)}
              disabled={idx >= d.shots.length - 1}
            >
              <ChevronRight />
            </button>
            <small>
              {idx + 1} / {d.shots.length} 镜
            </small>
          </div>
          {section === 0 && (
            <ShotMonitor
              initialFrame={cue}
              p={p}
              idx={idx}
              changed={changed}
              select={select}
            />
          )}
          <DockPanel title="镜头条"><div
            className="ft6-strip" ref={strip}
            aria-label="本片镜头索引"
            role="group"
            onKeyDown={navigateSections}
          >
            {d.shots.map((row, n) => (
              <button
                key={row.id}
                aria-pressed={idx === n}
                title={row.title}
                onClick={() => select(n)}
              >
                <span>{row.id}</span>
                <b>{row.title}</b>
                {row.locked && <LockKeyhole aria-label="已锁定" />}
              </button>
            ))}
          </div></DockPanel>
        </div>
        </>}
        >
          <div className="ft6-inspect">
            <div
              className="ft6-modes"
              role="group"
              aria-label="镜头属性"
              onKeyDown={navigateSections}
            >
              {[
                { title: "字幕与送读", Icon: Captions },
                { title: "镜内时间", Icon: AudioLines },
                { title: "画面调度", Icon: Focus },
              ].map(({ title, Icon }, i) => (
                <button
                  key={i}
                  aria-pressed={panel === i}
                  onClick={() => inspect(i)}
                >
                  <Icon />
                  {title}
                </button>
              ))}
            </div>
            {pending.length > 0 && !pending.includes(s) && (
              <button
                className="ft6-status"
                onClick={() => select(d.shots.indexOf(pending[0]))}
              >
                <CircleAlert />
                {pending.length} 镜词表待套用，前往处理
                <ChevronRight />
              </button>
            )}
            {s.origin && (
              <p>
                上一版映射　{s.origin.slice(0, 8)} / {s.origin.slice(33)}
              </p>
            )}
            {(s.locked || p.data.shots[idx].locked) && (
              <p className="ft6-tip">
                <LockKeyhole />
                　已锁定。在分镜属性解锁并保存后编辑。
              </p>
            )}
            <DockPanel title="字幕与送读" hidden={panel !== 0} reveal={() => inspect(0)}><fieldset disabled={disabled}><div className="ft6-box">
                <label>
                  <span className="ft6-label">
                    独立字幕 · 留空跟随送读
                    <small>{s.caption?.length || 0} / 100</small>
                  </span>
                  <textarea
                    aria-label="独立字幕"
                    rows={2}
                    maxLength={100}
                    value={s.caption || ""}
                    onChange={(e) => patch({ caption: e.target.value })}
                    placeholder={s.narration}
                  />
                </label>
                <div className="ft6-pair">
                  <Lexicon
                    key={sceneKey(s)}
                    s={s}
                    update={(value) => {
                      setDrafts((prev) => {
                        const next = { ...prev };
                        delete next[sceneKey(s)];
                        return next;
                      });
                      patch(value);
                    }}
                    text={drafts[sceneKey(s)] ?? lexText(s.lexicon || {})}
                    edit={(value) =>
                      setDrafts((prev) => {
                        const next = { ...prev };
                        if (value === lexText(s.lexicon || {}))
                          delete next[sceneKey(s)];
                        else next[sceneKey(s)] = value;
                        return next;
                      })
                    }
                  />
                  {amount("wpm", "本机语速 · 120–260", 120, 260, 195)}
                </div>
                {!d.voice && (
                  <p>当前为无声预演。打开本地旁白后启用术语替换与语速。</p>
                )}
              </div>
              </fieldset></DockPanel>
              <DockPanel title="镜内时间" hidden={panel !== 1} reveal={() => inspect(1)}><fieldset disabled={disabled}><div className="ft6-box">
                <h3>
                  <AudioLines />
                  镜内时间 · 24 fps
                </h3>
                <div className="ft6-fields">
                  {amount("lead", "前留白 · 帧", 0, 120, 5)}
                  {amount("tail", "后留白 · 帧", 0, 120, 5)}
                  {amount("window", "固定窗 · 帧", 0, 1440, 0)}
                </div>
                {total > 0 && (
                  <>
                    <div className="ft6-ruler" aria-hidden="true">
                      <i
                        style={{
                          left: Math.min(100, (inFrame / total) * 100) + "%",
                          right: Math.min(100, (outFrame / total) * 100) + "%",
                          display:
                            total <= inFrame + outFrame ? "none" : undefined,
                        }}
                      />
                    </div>
                    <div className="ft6-label">
                      <small>F0</small>
                      {inFrame + outFrame < total ? (
                        <small>
                          可用 {total - inFrame - outFrame} 帧 ·{" "}
                          {((total - inFrame - outFrame) / 24).toFixed(2)} 秒
                        </small>
                      ) : (
                        <small role="alert">
                          {s.window
                            ? "留白占满时窗，请缩短留白"
                            : "当前留白超过参考时长"}
                        </small>
                      )}
                      <small>F{total - 1}</small>
                    </div>
                  </>
                )}
                <p>
                  {s.window
                    ? "目标 " +
                      (s.window / 24).toFixed(2) +
                      " 秒。超窗会停止生成。"
                    : "时窗 0 表示自动适配。"}{" "}
                  前后各 0–120 帧。定窗 72–1440 帧。
                  {total > 0 ? "色条为可用范围，未定窗时参照已渲染时长。" : ""}
                </p>
              </div>
              </fieldset></DockPanel>
              <DockPanel title="画面调度" hidden={panel !== 2} reveal={() => inspect(2)}><fieldset disabled={disabled}><div className="ft6-box">
                {s.asset?.endsWith(".mp4") ? (
                  <>
                    {amount(
                      "in_frame",
                      "视频插片入点 · 从第 0 帧起算",
                      0,
                      2879,
                      0,
                    )}
                    <p>取本机 24 fps 代理的画面，短于镜头时停在末帧。</p>
                  </>
                ) : s.asset || d.heat ? (
                  <p>
                    {s.asset
                      ? "已使用插片。移除后可选普通视频的讲解动效。"
                      : "四镜算例已使用专属换热动效。"}
                  </p>
                ) : (
                  <>
                    <div className="ft6-fields">
                      {choices.map(([key, n, hint]) => (
                        <button
                          key={key}
                          aria-pressed={(s.motion || "auto") === key}
                          onClick={() => patch({ motion: key })}
                        >
                          <b>{n}</b>
                          <small>{hint}</small>
                        </button>
                      ))}
                    </div>
                    <p>
                      {s.motion === "indexer"
                        ? "教学示意。F01 所在基准圆盘正视顺时针旋转，右图为同一时刻的斜视。"
                        : "逐项呈现按停顿拆分右侧提纲，至少需要两条短句，左侧保留完整正文。"}
                    </p>
                  </>
                )}
                <label>
                  <span className="ft6-label">
                    场记 · 仅写入工程和场记表
                    <small>{s.note?.length || 0} / 140</small>
                  </span>
                  <textarea
                    rows={2}
                    maxLength={140}
                    value={s.note || ""}
                    onChange={(e) => patch({ note: e.target.value })}
                    placeholder="例如，停留一秒以便辨认孔位"
                  />
                </label>
              </div>
            </fieldset></DockPanel>
            <DockPanel title="原文依据"><div className="ft6-evidence">
              <small>原文 · {s.source || "来源待核"}</small>
              <p>{s.quote || s.narration}</p>
            </div>
            </DockPanel>
          </div>
        </DockSurface>
      </div>
      <DockSurface name="workspace" title="原片面板" scope="source.film" active={section === 1} groupClass="ft6-edit ft6-page">
      <div className="ft6-page" hidden={section !== 1}>
        {section === 1 && (
          <DockPanel title="原片浏览"><CutBrowser
            key={"source-" + p.pid + p.v}
            p={p}
            initial={idx}
            inspect={(i, local) => {
              setCue(local);
              select(i);
              navigate(0);
            }}
          /></DockPanel>
        )}
        <DockPanel title="镜头顺序与说明卡"><TakeOrder
          key={p.pid + p.v}
          p={p}
          dirty={changed}
          locked={locked}
          open={open}
        /></DockPanel>
      </div>
      </DockSurface>
      <DockSurface name="workspace" title="四轨面板" scope="timeline.film" active={section === 3} groupClass="ft6-edit ft6-page trackPage">
      <div className="ft6-page trackPage" hidden={section !== 3}>
        {review?.pending && review.target!=="master" && <p role="status">已附上会话标注。目标为{review.target==="mix"?"曲线合成":"四轨草剪"}，须已有对应时间线且帧号在范围内才能定位。</p>}
        {changed && (
          <p className="ft6-tip">保存或撤销原片草稿后才能写入四轨剪辑。</p>
        )}
        {visited && (
          <DockPanel title="四轨时间线"><Suspense fallback={<p role="status">正在打开四轨时间线…</p>}>
            <Timeline8
              key={p.pid + p.v}
              p={p}
              locked={locked || changed}
              onRun={() => {
                scroller.current?.scrollTo(0, 0);
              }}
            />
          </Suspense></DockPanel>
        )}
      </div>
      </DockSurface>
      <DockSurface name="workspace" title="后期面板" scope="delivery.film" active={section === 2} groupClass="ft6-edit ft6-page">
      <div className="ft6-page" hidden={section !== 2}>
        {!report?.deliverables ? (
          <p className="ft6-tip">
            {report
              ? "历史版未包含新交付件。可在项目台派生新副本并生成。"
              : "先生成当前版，再查看成片抽样、字幕检查与后期文件。"}
          </p>
        ) : (
          <>
            <DockPanel title="后期文件与母带"><h3>
              <Layers3 />
              后期文件 · R{p.v}
              {changed ? "（不含草稿）" : ""}
            </h3>
            <div className="ft6-actions">
              {report.deliverables
                .filter((f: string) => Object.hasOwn(names, f))
                .map((f: string) => (
                  <a key={f} href={fileURL(p, f)} download={f}>
                    <Download />
                    {names[f]}
                  </a>
                ))}
            </div>
            {report.master && (
              <audio
                controls
                aria-label="旁白母带试听"
                src={fileURL(p, "narration.wav")}
                preload="metadata"
              />
            )}</DockPanel>
            <DockPanel title="字幕可读性"><h3>
              <Captions />
              字幕可读性
            </h3>
            {stats.map((a: any, n: number) => (
              <button
                key={n}
                className="ft6-status"
                disabled={!d.shots.some((x) => x.id === a.id)}
                onClick={() => {
                  const next = d.shots.findIndex((x) => x.id === a.id);
                  if (next >= 0) {
                    setCue(
                      a.start_frame - (report.shots[next]?.start_frame || 0),
                    );
                    inspect(0);
                    select(next);
                    navigate(0);
                  }
                }}
              >
                {a.id}　F{a.start_frame}–{a.end_frame - 1} · {a.cps} 字/秒　
                {a.reasons.join("、")}
                <ChevronRight />
              </button>
            ))}
            <p>
              {stats.length ? "请检查上述条目。" : "未命中字幕阈值。"}仅提示少于
              12 帧或每秒超过 12 个非空白字符的区间。仍需人工核对语义和读音。
            </p></DockPanel>
            <DockPanel title="镜头接触表"><h3>镜头接触表 · 首帧 / 中段 / 末帧</h3>
            {section === 2 && (
              <img
                src={fileURL(p, "contact.jpg")}
                alt="按镜头顺序排列的真实成片解码画面"
              />
            )}</DockPanel>
          </>
        )}
      </div>
      </DockSurface>
    </div>
  );
}
