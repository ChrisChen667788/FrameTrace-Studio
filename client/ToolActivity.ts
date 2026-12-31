export const modes = {
  default: "与当前默认输入相同",
  modified: "有参数变动",
  file: "含导入文件",
  restricted: "上游许可受限",
  unknown: "输入不可比",
};

export function uniqueLabels(items: string[]) {
  return [...new Set(items.filter(Boolean))].sort((a, b) =>
    a.localeCompare(b, "zh-CN", { numeric: true }),
  );
}

// An empty select value means all versions. Keep missing targets distinct.
const pending = "待关联";
export function displayTarget(target: string) {
  return target.trim() || pending;
}

export function targetOptions(targets: string[]) {
  const values = uniqueLabels(targets.map(displayTarget));
  return values.includes(pending)
    ? [...values.filter((x) => x !== pending), pending]
    : values;
}

export function tagChoices(tags: string[], expanded: boolean) {
  const all = uniqueLabels(tags);
  const limit = 6;
  return {
    visible: expanded ? all : all.slice(0, limit),
    extra: Math.max(0, all.length - limit),
  };
}

type Activity = {
  mode: keyof typeof modes;
  saved?: string;
  runs?: number;
  files?: number;
};
type Records = Record<string, Activity>;
export type Observation = { key: string; load: number } & (
  { records: Records; error?: never } | { error: string; records?: never }
);

// A missing entry means unused only after a complete project-scoped response.
export function readRecords(
  response: { pid: string; v: number; revision: string; records: Records },
  pid: string | undefined,
  v: number | undefined,
  revision: string,
  items: readonly { id: string }[],
): Records {
  if (
    !pid ||
    !v ||
    !revision ||
    response.pid !== pid ||
    response.v !== v ||
    response.revision !== revision ||
    !response.records ||
    typeof response.records !== "object" ||
    Array.isArray(response.records)
  )
    throw Error("记录与当前修订不一致");
  const records: Records = Object.create(null);
  const known = new Set(items.map((t) => t.id));
  for (const [id, a] of Object.entries(response.records)) {
    if (
      !known.has(id) ||
      !a ||
      typeof a.mode !== "string" ||
      !Object.hasOwn(modes, a.mode)
    )
      throw Error("工坊记录无效");
    if (a.mode === "restricted") {
      records[id] = { mode: "restricted" };
      continue;
    }
    const { mode, runs, files, saved } = a;
    if (
      runs === undefined ||
      files === undefined ||
      !Number.isSafeInteger(runs) ||
      runs < 1 ||
      !Number.isSafeInteger(files) ||
      files < 0 ||
      typeof saved !== "string" ||
      !saved
    )
      throw Error("工坊记录不完整");
    records[id] = { mode, runs, files, saved };
  }
  return records;
}

export function activityView(
  observed: Observation | undefined,
  key: string,
  load: number,
  filters: { activityKey: string; activity: string },
) {
  const active =
    key && observed?.key === key && observed.load === load
      ? observed
      : undefined;
  const records = active?.records;
  return {
    records,
    error: active?.error,
    unavailable: !key
      ? "未读取项目记录"
      : active?.error
        ? "本修订记录不可用"
        : "正在读取本修订记录…",
    filter: records && key === filters.activityKey ? filters.activity : "",
  };
}

export function matchesActivity(
  records: Records | undefined,
  id: string,
  filter: string,
) {
  if (!filter) return true;
  if (!records) return false;
  const a = records[id];
  if (filter === "unused") return !a;
  if (filter === "used") return !!a && a.mode !== "restricted";
  return a?.mode === filter;
}

export function current(a?: Activity) {
  if (!a) return "暂无本修订记录";
  if (a.mode === "restricted") return modes.restricted;
  return (
    modes[a.mode] +
    (a.runs ? ` · ${a.runs} 次 · 末次 ${a.files} 件 · ${a.saved} UTC` : "")
  );
}
