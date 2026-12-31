import type { Action, Data } from "./model";

export type Row = {
  source: string;
  object: string;
  before: string;
  after: string;
  reason: string;
  camera: boolean;
};
export const cameraRequest = (s: string) =>
  /摄影机|产品摄影|棚拍|相机轨道|运镜|环绕|环拍|绕拍|推镜|相机路径|摄像机轨迹|摄影工程|摄影请求|布光工程|原生摄影|绕.{0,10}(圈|一周)|camera (path|move|track)|\borbit\b|\bdolly\b|blender/i.test(
    s,
  );

export function compareRequests(
  q: string,
  d: Data,
  parse: (s: string, d: Data) => Action,
): Row[] {
  const parts = q
    .split(
      /(?:然后|再(?:把|将|做|给)?|接着|同时|并且|以及|随后|还是|[；;，,]|\band then\b|\bthen\b)/i,
    )
    .map((x) => x.trim())
    .filter(Boolean);
  if (parts.length > 12 || q.length > 700) return [];
  return parts.map((source) => {
    const a = parse(source, d);
    const camera = cameraRequest(source);
    let object = camera
      ? "工业资产 · 摄影"
      : d.params
        ? "当前零件"
        : "当前影片";
    let before = "未提供",
      after = "不改写",
      reason = "需要补充参数，暂不执行";
    if (a.set) {
      const [field, val] = a.set;
      const value = d.params?.[field];
      const unit = ["rows", "hole_count"].includes(field) ? " 个" : " mm";
      object = a.title.split(" ")[0];
      before = String(value ?? "无") + unit;
      after = String(val) + unit;
      reason = value === val ? "数值未变" : "逐项确认后才填入草稿";
    } else if (a.heat && d.heat) {
      object = "冷侧热容流率";
      before = d.heat + " kW/K";
      after = 3 - d.heat + " kW/K";
      reason = "创建修订前需单独确认";
    } else if (camera) {
      before = d.params ? d.title : "影片项目";
      after = d.params ? "预览摄影工具" : "需选择工业资产";
      const values = [
        ...source.matchAll(
          /(焦距|半径|时长|俯角|仰角|视角|距离)(?:设为|改为|=|为|至)?\s*(\d+(?:\.\d+)?\s*(?:mm|毫米|米|°|度|秒|s))/gi,
        ),
      ];
      if (values.length) {
        after = values.map((v) => v[1] + " " + v[2]).join(" · ");
        before = d.params ? "工坊原值待核对" : "影片无零件机位";
      }
      reason = d.params ? "不生成、不下单" : "请先切换项目，再核对目标";
    } else if (a.go || a.hole) {
      before = "当前视图";
      after = a.title || "打开工具";
      reason = "仅导航";
    } else if (!d.params && /孔数|厚度|外径|孔距/.test(source)) {
      object = "工业资产 · 尺寸";
      reason = "影片中没有可修改的零件";
    } else if (d.params && /镜头|旁白|剪辑|精剪/.test(source)) {
      object = "影片 · 剪辑";
      reason = "工业资产中没有可修改的影片轨道";
    }
    return { source, object, before, after, reason, camera };
  });
}

export type Place = {
  path: number[];
  tag: string;
  label: string;
  id: string;
  selection?: [number, number, "forward" | "backward" | "none"];
  attachments: number;
  folded: boolean;
  groups: Record<string, boolean>;
};
export function rememberPlace(
  folded: boolean,
  groups: Record<string, boolean>,
): Place {
  const node = document.activeElement as HTMLElement | null;
  const path: number[] = [];
  const root = document.querySelector(".shell");
  if (node && root?.contains(node) && !node.closest("dialog,.toast")) {
    for (
      let n: Element | null = node;
      n && n !== root && path.length < 24;
      n = n.parentElement
    ) {
      if (n.parentElement)
        path.unshift([...n.parentElement.children].indexOf(n));
    }
  }
  const p: Place = {
    path,
    tag: node?.tagName || "",
    id: node?.id || "",
    label: node?.getAttribute("aria-label") || "",
    folded,
    groups,
    attachments: [
      ...document.querySelectorAll<HTMLInputElement>(
        '.shell input[type="file"]',
      ),
    ].reduce((n, x) => n + (x.files?.length || 0), 0),
  };
  if (
    (node instanceof HTMLInputElement || node instanceof HTMLTextAreaElement) &&
    node.selectionStart !== null &&
    node.type !== "password"
  )
    p.selection = [
      node.selectionStart,
      node.selectionEnd ?? node.selectionStart,
      node.selectionDirection || "none",
    ];
  return p;
}

