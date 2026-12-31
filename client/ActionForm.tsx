import { useRef, useState, useContext, createContext } from "react";
import {
  digestField,
  emptyShape,
  fileDigest,
  isObject,
  itemShape,
  validateFields,
  type Fields,
  type Value,
  type Contract,
} from "./MaterialSchema";
import "./actionForm.css";

const Busy = createContext<(value: boolean) => void>(() => {});
const labels: Record<string, string> = {
  id: "编号",
  revision: "修订",
  equipment: "设备编号",
  sources: "来源清单",
  kind: "类别",
  claims: "待核对陈述",
  claim: "陈述",
  refs: "引用编号",
  wanted: "目标照片编号",
  photos: "照片清单",
  model_unit: "模型单位",
  tolerance_mm: "容差 mm",
  baselines: "基准尺寸",
  axis: "轴",
  model: "模型",
  drawing: "图纸",
  unit: "单位",
  points_mm: "顶点 mm",
  triangles: "三角面索引",
  reference_mm: "参考坐标 mm",
  export_mm: "导出坐标 mm",
  root: "根节点",
  assets: "资产",
  links: "关联",
  weak: "弱引用",
  embedded: "嵌入项",
  verified: "已验证",
  streams: "流股",
  direction: "流向",
  kg_s: "流量 kg/s",
  solids_pct: "固体含量 %",
  source: "来源",
  condition: "工况",
  start: "开始",
  end: "结束",
  tolerance_kg_s: "容差 kg/s",
  steady: "稳态",
  stages: "工序",
  main: "主线",
  recycle: "返料",
  normal: "法向量",
  offset_mm: "偏移 mm",
  particle: "颗粒",
  ports: "端口",
  path: "路径",
  p: "坐标",
  first: "起始",
  last: "末尾",
  aperture_mm: "筛孔 mm",
  guard_mm: "保护带 mm",
  grains: "颗粒列表",
  size_mm: "粒径 mm",
  mass_g: "质量 g",
  branch: "分支",
  motor: "电机",
  rpm: "转速 rpm",
  fps: "帧率",
  tolerance_rpm: "转速容差 rpm",
  parent: "上级",
  type: "类型",
  driving: "主动齿数",
  driven: "从动齿数",
  observed_rpm: "实测转速 rpm",
  sector: "扇区",
  phases: "阶段",
  phase: "阶段名称",
  vacuum: "真空",
  blow: "吹气",
  scrape: "刮料",
  origin: "起点",
  destination: "终点",
  start_frame: "起始帧",
  legs: "输送段",
  target: "目标",
  length_m: "长度 m",
  speed_m_s: "速度 m/s",
  dwell_s: "停留 s",
  arrive_frame: "到达帧",
  repeats: "重复纹样数",
  stride: "采样间隔",
  radius_a_mm: "半径 A mm",
  radius_b_mm: "半径 B mm",
  required_mm: "要求间隙 mm",
  keys: "关键帧",
  frame: "帧",
  exterior: "外观",
  part: "零件",
  deg: "角度 °",
  cutaway: "剖面",
  tolerance_frames: "容差帧数",
  tolerance_deg: "容差角度 °",
  cues: "提示点",
  subject: "主体",
  shots: "镜头清单",
  visible: "可见项",
  usage: "用途",
  library: "本地库",
  orders: "历史受理记录",
  author: "制作者",
  reviewer: "复核人",
  features: "特征",
  lower_mm: "下限 mm",
  upper_mm: "上限 mm",
  readings: "读数",
  measured_mm: "实测 mm",
  uncertainty_mm: "不确定度 mm",
  certificate: "证书编号",
  anchor: "定位依据",
  basis: "依据",
  load: "用电量",
  locked: "已锁定量",
  budget_cny: "预算 元",
  forecast: "预测值",
  step_mwh: "步长 MWh",
  exposure: "敞口",
  scenarios: "情景",
  price: "价格",
  order: "模拟编号",
  plan: "计划",
  filled: "成交量",
  frames: "总帧数",
  changed: "已修改",
  nodes: "节点",
  layer: "层级",
  parents: "上游节点",
  rate: "采样率",
  chapters: "章节",
  samples: "样本",
  line: "原文",
  container_ms: "容器时长 ms",
  decoded_samples: "解码样点数",
  original_pcm: "原始样点摘要",
  joined_pcm: "合成样点摘要",
  video: "视频",
  timebase: "时基",
  packets: "数据包",
  pts: "显示时间戳",
  duration: "时长",
  audio: "音频",
  edits: "改动区间",
  locks: "锁定项",
  patch: "局部修改",
  cold: "全量重做",
  use: "用途",
  licensed: "许可范围",
  title: "标题",
  player_title: "播放标题",
  expected: "预期清单",
  role: "角色",
  actual: "实际清单",
  locations: "原件位置",
  page: "页码",
  second: "第二次",
  quotes: "引用",
  at: "发生时刻",
  rules: "规则",
  from: "生效",
  until: "失效",
  approved: "已批准",
  priority: "优先级",
  roles: "角色列表",
  group: "分组",
  step: "步骤",
  ticket: "工单",
  events: "事件",
  occurred: "发生时间",
  state: "状态",
  zone: "区域",
  rollover: "日切时间",
  open: "补班",
  closed: "休假",
  intent: "意图",
  customer: "客户代号",
  card: "卡代号",
  bill: "账单代号",
  plans: "方案",
  prior: "上次状态",
  attempts: "尝试记录",
  actor: "操作人",
  request: "请求",
  resource: "资源",
  payload: "内容标识",
  can_create: "可创建",
  can_read: "可读取",
  session: "会话",
  context: "上下文",
  live: "当前有效",
  results: "结果",
  questions: "题目",
  prompt: "题干",
  options: "选项",
  label: "标签",
  answer: "答案",
  package: "材料包",
  private: "内部标识",
  manifest: "清单",
  student: "学员",
  teacher: "教师",
  documents: "依据文档",
  run: "运行",
  metrics: "指标",
  value: "值",
  file: "文件",
  pointer: "字段路径",
  evidence: "依据",
  category: "证据类别",
  caption: "说明",
  audience: "受众",
  candidates: "候选",
  topic: "主题",
  weight: "权重",
  scores: "评分",
  series: "系列",
  points: "数据点",
  correct: "正确",
  replay: "回放结果",
  runs: "运行记录",
  scope: "评测范围",
  hardware: "硬件",
  quant: "量化",
  workload: "任务",
  concurrency: "并发数",
  status: "状态",
  ttft_ms: "首字延迟 ms",
  total_ms: "总耗时 ms",
  tokens: "词元数",
  left: "左侧样本",
  right: "右侧样本",
  ms: "时长 ms",
  votes: "投票",
  judge: "评审",
  blind: "盲评",
  independent: "独立评审",
  pick: "选择",
  min_votes: "最少票数",
  permitted: "许可文档",
  retrieved: "检索命中",
  support: "支持证据",
  cited: "已引用",
  components: "组件",
  flows: "数据流",
  src: "源",
  dst: "去向",
  sensitive: "敏感",
  offline: "离线",
  observation: "观测记录",
  brand: "品牌",
  closing: "结尾",
  seconds: "时长 秒",
  topics: "主题清单",
  objects: "对象",
  color: "颜色",
  trigger: "触发条件",
  metric: "指标",
  terms: "术语",
  zh: "中文",
  en: "英文",
  hz: "采样率 Hz",
  tolerance: "容差",
  words: "词语",
  word: "词",
  sample: "样点",
  action: "动作帧",
  proxy: "代理",
  permission: "权限",
  fine: "精剪",
  before: "修改前",
  camera: "摄影机",
  knowledge: "知识",
  narration: "旁白",
  captions: "字幕",
  engine: "引擎",
  timing: "节奏",
  after: "修改后",
  motion: "运动",
  keyframes: "关键帧",
  pixels: "像素数",
  hash: "摘要",
  width: "宽度",
  height: "高度",
  tolerance_ms: "容差 ms",
  probe: "实测",
  video_end_ms: "视频尾点 ms",
  codec: "编码",
  end_ms: "尾点 ms",
  container_end_ms: "容器尾点 ms",
  script: "脚本",
  project: "工程",
  data: "数据",
  subtitles: "字幕",
  poster: "封面",
  review: "复核",
  received: "已接收",
  heard: "已试听",
  watched: "已观看",
};
export const fieldLabel = (k: string) =>
  Object.hasOwn(labels, k) ? labels[k] : k;

