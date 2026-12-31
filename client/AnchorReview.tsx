import React, { useState } from "react";
type Candidate = {
  location: string;
  box: number[];
  pdf: string | null;
  ocr: string | null;
  confidence: number;
};
type Issue = {
  id: string;
  reason: string;
  candidates?: Candidate[];
  fingerprint?: string;
};
export function AnchorReview({
  body,
  issues,
  revise,
}: {
  body: string;
  issues: Issue[];
  revise: (data: string) => void;
}) {
  const input = JSON.parse(body);
  const [selected, pick] = useState(0),
    [row, focus] = useState(0);
  const [reviewer, actor] = useState(""),
    [reason, explain] = useState("");
  const issue = issues[selected];
  const item = input.citations.find((x: { id: string }) => x.id === issue?.id);
  const choices = issue?.candidates || [];
  const hit = choices[row];
  if (!issue || !item) return null;
  function propose(engine: string) {
    const decision = {
      location: hit.location,
      box: hit.box,
      engine,
      reviewer: reviewer.trim(),
      reason: reason.trim(),
      fingerprint: issue.fingerprint,
      until: input.document.until,
    };
    revise(
      JSON.stringify(
        { ...input, decisions: { ...input.decisions, [issue.id]: decision } },
        null,
        2,
      ),
    );
  }
  return (
    <div className="ft-anchors">
      <label>
        待核引文
        <select
          value={selected}
          onChange={(e) => {
            pick(+e.target.value);
            focus(0);
            explain("");
          }}
        >
          {issues.map((x, i) => (
            <option value={i} key={x.id}>
              {x.id} · {x.reason}
            </option>
          ))}
        </select>
      </label>
      <p>
        第 {item.page} 页 ·{" "}
        {item.frame == null ? "未标帧" : "第 " + item.frame + " 帧"} ·{" "}
        {item.line}
      </p>
      {hit && (
        <>
          <div className="ft-pagemap" aria-label="原页位置示意">
            {choices.map((c, i) => {
              const [left, top, right, bottom] = c.box;
              return (
                <i
                  key={i}
                  data-current={i === row}
                  style={{
                    top: top * 100 + "%",
                    left: left * 100 + "%",
                    width: (right - left) * 100 + "%",
                    height: (bottom - top) * 100 + "%",
                  }}
                />
              );
            })}
          </div>
          <label>
            候选位置
            <select
              value={row}
              onChange={(e) => {
                focus(+e.target.value);
                explain("");
              }}
            >
              {choices.map((x, i) => (
                <option key={x.location} value={i}>
                  {x.location} · OCR {(x.confidence * 100).toFixed(1)}%
                </option>
              ))}
            </select>
          </label>
          <p>
            PDF　{hit.pdf || "—"}
            <br />
            OCR　{hit.ocr || "—"}
          </p>
          <label>
            复核人代号
            <input
              value={reviewer}
              maxLength={48}
              onChange={(e) => actor(e.target.value)}
            />
          </label>
          <label>
            选用依据
            <input
              value={reason}
              maxLength={200}
              onChange={(e) => explain(e.target.value)}
            />
          </label>
          <small>仅改本次输入，加入后请重新核对。有效期沿用资料期限。</small>
          <div className="ft-files">
            {(["pdf", "ocr"] as const).map((k) => (
              <button
                key={k}
                disabled={!reviewer.trim() || !reason.trim() || !hit[k]}
                onClick={() => propose(k)}
              >
                选用 {k.toUpperCase()}
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
