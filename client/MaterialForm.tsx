import { CircuitForm } from "./Circuit";
import { SlurryForm } from "./Slurry";
import { useState, useId, Fragment } from "react";
import { ClipboardList, ChevronDown, Check } from "lucide-react";

const templates: Record<string, Record<string, string>> = {
  plant_circuit: { stages: "工序", main: "主线", recycle: "返料" },
  plant_slurry: {
    streams: "流股、来源与计量时间窗",
    steady: "稳态确认",
    tolerance_kg_s: "绝对容差",
  },
  power_balance: {
    basis: "计量口径",
    load: "用电量 · MWh",
    self_used: "自发自用 · MWh",
    locked: "已锁定量 · MWh",
  },
  plant_sampling: {
    rpm: "实际转速 · rpm",
    repeats: "每圈重复纹样数",
    fps: "原始帧率 · fps",
    stride: "采样间隔 · 帧",
  },
  bank_day: {
    zone: "机构时区 · 如 Asia/Shanghai",
    at: "发生时刻 · 含时区偏移",
    rollover: "日切时间 · HH:mm",
    open: "补班日期 · 逗号分隔",
    closed: "休假日期 · 逗号分隔",
  },
  film_budget: {
    frames: "总帧数",
    frame_seconds: "预跑各帧秒数 · 首帧冷启，逗号分隔",
    encode_fps: "编码帧率",
    frame_bytes: "单帧字节",
    free_bytes: "可用磁盘字节",
    reserve_bytes: "预留磁盘字节",
    output_bytes: "成片预估字节",
    vram_free_mb: "空闲显存 · MB",
    vram_peak_mb: "峰值显存 · MB",
    vram_reserve_mb: "保留显存 · MB",
  },
};

