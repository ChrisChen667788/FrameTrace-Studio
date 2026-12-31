import {
  useSyncExternalStore,
  useState,
  useEffect,
  useRef,
  useMemo,
  useLayoutEffect,
  type RefObject,
} from "react";
import {
  toFrame,
  durationMatches,
  mediaFrame,
  visit,
  travel,
  markerPage,
  markerPageSize,
  moveMarker,
  type ReviewSet,
  type Trail,
} from "./PinTime";
import { composing } from "./EditKeys";
import { fileURL, type Project } from "./model";
import {
  expectedFile,
  samePlayback,
  verifiedPreview,
  type Proof,
} from "./ReviewMedia";
import "./reviewPins.css";

// One explicit attachment per page. No review input, notes or paths are
// serialized to browser preferences. A rerun or another revision starts fresh.
type Reel = Pick<Project, "pid" | "v">;
type Attached = ReviewSet & {
  scope: string;
  original: Project["report"];
  pending: boolean;
  binding?: string;
  evidence: () => void;
  trails: Map<string, Trail>;
};
let record: Attached | undefined;
const subscribers = new Set<() => void>();
const subscribe = (f: () => void) => {
  subscribers.add(f);
  return () => {
    subscribers.delete(f);
  };
};
const notify = () => subscribers.forEach((f) => f());
export const scopeFor = (p: Reel) => "studio/" + p.pid + "/" + p.v + "/";
export function pinReview(p: Project, group: ReviewSet, evidence: () => void) {
  const scope = scopeFor(p);
  const trails =
    record?.scope === scope && record.receipt === group.receipt
      ? record.trails
      : new Map<string, Trail>();
  record = {
    ...group,
    scope,
    original: p.report,
    evidence,
    pending: true,
    trails,
  };
  notify();
}
export function useReview(p: Reel | string) {
  const current = useSyncExternalStore(subscribe, () => record);
  return current?.scope === (typeof p === "string" ? p : scopeFor(p))
    ? current
    : undefined;
}
// Only fetch the full file for a live review. Ordinary playback keeps HTTP
// range requests. A retry must revoke the old blob before enabling a jump.
export function useProof(active: boolean, url: string, digest?: string): Proof {
  const [attempt, retry] = useState(0);
  const [done, finish] = useState<{
    key: string;
    src?: string;
    fault: string;
  }>();
  const key = JSON.stringify([active, url, digest, attempt]);
  useEffect(() => {
    finish(undefined);
    if (!active) return;
    const controller = new AbortController();
    let src: string | undefined;
    verifiedPreview(url, digest || "", controller.signal)
      .then((file) => {
        if (controller.signal.aborted) return;
        src = URL.createObjectURL(file);
        finish({ key, src, fault: "" });
      })
      .catch((e: unknown) => {
        if (!controller.signal.aborted)
          finish({
            key,
            fault: e instanceof Error ? e.message : "预览核验失败",
          });
      });
    return () => {
      controller.abort();
      if (src) URL.revokeObjectURL(src);
    };
  }, [key, active, url, digest]);
  const current = active && done?.key === key ? done : undefined;
  return {
    src: active ? current?.src : url,
    digest: active ? digest : undefined,
    pending: active && !current,
    fault: current?.fault || "",
    retry: () => retry((n) => n + 1),
  };
}
export function useMasterProof(
  p: Project,
  enabled: boolean,
  name = "movie.mp4",
  target: "master" | "rough" = "master",
) {
  const review = useReview(p);
  const active = enabled && review?.target === target;
  const expected = expectedFile(review?.original, name);
  const bound = review?.receipt.result.media_binding as
    { sha256: string; frames: number } | undefined;
  const compatible =
    !bound ||
    (bound.sha256 === p.report?.sha256 && bound.frames === p.report?.frames);
  return useProof(
    active,
    fileURL(p, name),
    compatible && expected === expectedFile(p.report, name)
      ? expected
      : undefined,
  );
}
type Props = {
  project: Reel | string;
  frames: number;
  fps: number;
  seek: (n: number) => void;
  offset?: number;
  auto?: boolean;
  binding?: string;
} & (
  | {
      target: "rough";
      frame: number;
      media?: never;
      view?: never;
      proof?: Proof;
      source?: RefObject<HTMLVideoElement | null>;
    }
  | {
      target: "master" | "mix";
      media: RefObject<HTMLVideoElement | null>;
      proof: Proof;
      source?: never;
      frame?: never;
      view: "原片" | "本镜" | "成片" | "交接" | "合成";
    }
);
export function ReviewPins(props: Props) {
  const data = useReview(props.project);
  if (!data || data.target !== props.target) return null;
  const key = JSON.stringify([
    data.scope,
    props.view,
    props.binding,
    props.proof?.digest,
    props.frames,
    props.fps,
    props.offset,
  ]);
  return <Pins key={key} {...props} data={data} place={key} />;
}

