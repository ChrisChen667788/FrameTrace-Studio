export type Shot = {
  caption?: string;
  lexicon?: Record<string, string>;
  wpm?: number;
  lead?: number;
  tail?: number;
  window?: number;
  motion?: "auto" | "steps" | "indexer";
  in_frame?: number;
  note?: string;
  origin?: string;
  id: string;
  title: string;
  text: string;
  narration: string;
  locked: boolean;
  quote: string;
  source: string;
  asset: string;
};
export type Data = {
  reference: string;
  pins: Record<string, { x: number; y: number; value: number }>;
  title: string;
  kind: string;
  params: any;
  shots: Shot[];
  heat: number | null;
  theme: string;
  voice: boolean;
};
export type Item = {
  archived?: boolean;
  pid: string;
  v: number;
  title: string;
  kind: string;
};
export type Rev = {
  v: number;
  reason: string;
  saved: string;
  status: string | null;
};
export type Project = {
  pid: string;
  v: number;
  data: Data;
  history: Rev[];
  flags: string[];
  status: string;
  error: string;
  report: any;
};
export const labels: Record<string, string> = {
  rows: "每侧孔数",
  row_pitch: "孔列节距",
  outer_diameter: "外径",
  bore_diameter: "中心孔直径",
  pitch_diameter: "分度圆直径",
  thickness: "厚度",
  hole_diameter: "安装孔直径",
  hole_count: "安装孔数量",
  width: "板宽",
  height: "板高",
  opening_diameter: "中心开孔直径",
  edge_x: "水平孔心边距",
  edge_y: "垂直孔心边距",
};
export const states: Record<string, string> = {
  ready: "已生成",
  draft: "待生成",
  running: "生成中",
  queued: "排队中",
  error: "未完成",
};
export async function api(path: string, method = "GET", body?: any) {
  const form = body instanceof FormData;
  const res = await fetch("/api/" + path, {
    method,
    headers: {
      "x-frametrace": "local",
      ...(!form && body ? { "content-type": "application/json" } : {}),
    },
    body: form ? body : JSON.stringify(body),
  });
  const result = await res.json();
  if (!res.ok) throw Error(result.detail || "请求失败");
  return result;
}
export const fileURL = (p: Project, name: string, v = p.v) =>
  "/api/files/" + p.pid + "/" + v + "/" + name;
export type Action = {
  title: string;
  target?: string;
  set?: [string, number];
  go?: string;
  shot?: number;
  heat?: boolean;
  hole?: number;
};
export function interpret(cmd: string, data: Data): Action {
  const a = cmd
    .trim()
    .toLowerCase()
    .replace(/[。！!]$/, "")
    .replace(/\s/g, "");
  const part = data.params;
  if (part?.kind === "flange") {
    const match = a.match(
      /^(选第|选中第|定位第|改成|孔数改成|改为|selecthole|setto)([一二三四五六七八九十]|\d{1,2})(孔|个孔|holes?)?$/,
    );
    if (match) {
      const n = /^\d+$/.test(match[2])
        ? Number(match[2])
        : "零一二三四五六七八九十".indexOf(match[2]);
      if (/^(选|定位|select)/.test(match[1]))
        return n >= 1 && n <= part.hole_count
          ? {
              title:
                "定位第 " +
                n +
                " 孔 · 相对起始孔 " +
                ((360 * (n - 1)) / part.hole_count).toFixed(1) +
                "° · 保留孔数",
              hole: n,
            }
          : { title: "未找到这个孔，请检查孔序号" };
      if (n > 0 && (match[3] || match[1] === "孔数改成"))
        return {
          title: "安装孔数量 " + part.hole_count + " → " + n + " 个",
          target: "hole_count",
          set: ["hole_count", n],
        };
    }
  }
  const guides: Record<string, string> = {
    工程: "engineering",
    打开工程: "engineering",
    engineering: "engineering",
    孔位核验: "engineering",
    精剪: "film",
    打开精剪: "film",
    edit: "film",
    剪辑: "film",
    交接: "handoff",
    打开交接: "handoff",
    handoff: "handoff",
    reviewpackage: "handoff",
    项目台: "desk",
    desk: "desk",
    改稿影响: "desk",
  };
  if (Object.hasOwn(guides, a)) {
    const next = String(guides[a]);
    if ((next === "engineering" && !part) || (next === "film" && part))
      return { title: "这个操作不适用当前项目，请先切换项目类型。" };
    return { title: "", go: next };
  }
  if (/^(停止|停一下|取消|stop|cancel|停)$/.test(a))
    return { title: "", go: "stop" };
  if (/^(这里是什么|帮助|help|带我看尺寸|带我看原文|带我操作)$/.test(a))
    return {
      title: part
        ? "先核对零件的标称尺寸。面板孔距按孔心到板边计算。"
        : "每镜的依据保留在这里。改写后可逐字对照。",
      target: "inspect",
    };
  if (part && /^(?:打开|看|查看|show)?(?:图纸|尺寸图|drawing)$/.test(a))
    return { title: "查看尺寸图", go: "drawing" };
  if (/^(?:检查|核验|质检|查看质检|check|qc)$/.test(a))
    return { title: "打开检查记录", go: "check" };
  if (part) {
    for (const [k, name] of Object.entries({
      ...labels,
      holes: "孔数",
      count: "holes",
      thick: "thickness",
    })) {
      const key =
        (
          {
            holes: "hole_count",
            count: "hole_count",
            thick: "thickness",
          } as any
        )[k] || k;
      const m = a.match(
        new RegExp(
          "^(?:把|set)?" +
            name +
            "(?:调到|改成|改为|设为|变成|到|为|to|=)([0-9]+(?:[.][0-9]+)?)" +
            (key === "hole_count" ? "个?" : "(?:mm|毫米)?") +
            "$",
        ),
      );
      if (m && key in part)
        return {
          title:
            labels[key] +
            "   " +
            part[key] +
            " → " +
            Number(m[1]) +
            (key === "hole_count" ? " 个" : " mm"),
          target: key,
          set: [key, Number(m[1])],
        };
    }
  }
  const jump = a.match(
    /^(?:到|打开|查看|第|跳到|goto|shot|s)0?(\d{1,2})(?:镜|号镜头)?$/,
  );
  if (!part && jump && data.shots[Number(jump[1]) - 1])
    return {
      title: "定位到镜头 " + jump[1],
      shot: Number(jump[1]) - 1,
      go: "main",
    };
  if (
    data.heat &&
    a.match(/^(?:冷侧|热容流率|流率|rate)(?:改为|设为|调到|to|=)(1|2)$/) &&
    !a.endsWith(String(data.heat))
  )
    return {
      title:
        "冷侧热容流率调至 " +
        (3 - data.heat) +
        " kW/K，生成修订并更新 S03 和 S04",
      heat: true,
      target: "heat",
    };
  return { title: "未识别为单一操作。请点选下面的指令示例，或直接编辑参数。" };
}