function ObjectKeys({
  value,
  shape,
  write,
}: {
  value: Fields;
  shape: Fields;
  write: (v: Value) => void;
}) {
  const [key, setKey] = useState("");
  const [original, choose] = useState("");
  const name = key.trim();
  const valid =
    name.length > 0 &&
    name.length <= 120 &&
    !name.startsWith("__") &&
    !Object.hasOwn(value, name) &&
    !["constructor", "prototype"].includes(name);
  return (
    <div>
      <label>
        自定义字段
        <select value={original} onChange={(e) => choose(e.target.value)}>
          <option value="">新增一项</option>
          {Object.keys(value).map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
      </label>
      <label>
        名称
        <input
          value={key}
          maxLength={120}
          onChange={(e) => setKey(e.target.value)}
        />
      </label>
      <div className="adRow">
        <button
          type="button"
          disabled={!valid}
          onClick={() => {
            const next = {
              ...value,
              [name]: original
                ? value[original]
                : emptyShape(Object.values(shape)[0]),
            };
            if (original) delete next[original];
            write(next);
            choose("");
            setKey("");
          }}
        >
          {original ? "更名" : "新增"}
        </button>
        <button
          type="button"
          disabled={!original || Object.keys(value).length < 2}
          onClick={() => {
            const next = { ...value };
            delete next[original];
            write(next);
            choose("");
          }}
        >
          移除所选字段
        </button>
      </div>
    </div>
  );
}

function VideoProbe({ read }: { read: (v: Fields) => void }) {
  const busy = useContext(Busy);
  const [status, say] = useState("");
  const ref = useRef<HTMLInputElement>(null);
  return (
    <label>
      从本地视频读取尺寸与容器时长
      <input
        type="file"
        ref={ref}
        accept="video/*"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          e.target.value = "";
          busy(true);
          const video = document.createElement("video");
          const url = URL.createObjectURL(file);
          const cleanup = () => {
            clearTimeout(timer);
            video.onloadedmetadata = null;
            video.onerror = null;
            URL.revokeObjectURL(url);
            busy(false);
          };
          const fail = () => {
            cleanup();
            say("未能读取视频，请手动核对。");
          };
          const timer = setTimeout(fail, 10000);
          video.preload = "metadata";
          video.onerror = fail;
          video.onloadedmetadata = () => {
            if (!(
              video.videoWidth &&
              video.videoHeight &&
              Number.isFinite(video.duration)
            ))
              return fail();
            if (ref.current) {
              read({
                width: video.videoWidth,
                height: video.videoHeight,
                container_end_ms: Math.round(video.duration * 1000),
              });
              say("已填尺寸与容器时长。请另核对帧率、编码及各轨尾点。");
            }
            cleanup();
          };
          video.src = url;
        }}
      />
      <span role="status">{status}</span>
    </label>
  );
}

