import { useRef, useEffect } from "react";
import { Undo2, Redo2, FileDown, ArrowRight, ShieldCheck } from "lucide-react";
import { labels, Data } from "./model";
import "./revision.css";
// Navigation buttons retain native Tab/Enter behavior. Only arrows within a group are handled here.
export function navigateSections(e: React.KeyboardEvent<HTMLElement>) {
  if (
    e.altKey ||
    e.ctrlKey ||
    e.metaKey ||
    e.shiftKey ||
    !(e.target instanceof HTMLButtonElement)
  )
    return;
  const items = [
    ...e.currentTarget.querySelectorAll<HTMLButtonElement>(
      "button[aria-pressed]:enabled",
    ),
  ];
  const index = items.indexOf(e.target);
  if (index < 0) return;
  const style = getComputedStyle(e.currentTarget);
  const vertical = style.display === "flex" && style.flexDirection === "column";
  const columns =
    style.display === "grid" ? style.gridTemplateColumns.split(" ").length : 0;
  const forward = vertical ? "ArrowDown" : "ArrowRight";
  const back = vertical ? "ArrowUp" : "ArrowLeft";
  const target =
    e.key === "Home"
      ? 0
      : e.key === "End"
        ? items.length - 1
        : columns && e.key === "ArrowDown"
          ? (index + columns) % items.length
          : columns && e.key === "ArrowUp"
            ? (index + items.length - columns) % items.length
            : e.key === forward
              ? (index + 1) % items.length
              : e.key === back
                ? (index + items.length - 1) % items.length
                : -1;
  if (target < 0) return;
  e.stopPropagation();
  e.preventDefault();
  const next = items[target];
  next.focus({ preventScroll: true });
  next.scrollIntoView({ block: "nearest", inline: "nearest" });
  if (next !== e.target) next.click();
}

export type Snap = {
  data: Data;
  tab: string;
  idx: number;
  feature: string;
  zoom: number;
  time: number;
  focus: string;
  caret: number | null;
};
const display = (x: unknown) =>
  x === null ? "—" : typeof x === "object" ? JSON.stringify(x) : String(x);
export function Compare({
  v,
  proposal,
  busy,
  decide,
}: {
  v: number;
  proposal: any;
  busy: boolean;
  decide: (yes: boolean) => void;
}) {
  const el = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    el.current?.showModal();
  }, []);
  return (
    <dialog
      ref={el}
      className="ftcompare"
      aria-label="复核修订"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) decide(false);
      }}
    >
      <div className="revnote">
        <ShieldCheck />R{v} <ArrowRight /> R{v + 1}　·　
        {proposal.signature.slice(0, 10)}
      </div>
      <h2>复核 {proposal.changes.length} 处改动</h2>
      <div
        className="deltaList"
        tabIndex={0}
        role="region"
        aria-label="修订差异"
      >
        <div className="revlabels" aria-hidden="true">
          <b>修改项</b>
          <b>原值</b>
          <i />
          <b>修订值</b>
        </div>
        {proposal.changes.map((c: any) => (
          <div key={c.field}>
            <strong>
              {(labels as any)[c.field.split("/").pop()] || c.field}
            </strong>
            <span>
              <small>原值</small>
              {display(c.before)}
            </span>
            <ArrowRight />
            <em>
              <small>修订值</small>
              {display(c.after)}
            </em>
          </div>
        ))}
      </div>
      <p>确认仅对本次差异有效，五分钟后失效。返回后仍保留编辑内容。</p>
      <div className="revbuttons">
        <button disabled={busy} onClick={() => decide(false)} autoFocus>
          返回编辑
        </button>
        <button
          className="primary"
          disabled={busy}
          onClick={() => decide(true)}
        >
          {proposal.build ? "确认保存并生成" : "确认保存"}
        </button>
      </div>
    </dialog>
  );
}
export function DraftBar({
  undo,
  redo,
  move,
  save,
}: {
  undo: boolean;
  redo: boolean;
  move: (n: number) => void;
  save: () => void;
}) {
  return (
    <div className="draftbar" role="group" aria-label="草稿编辑">
      <button
        disabled={!undo}
        onClick={() => move(-1)}
        title="撤销编辑 ⌘Z"
        aria-label="撤销编辑"
      >
        <Undo2 />
      </button>
      <button
        disabled={!redo}
        onClick={() => move(1)}
        title="重做编辑 ⇧⌘Z"
        aria-label="重做编辑"
      >
        <Redo2 />
      </button>
      <button onClick={save} title="另存本地草稿">
        <FileDown />
        草稿
      </button>
    </div>
  );
}

export function Audience({
  value,
  set,
}: {
  value: string;
  set: (s: string) => void;
}) {
  return (
    <div className="ftAudience">
      <label>
        下载用途
        <select value={value} onChange={(e) => set(e.target.value)}>
          <option value="internal">本机内审</option>
          <option value="external">公开展示</option>
        </select>
      </label>
      <small role="status">
        {value === "external"
          ? "逐件核查展示许可，需另行审签。"
          : "仅供本机检查，请勿转发。"}
      </small>
    </div>
  );
}
export async function downloadChecked(
  e: React.MouseEvent<HTMLAnchorElement>,
  warn: (s: string) => void,
) {
  e.preventDefault();
  const link = e.currentTarget;
  warn("");
  try {
    const url = new URL(link.href);
    const headers: Record<string, string> = {};
    if (url.searchParams.get("audience") === "external") {
      const gate = await fetch("/api/transfers/issue", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-frametrace": "local",
        },
        body: JSON.stringify({ path: url.pathname }),
      });
      if (!gate.ok) throw Error("展示许可未能签发");
      headers["x-ft-grant"] = (await gate.json()).grant;
      url.searchParams.set("permit", "once");
    }
    const response = await fetch(url, { cache: "no-store", headers });
    if (!response.ok) {
      const problem = await response.json();
      throw new Error(
        decodeURIComponent(url.pathname.split("/").pop() || "作品") +
          " · " +
          (url.searchParams.get("audience") === "external"
            ? "公开展示"
            : "本机内审") +
          " · " +
          (problem.detail || "下载未获允许"),
      );
    }
    const blob = await response.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = link.download;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    return true;
  } catch (error: any) {
    warn(link.download + " · " + error.message);
    return false;
  }
}