const groups: Record<string, string> = {
  frames: "渲染与编码",
  frame_bytes: "磁盘预算",
  vram_free_mb: "显存预算",
};
export function formFields(id: string) {
  return Object.hasOwn(templates, id) ? templates[id] : undefined;
}
const calendarDate = (value: string) => {
  if (!/^\d{4}-\d\d-\d\d$/.test(value)) return false;
  const d = new Date(value + "T00:00:00Z");
  return Number.isFinite(d.valueOf()) && d.toISOString().slice(0, 10) === value;
};
function validate(id: string, k: string, v: string, all: FormData) {
  if (!v && !["open", "closed"].includes(k))
    return "请填写" + templates[id][k].split(" · ")[0];
  if (id === "power_balance" && k !== "basis") {
    if (!/^(0|[1-9]\d{0,11})(\.\d{1,6})?$/.test(v))
      return "用非负十进制表示，整数最多 12 位，小数最多 6 位";
    const units = (s: string) => {
      const [whole, dec = ""] = String(all.get(s) || 0).split(".");
      return BigInt(whole + dec.padEnd(6, "0"));
    };
    if (k === "self_used" && units(k) > units("load"))
      return "自发自用不能超过总用电量";
    if (k === "locked" && units(k) > units("load") - units("self_used"))
      return "已锁定量不能超过净用电量";
  }
  if (
    k === "at" &&
    (!calendarDate(v.slice(0, 10)) ||
      !/^.{10}T.+(Z|[+-]\d\d:?\d\d)$/.test(v) ||
      !Number.isFinite(Date.parse(v)))
  )
    return "请输入带时区的时刻，如 2025-01-06T02:00:00+08:00";
  if (k === "rollover" && !/^([01]\d|2[0-3]):[0-5]\d$/.test(v))
    return "按 24 小时制填写，如 03:00";
  if ((k === "open" || k === "closed") && v) {
    const dates = v.split(/[,，]/).map((x) => x.trim());
    if (dates.some((d) => !calendarDate(d)))
      return "请使用有效的 YYYY-MM-DD 日期，多项以逗号分隔";
    if (new Set(dates).size !== dates.length) return "请删除重复日期";
    if (
      k === "closed" &&
      String(all.get("open"))
        .split(/[,，]/)
        .some((d) => dates.includes(d.trim()))
    )
      return "同一天不能既补班又休假";
  }
  if (k === "rpm" && +v === 0) return "实际转速不能为零，反转可填负数";
  if (["fps", "encode_fps"].includes(k) && +v <= 0) return "请填写大于零的帧率";
  if (
    ["stride", "repeats"].includes(k) &&
    (!Number.isInteger(+v) || +v < 1 || +v > 10000)
  )
    return "填入 1 至 10000 之间的整数";
  if (id === "film_budget") {
    if (k === "frame_seconds") {
      const times = v.split(/[,，]/);
      if (
        times.length < 3 ||
        times.length > 500 ||
        times.some((t) => !(+t >= 0.0001 && +t <= 86400))
      )
        return "需 3 至 500 个帧耗时，含冷启帧。每项 0.0001 至 86400 秒";
    } else if (k === "frames" || k.endsWith("_bytes")) {
      const min = ["free_bytes", "reserve_bytes"].includes(k) ? 0 : 1;
      if (!Number.isSafeInteger(+v) || +v < min)
        return "请填写不小于 " + min + " 的整数";
    } else if (k.startsWith("vram_") && +v < (k === "vram_peak_mb" ? 1 : 0))
      return "峰值至少为 1 MB，其他显存不得为负";
  }
  return "";
}
export default function MaterialForm({
  id,
  seed,
  expanded,
  onChange,
  onSave,
}: {
  id: string;
  seed?: Record<string, string>;
  expanded?: boolean;
  onChange: (values: Record<string, string>) => void;
  onSave: (o: any) => void;
}) {
  const [basis, setBasis] = useState(seed?.basis || "net"),
    [err, fail] = useState({ key: "", message: "" });
  const uid = useId();

  if (id === "plant_circuit")
    return <CircuitForm seed={seed} onChange={onChange} onSave={onSave} />;
  if (id === "plant_slurry")
    return <SlurryForm seed={seed} onChange={onChange} onSave={onSave} />;
  const fields = formFields(id);
  if (!fields) return null;
  return (
    <details className="adForm" open={expanded || undefined}>
      <summary>
        <ClipboardList />
        逐项填表 <ChevronDown className="adEnd" />
      </summary>
      <form
        noValidate
        onChange={(e) => {
          if (e.target.name === err.key || e.target.name === "basis")
            fail({ key: "", message: "" });
          const values = Object.fromEntries(
            Array.from(new FormData(e.currentTarget), ([k, v]) => [
              k,
              String(v),
            ]),
          );
          onChange(values);
        }}
        onSubmit={(e) => {
          e.preventDefault();
          e.stopPropagation();
          const entries = new FormData(e.currentTarget);
          const out: Record<string, any> = {};
          for (const [k, x] of entries.entries()) {
            const v = String(x).trim();
            const error = validate(id, k, v, entries);
            if (error) {
              fail({ key: k, message: error });
              const control = e.currentTarget.elements.namedItem(
                k,
              ) as HTMLInputElement;
              control?.focus();
              control?.scrollIntoView({ block: "center" });
              return;
            }
            if (id === "power_balance") {
              out.unit = "MWh";
              out[k] = v;
            } else if (["open", "closed", "frame_seconds"].includes(k)) {
              const parts = v ? v.split(/[,，]/).map((p) => p.trim()) : [];
              out[k] = k === "frame_seconds" ? parts.map(Number) : parts;
            } else out[k] = id === "bank_day" ? v : Number(v);
          }
          fail({ key: "", message: "" });
          onSave({ [id]: out });
        }}
      >
        {Object.entries(fields)
          .filter(([k]) => k !== "self_used" || basis === "gross")
          .map(([k, label]) => (
            <Fragment key={k}>
              {groups[k] && <strong className="adGroup">{groups[k]}</strong>}
              <label
                className={
                  id === "film_budget" &&
                  !["frame_seconds", "frames"].includes(k)
                    ? "adCompact"
                    : ""
                }
              >
                {label} {["open", "closed"].includes(k) && <small>选填</small>}
                {k === "basis" ? (
                  <select
                    name={k}
                    value={basis}
                    onChange={(e) => setBasis(e.target.value)}
                  >
                    <option value="net">净用电 · 已抵扣</option>
                    <option value="gross">总用电 · 待抵扣</option>
                  </select>
                ) : (
                  <input
                    aria-invalid={err.key === k}
                    aria-describedby={err.key === k ? uid : undefined}
                    defaultValue={seed?.[k] || ""}
                    name={k}
                    required={!["open", "closed"].includes(k)}
                    type={
                      id === "bank_day" || k === "frame_seconds"
                        ? "text"
                        : "number"
                    }
                    step="any"
                    placeholder={
                      k === "zone"
                        ? "Asia/Shanghai"
                        : k === "rollover"
                          ? "03:00"
                          : k === "at"
                            ? "2025-01-06T02:00:00+08:00"
                            : k === "frame_seconds"
                              ? "4.2, 1.2, 1.3, 1.4"
                              : k === "open" || k === "closed"
                                ? "YYYY-MM-DD"
                                : ""
                    }
                  />
                )}
                {err.key === k && (
                  <span id={uid} role="alert">
                    {err.message}
                  </span>
                )}
              </label>
            </Fragment>
          ))}
        <button type="submit">
          <Check />
          应用表单数据
        </button>
      </form>
    </details>
  );
}
export function Summary({ id, out }: { id: string; out: any }) {
  if (!out?.ok) return null;
  const summary: Record<string, string> = {
    power_balance:
      "净用电 " + out.net + " MWh · 未锁定 " + out.exposure + " MWh",
    bank_day: "业务日期 " + out.business_day + " · 机构时间 " + out.local,
    plant_sampling:
      "建议帧率至少 " +
      out.min_integer_fps +
      " fps · " +
      (out.stroboscopic || out.ambiguous
        ? "存在频闪或方向歧义"
        : "未触发采样风险"),
    film_budget:
      "分 " +
      out.batches +
      " 批 · 估时 " +
      out.total_s +
      " 秒 · 显存余量 " +
      out.vram_margin_mb +
      " MB",
  };
  return summary[id] ? <p className="adMeasure">{summary[id]}</p> : null;
}