type Prop = {
  shape: Value;
  value: Value;
  name: string;
  title: string;
  path: string;
  write: (v: Value) => void;
};
function Field({ shape, value, name, title, path, write }: Prop) {
  const busy = useContext(Busy);
  const [message, say] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const revision = useRef(0);
  const latest = useRef(write);
  latest.current = write;
  if (Array.isArray(shape) && Array.isArray(value)) {
    const item = itemShape(shape, name);
    return (
      <details className="schemaBranch" open>
        <summary>
          {title} · {value.length} 项
        </summary>
        {value.map((x, i) => (
          <div className="schemaItem" key={i}>
            <Field
              name={name}
              shape={item}
              value={x}
              path={path + "[" + (i + 1) + "]"}
              title={"第 " + (i + 1) + " 项"}
              write={(v) =>
                latest.current(value.map((a, n) => (n === i ? v : a)))
              }
            />
            <div className="adRow">
              <button
                type="button"
                disabled={!i}
                onClick={() => {
                  const next = value.slice();
                  next.splice(i - 1, 0, ...next.splice(i, 1));
                  write(next);
                }}
              >
                上移
              </button>
              <button
                type="button"
                onClick={() => write(value.filter((_, n) => n !== i))}
              >
                移除第 {i + 1} 项
              </button>
            </div>
          </div>
        ))}
        <button
          type="button"
          onClick={() => write([...value, emptyShape(item, "[]")])}
        >
          添加{title}
        </button>
      </details>
    );
  }
  if (isObject(shape) && isObject(value)) {
    const dynamic = ["terms", "scores", "documents"].includes(name);
    const fields = dynamic
      ? Object.keys(value).map((k) => [k, Object.values(shape)[0]] as const)
      : Object.entries(shape);
    return (
      <fieldset className="schemaBranch">
        <legend>{title}</legend>
        {fields.map(([k, s]) => (
          <Field
            key={k}
            name={k}
            shape={s}
            value={value[k]}
            title={fieldLabel(k)}
            path={path ? path + "." + k : k}
            write={(v) => write({ ...value, [k]: v })}
          />
        ))}
        {dynamic && <ObjectKeys shape={shape} value={value} write={write} />}
        {name === "probe" && Object.hasOwn(shape, "container_end_ms") && (
          <VideoProbe read={(v) => write({ ...value, ...v })} />
        )}
      </fieldset>
    );
  }
  if (typeof shape === "boolean" || shape === null)
    return (
      <label>
        {title}
        <select
          data-field={path}
          value={value == null ? "" : String(value)}
          onChange={(e) =>
            write(e.target.value === "" ? null : e.target.value === "true")
          }
        >
          <option value="">未指定</option>
          <option value="true">是</option>
          <option value="false">否</option>
        </select>
      </label>
    );
  const number = typeof shape === "number";
  if (typeof shape === "object")
    return <p role="alert">{title} 格式不符，请核对材料。</p>;
  return (
    <div>
      <label>
        {title}
        <input
          data-field={path}
          type={number ? "number" : "text"}
          step={number ? "any" : undefined}
          value={value == null ? "" : String(value)}
          placeholder={
            digestField(shape, name) ? "SHA-256" : String(shape).slice(0, 60)
          }
          onChange={(e) => {
            revision.current++;
            write(
              number
                ? Number.isFinite(e.target.valueAsNumber)
                  ? e.target.valueAsNumber
                  : null
                : e.target.value,
            );
          }}
        />
      </label>
      {digestField(shape, name) && (
        <label>
          从本地文件计算摘要，原件不上传
          <input
            type="file"
            ref={fileRef}
            onChange={async (e) => {
              const file = e.target.files?.[0];
              if (!file) return;
              busy(true);
              const ticket = ++revision.current;
              e.target.value = "";
              say("正在读取…");
              try {
                const hash = await fileDigest(file);
                if (ticket === revision.current && fileRef.current) {
                  latest.current(hash);
                  say("已计算 SHA-256");
                }
              } catch (err) {
                if (ticket === revision.current) say((err as Error).message);
              } finally {
                busy(false);
              }
            }}
          />
          <span role="status">{message}</span>
        </label>
      )}
    </div>
  );
}

