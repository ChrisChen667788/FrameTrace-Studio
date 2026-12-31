import { useState } from "react";
import { ArrowUpRight, ChevronDown } from "lucide-react";
import "./briefReview.css";

type Delta = {
  reason: string;
  before: string;
  after: string;
  sourceSpan: [number, number] | null;
};
type Row = {
  line: number;
  candidate: string;
  wordingChanged: boolean;
  issues: Delta[];
};
export function BriefReview({
  rows,
  name,
  locate,
}: {
  rows: Row[];
  name: string;
  locate: (line: number, span?: [number, number]) => void;
}) {
  const [open, expand] = useState(false);
  const changes = rows.filter((row) => row.issues.length > 0);
  const rephrased = rows.filter(
    (row) => row.wordingChanged && !row.issues.length,
  );
  return (
    <details
      className="briefDiff"
      onToggle={(e) => expand(e.currentTarget.open)}
    >
      <summary>
        <ChevronDown />
        <strong>{name}</strong>
        <span className={changes.length ? "ftFlag" : ""}>
          {changes.length ? changes.length + " 行有风险" : "未发现规则差异"}
          {rephrased.length > 0 && " · " + rephrased.length + " 行改写"}
        </span>
      </summary>
      {open && (
        <>
          <small>
            仅对照可识别的数值、单位与关键词。换算、语义和因果仍须人工复核。
          </small>
          {rows.map((row) => (
            <div key={row.line} className="briefRow">
              <button
                aria-label={name + " 对照原文第 " + row.line + " 行"}
                onClick={() => locate(row.line)}
              >
                L{row.line} <ArrowUpRight />
              </button>
              <div>
                <p>{row.candidate.trim() || "本行缺稿"}</p>
                {row.issues.length === 0 ? (
                  <small>
                    {row.wordingChanged ? "措辞已变，请核对含义" : "原文照录"}
                  </small>
                ) : (
                  <ul>
                    {row.issues.map((delta, i) => (
                      <li key={i}>
                        <button
                          title="定位原文"
                          onClick={() =>
                            locate(row.line, delta.sourceSpan ?? undefined)
                          }
                        >
                          <span>{delta.reason}</span>
                          <bdi>
                            {delta.before || "无"} → {delta.after || "无"}
                          </bdi>
                          <ArrowUpRight />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          ))}
        </>
      )}
    </details>
  );
}