export function restorePlace(p: Place) {
  const root = document.querySelector(".shell");
  if (
    !root ||
    !Array.isArray(p.path) ||
    p.path.length > 24 ||
    document.querySelector("dialog[open]")
  )
    return;
  let node: Element | null = p.id ? document.getElementById(p.id) : root;
  if (!p.id)
    for (const i of p.path) {
      if (!node || !Number.isInteger(i) || i < 0) return;
      node = node.children.item(i);
    }
  if (
    !(node instanceof HTMLElement) ||
    node === root ||
    !root.contains(node) ||
    node.tagName !== p.tag ||
    (node.getAttribute("aria-label") || "") !== p.label ||
    node.closest("[inert],[hidden],dialog") ||
    node.matches(':disabled,input[type="file"],input[type=password]')
  )
    return;
  node.focus({ preventScroll: true });
  if (
    Array.isArray(p.selection) &&
    p.selection.length === 3 &&
    (node instanceof HTMLInputElement || node instanceof HTMLTextAreaElement) &&
    node.selectionStart !== null
  ) {
    if (
      p.selection.slice(0, 2).every((n) => Number.isSafeInteger(n)) &&
      ["none", "forward", "backward"].includes(p.selection[2])
    )
      node.setSelectionRange(...p.selection);
  }
  node.scrollIntoView({ block: "nearest", inline: "nearest" });
}

export type Tracks = {
  lane: number;
  positions: number[];
  zoom: number;
  snap: boolean;
  left: number;
};
export function readTracks(
  raw: string | null,
  total: number,
): Tracks | undefined {
  if (!raw || raw.length > 512 || !Number.isSafeInteger(total) || total < 1)
    return;
  try {
    const x = JSON.parse(raw);
    if (
      !Number.isInteger(x.lane) ||
      x.lane < 0 ||
      x.lane > 3 ||
      !Array.isArray(x.positions) ||
      x.positions.length !== 4 ||
      !x.positions.every(
        (n: number) => Number.isSafeInteger(n) && n >= 0 && n < total,
      ) ||
      typeof x.snap !== "boolean" ||
      !Number.isFinite(x.zoom) ||
      x.zoom < 1 ||
      x.zoom > 64 ||
      !Number.isFinite(x.left) ||
      x.left < 0 ||
      x.left > 1e8
    )
      return;
    return {
      lane: x.lane,
      positions: x.positions,
      zoom: x.zoom,
      snap: x.snap,
      left: x.left,
    };
  } catch {
    return;
  }
}

export function saveTrack(
  old: number[],
  lane: number,
  frame: number,
  total: number,
) {
  return Array.from({ length: 4 }, (_, i) =>
    Math.max(
      0,
      Math.min(total - 1, Math.trunc(i === lane ? frame : (old[i] ?? 0))),
    ),
  );
}

export function canTransfer(
  request: { from: string; to: string; revision: number },
  p: { pid: string; v: number; data: Data },
) {
  return (
    request.from !== p.pid &&
    request.to === p.pid &&
    p.v === request.revision &&
    !!p.data.params
  );
}

export function currentAdvice(
  expected: number,
  live: number,
  visible: boolean,
  source: string,
  destination: string,
) {
  return expected === live && visible && source === destination;
}

export function dispatchHistory(target: EventTarget, direction: number) {
  if (direction !== 1 && direction !== -1) return false;
  return !target.dispatchEvent(
    new CustomEvent("ft-history-step", { cancelable: true, detail: direction }),
  );
}

// Do not split away a negative instruction and expose the remaining steps as actions.
export function stopped(text: string) {
  return /(?<!识)(?<!分)别(?!名|人)|停止|暂停|撤销|不要|取消|不想|不用|不许|禁止|不得|算了|不必|停下|停一|先停|先缓|作罢|不再|暂不|不做|改主意|作废|中止|算啦|不继续|停住|打住|暂缓|先不|停了|先等等|先放下|撤掉|先等一下|\b(no|stop|pause|quit|abort|cancel|halt|not|never|don'?t|without|skip|hold off|hold on|forget it|discard|leave .{0,60}alone|wait|freeze|hold it|hold that|forget|drop it|scratch that|abandon|stand down|dismiss|interrupt|nevermind|never mind|back out)\b/i.test(text);
}