export default function ActionForm({
  action,
  seed,
  write,
  apply,
  disabled,
}: {
  action: Contract;
  seed?: Fields;
  write: (v: Fields) => void;
  apply: (v: Fields) => void;
  disabled: boolean;
}) {
  const [error, fail] = useState("");
  const [pending, busy] = useState(false);
  const value = seed ?? (emptyShape(action.example) as Fields);
  return (
    <details data-action={action.id} className="adForm schemaForm" open>
      <summary>{action.title} · 逐项填表</summary>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          e.stopPropagation();
          if (pending || disabled) return;
          try {
            validateFields(action, value);
            fail("");
            apply(value);
          } catch (err) {
            const detail = (err as Error).message;
            fail(detail);
            const input = Array.from(
              e.currentTarget.querySelectorAll<HTMLElement>("[data-field]"),
            ).find((x) => x.dataset.field === detail.split(" · ")[0]);
            if (input) {
              for (let el = input.parentElement; el; el = el.parentElement)
                if (el.tagName === "DETAILS") el.setAttribute("open", "");
              input.focus();
            }
          }
        }}
      >
        <Busy.Provider value={busy}>
          <fieldset disabled={disabled || pending}>
            <Field
              title="按目录填写，灰字仅供参考"
              path=""
              shape={action.example}
              value={value}
              name=""
              write={(v) => {
                fail("");
                write(v as Fields);
              }}
            />
            {error && <p role="alert">{error}</p>}
            <button type="submit">应用表单数据</button>
          </fieldset>
        </Busy.Provider>
      </form>
    </details>
  );
}
