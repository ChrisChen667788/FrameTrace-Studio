import { useState } from "react";
import {
  ArrowUpRight,
  ChevronDown,
  ChevronUp,
  Mountain,
  Zap,
  Landmark,
  Clapperboard,
} from "lucide-react";
import "./entryCases.css";

export const examples = [
  ["plant", "矿业", "滤扇追踪", Mountain],
  ["power", "电力", "购电敞口", Zap],
  ["bank", "金融", "跨日回执", Landmark],
  ["film", "大模型", "评测口径", Clapperboard],
] as const;
export const deliveries = [
  ["film", "成片"],
  ["asset", "可编辑工程"],
  ["both", "工程和成片"],
] as const;
export type CasePreview = {
  id: (typeof examples)[number][0];
  delivery: (typeof deliveries)[number][0];
};

const displayKey = "ft.cases.collapsed.v1";
export function EntryCases({
  preview,
}: {
  preview: (sample: CasePreview) => void;
}) {
  const [folded, fold] = useState(() => {
    try {
      return localStorage.getItem(displayKey) === "true";
    } catch {
      return false;
    }
  });
  const [delivery, select] = useState<CasePreview["delivery"]>("both");
  return (
    <div
      className="caseStrip"
      role="region"
      aria-label="本地案例"
      data-folded={folded}
    >
      <button
        className="caseToggle"
        aria-expanded={!folded}
        aria-controls="casePicker"
        title={folded ? "展开本地案例" : "收起本地案例"}
        onClick={() => {
          fold(!folded);
          try {
            localStorage.setItem(displayKey, String(!folded));
          } catch {
            /* Tab only. */
          }
        }}
      >
        {folded ? <ChevronDown /> : <ChevronUp />}本地案例
      </button>
      {!folded && (
        <label>
          交付
          <select
            aria-label="案例交付目标"
            value={delivery}
            onChange={(e) => select(e.target.value as CasePreview["delivery"])}
          >
            {deliveries.map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
      )}
      <div id="casePicker" hidden={folded}>
        {examples.map(([id, domain, task, Icon]) => (
          <button
            key={id}
            type="button"
            aria-haspopup="dialog"
            aria-label={domain + " · " + task + "预演"}
            onClick={() => preview({ id, delivery })}
          >
            <Icon />
            <span>{domain}</span>
            <small>{task}</small>
            <ArrowUpRight />
          </button>
        ))}
      </div>
      <span>本机预演 · 不计费</span>
    </div>
  );
}
