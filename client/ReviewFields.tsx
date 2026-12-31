import {
  markerPage,
  markerPageSize,
  markerSearch,
  moveMarker,
  type Marker,
  type ReviewSet,
} from "./PinTime";
import { composing } from "./EditKeys";
import React, { useState } from "react";
import { Plus, Trash2, ChevronRight } from "lucide-react";

type Scalar = string | number | boolean | null;
type Data = Scalar | Data[] | { [key: string]: Data };
type Update = (v: Data) => void;
const titles: Record<string, string> = {
  id: "编号",
  mix_pcm_sha256: "混音样点 SHA-256（可选）",
  name: "名称",
  label: "标签",
  domain: "案例领域",
  mode: "打开方式",
  description: "说明",
  revision: "修订",
  kind: "类型",
  scope: "适用范围",
  sample: "样例",
  inputs: "输入",
  outputs: "输出",
  task: "任务",
  user: "用户",
  project: "项目",
  stage: "工序",
  duration: "时长",
  note: "批注",
  customer: "客户代号",
  title: "标题",
  reason: "原因",
  source: "来源",
  url: "地址",
  data: "数据",
  width: "宽度",
  height: "高度",
  frame: "帧",
  date: "日期",
  version: "版本",
  events: "事件",
  endpoint: "端点",
  ranking: "候选顺序",
  steps: "步骤",
  annotations: "标注",
  assets: "素材",
  locale: "语言",
  brand: "保留原名",
  part: "零件",
  depth_mm: "深度 (mm)",
  radius_mm: "半径 (mm)",
  holes: "孔位",
  enabled: "启用",
  cancel: "撤销",
  fields: "字段",
  amount: "金额",
  value: "数值",
  unit: "单位",
  language: "语言",
  site: "场站",
  page: "页码",
  text: "正文",
  query: "查询",
  limit: "上限",
  start: "起点",
  end: "终点",
  target: "目标",
  delay: "延时",
  before: "修改前",
  after: "修改后",
  permissions: "权限",
  order: "订单",
  sources: "来源",
  samples: "样本",
  service: "服务",
  metrics: "指标",
  voice: "声音",
  number: "序号",
  session: "会话",
  spec: "规格参数",
  seconds: "时长（秒）",
  dialogue: "旁白",
  ranges: "区间",
  music: "配乐",
  grant: "授权",
  holder: "授权方代号",
  duck_db: "对白闪避 (dB)",
  offset_frame: "节拍起始帧",
  origin: "来源类型",
  bpm: "目标 BPM",
  stems: "分轨",
  wav: "WAV 内容",
  fps_num: "帧率分子",
  fps_den: "帧率分母",
};
function fields(value: Data) {
  return Array.isArray(value) ? value.length : Object.keys(value || {}).length;
}
function Leaf({
  title,
  value,
  write,
}: {
  title: string;
  value: Scalar;
  write: Update;
}) {
  if (value === null)
    return (
      <div className="ft-leaf">
        {title}
        <small>未指定 · 可在源码填写</small>
      </div>
    );
  if (typeof value === "boolean")
    return (
      <label className="ft-leaf">
        {title}
        <input
          type="checkbox"
          checked={value}
          onChange={(e) => write(e.target.checked)}
        />
      </label>
    );
  if (typeof value === "number")
    return (
      <label className="ft-leaf">
        {title}
        <input
          type="number"
          required
          step="any"
          defaultValue={value}
          onChange={(e) => {
            const v = e.target.valueAsNumber;
            if (Number.isFinite(v)) write(v);
          }}
        />
      </label>
    );
  if (value.length > 4096)
    return (
      <div className="ft-leaf">
        {title}
        <small>{value.length.toLocaleString()} 字符 · 请用文件替换</small>
      </div>
    );
  return (
    <label className="ft-leaf">
      {title}
      {value.includes("\n") || value.length > 80 ? (
        <textarea
          rows={3}
          value={value}
          onChange={(e) => write(e.target.value)}
        />
      ) : (
        <input value={value} onChange={(e) => write(e.target.value)} />
      )}
    </label>
  );
}
function Item({
  field,
  value,
  write,
}: {
  field: string;
  value: Data;
  write: Update;
}) {
  const [open, toggle] = useState(false);
  const title = Object.hasOwn(titles, field) ? titles[field] : field;
  if (value === null || typeof value !== "object")
    return <Leaf title={title} value={value} write={write} />;
  return (
    <details
      className="ft-branch"
      onToggle={(e) => {
        if (e.target === e.currentTarget) toggle(e.currentTarget.open);
      }}
    >
      <summary>
        <ChevronRight />
        {title}
        <small>{fields(value)} 项</small>
      </summary>
      {open && <Tree value={value} write={write} />}
    </details>
  );
}
function Tree({
  value,
  write,
}: {
  value: Data[] | Record<string, Data>;
  write: Update;
}) {
  const [limit, expand] = useState(24);
  const [serial, bump] = useState(0);
  const count = fields(value);
  const list = Array.isArray(value);
  const keys = list
    ? Array.from({ length: Math.min(limit, count) }, (_, k) => String(k))
    : Object.keys(value).slice(0, limit);
  return (
    <>
      {keys.map((k) => (
        <div className="ft-line" key={serial + "." + k}>
          <Item
            field={list ? "第 " + (Number(k) + 1) + " 项" : k}
            value={list ? value[Number(k)] : value[k]}
            write={(v) => {
              if (list) {
                const a = value.slice();
                a[Number(k)] = v;
                write(a);
              } else write({ ...value, [k]: v });
            }}
          />
          {list && count > 1 && (
            <button
              title="移除该项"
              aria-label={"移除第 " + (Number(k) + 1) + " 项"}
              onClick={() => {
                bump(serial + 1);
                write(value.filter((_, j) => j !== Number(k)));
              }}
            >
              <Trash2 />
            </button>
          )}
        </div>
      ))}
      {count > limit ? (
        <button onClick={() => expand(limit + 24)}>
          显示更多 · 还剩 {count - limit} 项
        </button>
      ) : list && count > 0 ? (
        <button onClick={() => write([...value, value[count - 1]])}>
          <Plus />
          复制末项
        </button>
      ) : null}
    </>
  );
}
export function ReviewFields({
  text,
  onChange,
  n,
}: {
  text: string;
  onChange: (text: string) => void;
  n: number;
}) {
  const write = (v: Data) => onChange(JSON.stringify(v, null, 2));
  let v;
  try {
    v = JSON.parse(text);
    if (
      !v ||
      typeof v !== "object" ||
      Array.isArray(v) ||
      JSON.stringify(v, null, 2) !== text
    )
      throw Error();
  } catch {
    return (
      <p role="status">
        请使用源码检查原始格式。表单仅编辑规范化示例，以免改写重复字段或丢失数值精度。
      </p>
    );
  }
  if (n === 92 && Object.keys(v).length === 2 && "domain" in v && "mode" in v)
    return (
      <div className="ft-fields">
        <label>
          选择案例
          <select
            value={v.domain}
            onChange={(e) => write({ ...v, domain: e.target.value })}
          >
            <option value="mechanical">机械 · 截面孔位</option>
            <option value="power">电力 · 场站归属</option>
            <option value="bank">金融 · 原件定位</option>
            <option value="film">模型 · 指标溯源</option>
          </select>
        </label>
        <label>
          操作
          <select
            value={v.mode}
            onChange={(e) => write({ ...v, mode: e.target.value })}
          >
            <option value="read">只读试看</option>
            <option value="copy">另存空白模板</option>
          </select>
        </label>
        <p>
          先试看样例。切换为「另存空白模板」再核对，可下载空白输入，不带示例值。
        </p>
      </div>
    );
  return (
    <div className="ft-fields">
      <Tree value={v} write={write} />
    </div>
  );
}