function Pins({
  data,
  place,
  frames,
  fps,
  seek,
  frame,
  media,
  proof,
  source,
  offset = 0,
  view,
  binding,
  auto,
}: Props & { data: Attached; place: string }) {
  const panel = useRef<HTMLDivElement>(null);
  const focusOnRender = useRef<number | null>(null);
  const [time, update] = useState<number>();
  const [problem, warn] = useState("");
  const preview = media ?? source;
  const matches = () => !proof || samePlayback(preview?.current, proof.src);
  useEffect(() => {
    const el = preview?.current;
    if (!el) {
      warn(proof ? "等待读取预览" : "");
      return;
    }
    const sync = () => {
      const changed = !samePlayback(el, proof?.src);
      el.toggleAttribute("data-review-unverified", changed);
      if (changed && !el.paused) el.pause();
      warn(
        el.error
          ? "预览读取失败"
          : media && el.readyState && !durationMatches(el.duration, fps, frames)
            ? "预览时长与报告不符"
            : changed &&
                (el.src !== proof?.src || !!el.srcObject || !!el.currentSrc)
              ? "预览来源已更换，暂停定位"
              : !el.readyState || changed
                ? "等待读取预览"
                : "",
      );
      update(el.readyState ? el.currentTime : undefined);
    };
    sync();
    const events = [
      "loadstart",
      "playing",
      "loadedmetadata",
      "loadeddata",
      "durationchange",
      "timeupdate",
      "seeked",
      "error",
      "emptied",
    ];
    events.forEach((name) => el.addEventListener(name, sync));
    const watch = new MutationObserver(sync);
    watch.observe(el, { attributes: true, attributeFilter: ["src"] });
    return () => {
      watch.disconnect();
      el.removeAttribute("data-review-unverified");
      events.forEach((name) => el.removeEventListener(name, sync));
    };
  }, [preview, media, fps, frames, proof?.src, !!proof]);
  const position = frame ?? mediaFrame(time ?? NaN, fps, frames);
  const reason =
    binding === ""
      ? "剪辑尚未写入"
      : data.binding && data.binding !== binding
        ? "时间线已更换，请从专项复核重新定位"
        : proof?.pending
          ? "正在核验预览内容"
          : proof?.fault || problem || (position == null ? "等待读取预览" : "");
  // Recompute only when the receipt or time base changes. A timeupdate
  // event should never run thousands of BigInt divisions or mount every pin.
  const { projected, enabled, indices } = useMemo(() => {
    const projected = data.markers.map((m) =>
      toFrame(m.frame, data.numerator, data.denominator, fps, frames, offset),
    );
    const indices = projected.map((_, i) => i);
    return {
      projected,
      indices,
      enabled: indices.filter((i) => projected[i] != null),
    };
  }, [data.markers, data.numerator, data.denominator, fps, frames, offset]);
  const projectFrame = (i: number) => projected[i];
  const page = useMemo(
    () =>
      markerPage(
        indices.length > markerPageSize ? enabled : indices,
        data.index,
      ),
    [enabled, indices, data.index],
  );
  const selected = data.markers[data.index];
  const selectedFrame = projectFrame(data.index);
  const trail = data.trails.get(place);
  const back = trail?.back.at(-1);
  const ahead = trail?.ahead?.at(-1);
  function open(i: number, direction?: "back" | "ahead") {
    if (reason || record !== data || !matches()) return;
    const el = media?.current;
    if (
      media &&
      (!el?.readyState ||
        el.error ||
        !durationMatches(el.duration, fps, frames))
    )
      return;
    const before = el ? mediaFrame(el.currentTime, fps, frames) : frame;
    const n = direction ? trail?.[direction]?.at(-1)?.frame : projectFrame(i);
    if (n == null || before == null || before < 0 || before >= frames) return;
    const last = { frame: n, index: i };
    const trails = new Map(data.trails);
    const match =
      projectFrame(data.index) === before
        ? data.index
        : projected.indexOf(before);
    const from = { frame: before, index: match < 0 ? data.index : match };
    const next = direction
      ? travel(trail, from, direction)
      : visit(trail, from, last);
    if (!next) return;
    trails.set(place, next);
    seek(n);
    record = { ...data, index: i, pending: false, trails, binding };
    notify();
    return true;
  }
  function openAndFocus(i: number) {
    focusOnRender.current = i;
    if (!open(i)) focusOnRender.current = null;
  }
  useLayoutEffect(() => {
    const index = focusOnRender.current;
    if (index == null) return;
    focusOnRender.current = null;
    panel.current
      ?.querySelector<HTMLButtonElement>(`[data-pin-index="${index}"]`)
      ?.focus();
  });
  // Track the latest playhead, including the layout-effect restore of a
  // four-track edit. Avoid restarting the scheduled jump on every timeupdate.
  const jump = useRef(open);
  useLayoutEffect(() => {
    jump.current = open;
  });
  const entered = useRef(false);
  useEffect(() => {
    if (!auto || reason || (entered.current && !data.pending)) return;
    const id = requestAnimationFrame(() => {
      const el = panel.current;
      if (record !== data || !el?.getClientRects().length || !matches()) return;
      entered.current = true;
      if (data.pending) {
        jump.current(data.index);
        el.focus({ preventScroll: true });
        el.scrollIntoView({ block: "nearest" });
      } else if (trail && view === "原片") {
        // Returning from shot settings preserves the source's back history.
        const n =
          trail.last.index === data.index ? trail.last.frame : selectedFrame;
        if (n != null) {
          seek(n);
          if (trail.last.index !== data.index) {
            const trails = new Map(data.trails);
            trails.set(
              place,
              visit(trail, trail.last, { frame: n, index: data.index }),
            );
            record = { ...data, trails };
            notify();
          }
        }
      }
    });
    return () => cancelAnimationFrame(id);
  }, [auto, data, reason, view, selectedFrame, trail]);
  return (
    <div
      ref={panel}
      className="reviewPins"
      data-verified={proof && !reason ? "yes" : undefined}
      tabIndex={-1}
      role="group"
      aria-label="会话标注定位"
      onKeyDown={(e) => {
        // Don't split or trim the surrounding edit while reading a note.
        if (
          (!e.ctrlKey && !e.metaKey) ||
          e.key === "ArrowLeft" ||
          e.key === "ArrowRight"
        )
          e.stopPropagation();
        if (
          composing(e.nativeEvent) ||
          e.repeat ||
          e.shiftKey ||
          e.ctrlKey ||
          e.metaKey ||
          e.altKey ||
          e.defaultPrevented ||
          !(e.target as Element).closest("[data-pin]")
        )
          return;
        const focused = (e.target as Element).closest<HTMLElement>(
          "[data-pin-index]",
        );
        if (!focused) return;
        const index = moveMarker(
          enabled,
          Number(focused.dataset.pinIndex),
          e.key,
          data.shortcuts,
        );
        if (index == null) return;
        e.preventDefault();
        openAndFocus(index);
      }}
    >
      <strong>
        {data.example ? "示例 · " : ""}
        {selected.session} / {selected.step} · {selected.source}
      </strong>
      <span
        className={reason && proof ? "reviewProofError" : undefined}
        aria-live="polite"
        style={{ fontSize: data.scale + "em" }}
      >
        {!reason && selectedFrame !== position ? "已选 " : ""}
        {selected.id} · {selected.description} · 源 F{selected.frame} →{" "}
        {view ?? "草剪"}{" "}
        {reason ||
          (selectedFrame == null
            ? "超出本段"
            : "F" + selectedFrame + " · " + fps + " fps")}
      </span>
      <div className="reviewList">
        {enabled.length > markerPageSize && (
          <button
            type="button"
            disabled={!!reason || page.previous == null}
            onClick={() => openAndFocus(page.previous)}
          >
            上一页
          </button>
        )}
        {indices.length > markerPageSize && (
          <span className="reviewPinCount">
            {enabled.length === 0
              ? "本段没有可定位标注"
              : `本段 ${page.start + 1}–${page.start + page.rows.length} / ${enabled.length}`}
          </span>
        )}
        {page.rows.map((i) => {
          const m = data.markers[i];
          const n = projectFrame(i);
          return (
            <button
              key={m.id}
              type="button"
              data-pin
              data-pin-index={i}
              aria-keyshortcuts={
                data.shortcuts === "arrow"
                  ? "ArrowLeft ArrowRight Home End PageUp PageDown"
                  : "J K Home End PageUp PageDown"
              }
              disabled={!!reason || n === undefined}
              title={m.step + " · " + m.source + " · " + m.description}
              aria-pressed={!reason && i === data.index && n === position}
              onClick={(e) => {
                e.currentTarget.focus({ preventScroll: true });
                open(i);
              }}
            >
              {m.id} · {n === undefined ? "段外" : "F" + n}
            </button>
          );
        })}
        {enabled.length > markerPageSize && (
          <button
            type="button"
            disabled={!!reason || page.next == null}
            onClick={() => openAndFocus(page.next)}
          >
            下一页
          </button>
        )}
      </div>
      <div className="reviewActions">
        {proof && (
          <button
            type="button"
            disabled={proof.pending}
            title={
              proof.digest
                ? "核对生成回执 SHA-256 · " + proof.digest
                : "缺少匹配的生成回执"
            }
            onClick={() => {
              const el = preview?.current;
              el?.pause();
              if (el?.srcObject) el.srcObject = null;
              if (el) {
                el.removeAttribute("src");
                el.load();
              }
              proof.retry();
            }}
          >
            重新核验
          </button>
        )}
        <button
          type="button"
          onClick={() => {
            if (record === data) {
              media?.current?.pause();
              data.evidence();
            }
          }}
        >
          返回专项依据
        </button>
        {back && (
          <button
            type="button"
            disabled={!!reason}
            onClick={() => {
              if (open(back.index, "back"))
                panel.current?.focus({ preventScroll: true });
            }}
          >
            返回 F{back.frame}
          </button>
        )}
        {ahead && (
          <button
            type="button"
            disabled={!!reason}
            onClick={() => {
              if (open(ahead.index, "ahead"))
                panel.current?.focus({ preventScroll: true });
            }}
          >
            前进 F{ahead.frame}
          </button>
        )}
        <button
          type="button"
          onClick={() => {
            if (record !== data) return;
            panel.current
              ?.closest<HTMLElement>("[tabindex='0']")
              ?.focus({ preventScroll: true });
            record = undefined;
            notify();
          }}
        >
          移除定位
        </button>
      </div>
    </div>
  );
}
