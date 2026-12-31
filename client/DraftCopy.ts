export type BriefText = {
  task: string;
  source: string;
  delivery: string;
  audience: string;
  codex: string;
  claude: string;
};
export type SceneText = {
  task: string;
  prompt: string;
  camera: string;
  constraints: string;
  box: string;
  width: number;
  height: number;
};
export type DraftPayload = { brief: BriefText; scene: SceneText };
const keys = (x: unknown, want: string[]) =>
  !!x &&
  typeof x === "object" &&
  !Array.isArray(x) &&
  Object.keys(x).sort().join("|") === want.sort().join("|") &&
  want.every((k) => Object.hasOwn(x, k));
const invalid = () => {
  throw Error("草稿格式或内容无效。请选择由镜证导出的文字草稿。");
};
export const draftSizeLimit = 512 * 1024;
function text(v: unknown): string {
  if (typeof v !== "string" || v.includes("\0") || v.length > 65536)
    return invalid();
  return v;
}
function dimension(n: unknown) {
  if (typeof n !== "number" || !Number.isInteger(n) || n < 16 || n > 4096)
    return invalid();
  return n;
}
function checked(raw: any): DraftPayload {
  if (!keys(raw, ["brief", "scene"])) return invalid();
  const { brief: b, scene: s } = raw;
  if (
    !keys(b, ["task", "source", "delivery", "audience", "codex", "claude"]) ||
    !keys(s, [
      "task",
      "prompt",
      "camera",
      "constraints",
      "box",
      "width",
      "height",
    ])
  )
    return invalid();
  if (
    !["general", "procurement", "maintenance"].includes(b.audience) ||
    !["asset", "film", "both"].includes(b.delivery)
  )
    return invalid();
  const width = dimension(s.width),
    height = dimension(s.height);
  if (width * height > 8847360) return invalid();
  return {
    brief: {
      task: text(b.task),
      source: text(b.source),
      delivery: b.delivery,
      audience: b.audience,
      codex: text(b.codex),
      claude: text(b.claude),
    },
    scene: {
      task: text(s.task),
      prompt: text(s.prompt),
      camera: text(s.camera),
      constraints: text(s.constraints),
      box: text(s.box),
      width,
      height,
    },
  };
}
export function packDraft(pid: string, v: number, payload: DraftPayload) {
  if (!Number.isSafeInteger(v)) return invalid();
  const data = JSON.stringify(
    { schema: "ft-text-draft/1", pid, v, data: checked(payload) },
    null,
    2,
  );
  if (new TextEncoder().encode(data).length > draftSizeLimit)
    throw Error("草稿超过 512 KiB，请缩短对照稿后再保存。");
  return data;
}
// JSON.parse keeps only the last copy of each key and rounds numeric
// literals. Once the fixed four-object schema is checked, every colon outside
// strings must correspond to exactly one surviving key. Skip escapes so the
// user's pasted JSON and punctuation never count as structural tokens.
function checkSource(source: string, expectedFields: number) {
  let quoted = false;
  let fields = 0;
  for (let i = 0; i < source.length; i++) {
    const c = source[i];
    if (quoted && c === "\\") {
      i++;
      continue;
    }
    if (c === '"') quoted = !quoted;
    if (quoted) continue;
    if (c === ":") fields++;
    // The only numbers in ft-text-draft/1 are revision, width and height.
    if (c === "." || c === "e" || c === "E")
      throw Error("修订和画面尺寸请使用十进制整数。");
  }
  if (fields !== expectedFields)
    throw Error("草稿包含重复字段，请重新导出后再恢复。");
}

export function unpackDraft(pid: string, v: number, source: string) {
  if (!Number.isSafeInteger(v)) return invalid();
  if (new TextEncoder().encode(source).length > draftSizeLimit)
    return invalid();
  let doc;
  try {
    doc = JSON.parse(source);
  } catch {
    return invalid();
  }
  if (
    !keys(doc, ["schema", "pid", "v", "data"]) ||
    doc.schema !== "ft-text-draft/1"
  )
    return invalid();
  if (doc.pid !== pid || doc.v !== v)
    throw Error("草稿属于其他项目或修订。请先打开对应版本。");
  const data = checked(doc.data);
  checkSource(
    source,
    Object.keys(doc).length +
      Object.keys(doc.data).length +
      Object.keys(data.brief).length +
      Object.keys(data.scene).length,
  );
  return data;
}