export function FrameIndex({
  markers,
  bound,
  locate,
  resume,
}: {
  markers: Marker[];
  bound?: boolean;
  resume?: ReviewSet;
  locate?: (
    index: number,
    target: ReviewSet["target"],
    scale: number,
    shortcuts: ReviewSet["shortcuts"],
  ) => void;
}) {
  const [selected, set] = useState(resume?.index ?? 0),
    [query, search] = useState(""),
    [scale, zoom] = useState(resume?.scale ?? 1),
    [keys, map] = useState<ReviewSet["shortcuts"]>(
      resume?.shortcuts ?? "arrow",
    );
  const list = React.useRef<HTMLDivElement>(null);
  const index = React.useMemo(() => markerSearch(markers), [markers]);
  const results = React.useMemo(() => index(query), [index, query]);
  const current = results.includes(selected) ? selected : results[0];
  const page = markerPage(results, current);
  const requested = React.useRef<number | null>(null);
  function focusVisible(i: number) {
    const target = list.current?.querySelector<HTMLButtonElement>(
      `[data-marker-index="${i}"]`,
    );
    if (!target) return false;
    target.focus();
    return true;
  }
  function focusMarker(i: number) {
    if (!results.includes(i)) return;
    requested.current = focusVisible(i) ? null : i;
    set(i);
  }
  React.useLayoutEffect(() => {
    if (requested.current != null) {
      focusVisible(requested.current);
      requested.current = null;
    }
  });
  React.useEffect(() => {
    search("");
    set(resume?.index ?? 0);
    if (resume && !focusVisible(resume.index)) requested.current = resume.index;
  }, [markers, resume]);
  const row = markers[current];
  if (!markers.length) return null;
  return (
    <section
      className="ft-markers"
      aria-label="按帧复查"
      onKeyDown={(e) => {
        if (
          composing(e.nativeEvent) ||
          e.metaKey ||
          e.ctrlKey ||
          e.altKey ||
          e.shiftKey ||
          e.repeat ||
          e.defaultPrevented
        )
          return;
        const target = e.target as HTMLElement;
        const item = target.closest<HTMLElement>("[data-marker-index]");
        const next = item
          ? moveMarker(results, Number(item.dataset.markerIndex), e.key, keys)
          : target.matches("[data-marker-query]") && e.key === "Enter"
            ? current
            : undefined;
        if (next == null) return;
        e.preventDefault();
        e.stopPropagation();
        focusMarker(next);
      }}
    >
      <div className="ft-lab-row">
        <select
          aria-label="前后标注快捷键"
          value={keys}
          onChange={(e) => map(e.target.value === "jk" ? "jk" : "arrow")}
        >
          <option value="arrow">← → 切换</option>
          <option value="jk">J K 切换</option>
        </select>
        <button onClick={() => zoom(scale === 2 ? 1 : scale + 0.5)}>
          缩放 {scale * 100}%
        </button>
      </div>
      <div className="ft-marker-search">
        <input
          type="search"
          data-marker-query
          aria-label="搜索标注"
          placeholder="会话、步骤、依据、批注或 F24-F72"
          maxLength={160}
          value={query}
          autoComplete="off"
          onChange={(e) => search(e.target.value)}
        />
        <span role="status">
          {results.length} / {markers.length}
        </span>
      </div>
      {!row ? (
        <p>没有匹配的标注。请更换关键词或清空搜索。</p>
      ) : (
        <>
          {results.length > markerPageSize && (
            <div className="ft-marker-pages">
              <button
                type="button"
                disabled={page.previous == null}
                onClick={() => focusMarker(page.previous)}
              >
                上一页
              </button>
              <span>
                {page.start + 1}–{page.start + page.rows.length} /{" "}
                {results.length}
              </span>
              <button
                type="button"
                disabled={page.next == null}
                onClick={() => focusMarker(page.next)}
              >
                下一页
              </button>
            </div>
          )}
          <select
            aria-label="按步骤与依据定位标注"
            value={current}
            onChange={(e) => focusMarker(Number(e.target.value))}
          >
            {page.rows.map((i) => {
              const m = markers[i];
              return (
                <option key={m.id} value={i}>
                  {m.session} / {m.step} · {m.source} · {m.id} · F{m.frame}
                </option>
              );
            })}
          </select>
          <div className="ft-files" ref={list}>
            {page.rows.map((i) => {
              const m = markers[i];
              return (
                <button
                  key={i}
                  type="button"
                  data-marker
                  data-marker-index={i}
                  title={m.id + " · " + m.source + " · " + m.description}
                  aria-label={"帧 " + m.frame + " · " + m.id + " · " + m.step}
                  aria-keyshortcuts={
                    keys === "arrow"
                      ? "ArrowLeft ArrowRight Home End PageUp PageDown"
                      : "J K Home End PageUp PageDown"
                  }
                  aria-pressed={i === current}
                  onClick={() => focusMarker(i)}
                >
                  帧 {m.frame}
                  {(markers[i - 1]?.frame === m.frame ||
                    markers[i + 1]?.frame === m.frame) &&
                    " · " + m.id}
                </button>
              );
            })}
          </div>
          <output aria-live="polite">
            <strong>
              {row.session} / {row.step} · {row.source}
            </strong>
            <p style={{ fontSize: scale + "em" }}>
              {row.id} · {row.description} · F{row.frame} · {row.ms} ms
            </p>
          </output>
          {locate && (
            <>
              <p>
                {bound
                  ? "已匹配本版母带摘要与帧率。质检标注仅定位原片，切换到单镜时自动换算。"
                  : "请核对目标时间线与来源是否一致。按源时基换算。"}
                跳转后点「返回专项依据」找回本次输入和标注。仅本页暂存，移除定位或刷新即清除。
              </p>
              <div className="ft-lab-row">
                {!bound && (
                  <button onClick={() => locate(current, "rough", scale, keys)}>
                    定位四轨草剪
                  </button>
                )}
                <button onClick={() => locate(current, "master", scale, keys)}>
                  定位原片
                </button>
                {!bound && (
                  <button onClick={() => locate(current, "mix", scale, keys)}>
                    定位曲线合成
                  </button>
                )}
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}
