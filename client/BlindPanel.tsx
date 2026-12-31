import { useState, useRef } from "react";
import {
  Download,
  FileCheck2,
  FileUp,
  Users,
  Check,
  RefreshCw,
} from "lucide-react";
import { api } from "./model";
import type { Batch } from "./Director";
import "./blindPanel.css";

export type SeatReview = {
  judges: number;
  received: number[];
  cap_fen: number;
  state: "collecting" | "ready" | "revealed";
};
type Base = {
  prefix: string;
  run: (f: () => Promise<void>) => Promise<void>;
  disabled: boolean;
  show: (b: Batch) => void;
};
const valid = (id: string) => /^[a-f0-9]{32}$/.test(id);
const tag = (n: number) => String(n).padStart(2, "0");
export function ResumePanel({ prefix, run, disabled, show }: Base) {
  const [value, change] = useState("");
  return (
    <details className="ftResume">
      <summary>按批次号继续盲评</summary>
      <div className="ftActions">
        <input
          aria-label="盲评批次号"
          placeholder="粘贴本版工程的 32 位批次号"
          value={value}
          onChange={(e) => change(e.target.value.trim())}
          maxLength={64}
          spellCheck={false}
          autoComplete="off"
        />
        <button
          type="button"
          disabled={disabled || !valid(value)}
          onClick={() =>
            run(async () =>
              show(
                await api(prefix + "panel/resume", "POST", { batch: value }),
              ),
            )
          }
        >
          <RefreshCw />
          恢复批次
        </button>
      </div>
    </details>
  );
}

