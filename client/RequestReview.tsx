import { ArrowRight, ArrowUpRight, Box } from "lucide-react";
import { compareRequests } from "./EditingPlace";
import { interpret, type Data, type Item } from "./model";
import "./requestReview.css";

export function RequestReview({
  text,
  data,
  items,
  busy,
  select,
  transfer,
}: {
  text: string;
  data: Data;
  items: Item[];
  busy: boolean;
  select: (s: string) => void;
  transfer: (q: string, item: Item) => void;
}) {
  const rows = compareRequests(text, data, interpret);
  const multiple = rows.length > 1;
  const targets = items.filter((x) => x.kind === "cad" && !x.archived);
  if (!multiple && !rows.some((r) => r.camera)) return null;
  return (
    <ol className="ftRequests" aria-label="逐项对照">
      {rows.map((row, i) => (
        <li key={i}>
          <div className="ftRequestTitle">
            <b>{row.object}</b>
            <span>{row.source}</span>
          </div>
          <div className="ftRequestDiff">
            <span>{row.before}</span>
            <ArrowRight aria-hidden />
            <b>{row.after}</b>
          </div>
          <small>{row.reason}</small>
          {row.camera && !data.params ? (
            targets.length ? (
              <div className="ftRequestActions">
                {targets.map((x) => (
                  <button
                    key={x.pid}
                    type="button"
                    disabled={busy}
                    onClick={() => transfer(row.source, x)}
                  >
                    <Box aria-hidden />
                    保留草稿并切换至 {x.title} · R{x.v}
                  </button>
                ))}
              </div>
            ) : (
              <small>暂无可切换的零件，请先创建工业资产。</small>
            )
          ) : multiple ? (
            <div className="ftRequestActions">
              <button
                type="button"
                disabled={busy}
                onClick={() => select(row.source)}
              >
                单独预览
                <ArrowUpRight aria-hidden />
              </button>
            </div>
          ) : null}
        </li>
      ))}
    </ol>
  );
}