export default function BlindPanel({
  prefix,
  run,
  disabled,
  show,
  review,
}: Base & { review: Batch }) {
  const [count, choose] = useState(2),
    [limit, cap] = useState(""),
    [approved, allow] = useState(false);
  const [msg, note] = useState(""),
    [error, warn] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const batch = review.batch,
    panel = review.panel;
  const validLimit =
    /^(0|[1-9]\d{0,7})$/.test(limit) && Number(limit) <= 10000000;
  const request = (
    action: "start" | "vote" | "finish" | "export" | "resume",
    body: Record<string, unknown> = {},
    file?: File,
  ) =>
    run(async () => {
      note("");
      warn("");
      try {
        if (file) {
          if (file.size > 16384)
            throw Error("请选择本席导出的评分 JSON（上限 16 KiB）");
          try {
            body = { ballot: JSON.parse(await file.text()) };
          } catch {
            throw Error("请导入离线评审页导出的 JSON，不要选择评审页本身");
          }
        }
        const result = await api(prefix + "panel/" + action, "POST", {
          batch,
          ...body,
        });
        if (action === "export") {
          const url = URL.createObjectURL(
            new Blob([result.html], { type: "text/html;charset=utf-8" }),
          );
          const a = document.createElement("a");
          a.download = "review-" + tag(Number(body.seat)) + ".html";
          a.href = url;
          document.body.append(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(url), 30000);
          note(
            "已准备席位 " +
              tag(Number(body.seat)) +
              " 的离线评审页。请仅交给对应的内部评委。",
          );
        } else {
          if (result.batch !== batch || !result.panel)
            throw Error("评审批次不一致，请刷新后重试");
          show(result);
          note(
            action === "vote"
              ? "本席评分已锁定。"
              : action === "finish"
                ? "裁决已锁定。"
                : action === "start"
                  ? "评审已启用，本批转为分席收票。"
                  : "已同步本机进度。",
          );
        }
      } catch (e) {
        warn(e instanceof Error ? e.message : "核对未完成，请恢复本批次重试");
      }
    });
  const live = (
    <>
      {msg && <small role="status">{msg}</small>}
      {error && (
        <p role="alert" className="ftAlert">
          {error}
        </p>
      )}
    </>
  );
  if (!panel)
    return (
      <details className="ftJury">
        <summary>
          <Users /> 发起多人盲评 <small>2–5 席 · 本机离线</small>
        </summary>
        <p>
          各席收到不同的匿名顺序。全部收齐后才可揭晓。启用后本批关闭单人评分，已填草稿不会计入。
        </p>
        <div className="ftJurySetup">
          <label>
            内部评委数
            <select
              disabled={disabled}
              value={count}
              onChange={(e) => {
                choose(+e.target.value);
                allow(false);
              }}
            >
              {[2, 3, 4, 5].map((i) => (
                <option key={i} value={i}>
                  {i} 席
                </option>
              ))}
            </select>
          </label>
          <label>
            每家相同上限（分）
            <input
              disabled={disabled}
              type="number"
              min="0"
              step="1"
              max="10000000"
              value={limit}
              onChange={(e) => {
                cap(e.target.value);
                allow(false);
              }}
            />
          </label>
          <strong>
            {validLimit
              ? limit === "0"
                ? "仅限免费演练"
                : "三家合计上限 ¥" + ((Number(limit) * 3) / 100).toFixed(2)
              : "填写每家上限"}
          </strong>
        </div>
        <label className="ftJuryConsent">
          <input
            type="checkbox"
            disabled={disabled}
            checked={approved}
            onChange={(e) => allow(e.target.checked)}
          />
          已核对同题、等额预算及图文脱敏，三份原件均获准供指定内部评委查看。
        </label>
        <button
          className="primary"
          type="button"
          disabled={disabled || !approved || !validLimit}
          onClick={() =>
            request("start", {
              judges: count,
              cap_fen: Number(limit),
              approved,
            })
          }
        >
          锁定批次并分席
        </button>
        {live}
      </details>
    );
  return (
    <section className="ftJury" aria-label="多人盲评">
      <div className="ftJuryTop">
        <h3>
          <Users />
          内部盲评
        </h3>
        <span>
          {panel.state === "revealed"
            ? "已揭晓"
            : panel.received.length + " / " + panel.judges + " 席已收票"}
        </span>
        {!review.decision && (
          <button
            type="button"
            disabled={disabled}
            onClick={() => request("resume")}
          >
            <RefreshCw />
            刷新
          </button>
        )}
      </div>
      <label className="ftBatch">
        批次号
        <input
          readOnly
          value={batch}
          onFocus={(e) => e.target.select()}
          spellCheck={false}
        />
      </label>
      <small>
        每家 {panel.cap_fen} 分 ·{" "}
        {review.mode === "manual" ? "导入人声明" : "连接器计划"} ·
        席位不证明评委身份，请另存独立复核记录。
      </small>
      {!review.decision ? (
        <>
          <div className="ftSeatGrid">
            {Array.from({ length: panel.judges }, (_, i) => i + 1).map((i) =>
              panel.received.includes(i) ? (
                <span key={i}>
                  <Check />
                  席位 {tag(i)}　已收
                </span>
              ) : (
                <button
                  key={i}
                  type="button"
                  disabled={disabled}
                  onClick={() => request("export", { seat: i })}
                >
                  <Download />
                  席位 {tag(i)}　评审页
                </button>
              ),
            )}
          </div>
          <small>
            分别下载 HTML，评委离线打开并导出评分。每次导入一份
            JSON，确认后不能改票。
          </small>
          <div className="ftActions">
            <input
              type="file"
              hidden
              ref={input}
              accept=".json,application/json"
              aria-label="导入席位评分"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) request("vote", {}, file);
              }}
            />
            <button
              type="button"
              disabled={disabled || panel.state !== "collecting"}
              onClick={() => input.current?.click()}
            >
              <FileUp />
              导入评分票
            </button>
            <button
              type="button"
              disabled={disabled || panel.state !== "ready"}
              className="primary"
              onClick={() => request("finish")}
            >
              <FileCheck2 />
              复算并揭晓
            </button>
          </div>
        </>
      ) : (
        <>
          <div className="ftSeatGrid">
            {review.decision.votes?.map((v) => (
              <span key={v.seat}>
                席位 {tag(v.seat)}　
                {v.winner
                  ? "首选 " + v.winner
                  : v.status === "tie"
                    ? "并列"
                    : "未达标"}
              </span>
            ))}
          </div>
          <small>
            已还原为主持页的 A / B /
            C。各项取最低分复算，须各席与复算均唯一选中同一张。分歧或并列保留原稿。
          </small>
          {review.decision.winner && (
            <p>
              可在「制作经验助手 → 审美不符」粘贴批次号，关联本次未采用的方案。
            </p>
          )}
        </>
      )}
      {live}
    </section>
  );
}
