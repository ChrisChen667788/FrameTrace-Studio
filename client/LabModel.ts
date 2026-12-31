export type Inputs = Record<string, unknown>;
export type LabField = { key: string; label: string; example: unknown };
export type LabStep = {
  step: number;
  title: string;
  family: string;
  group: string;
  goal: string;
  target: string;
  fields: LabField[];
  acceptance: string;
  negative: string;
};
export type LabRecipe = { id: string; title: string; step: number };
export type LabCatalog = {
  revision: string;
  items: LabStep[];
  recipes?: LabRecipe[];
};
export type LabDraft = Record<string, string>;
export type LabFile = { name: string; size: number; sha256: string };
export type LabRecord = {
  job: string;
  parent: string | null;
  origin: string;
  inputs: Inputs;
  stamp: string;
  pid: string;
  v: number;
  result: {
    step: number;
    catalog: string;
    summary: string;
    warnings: string[];
    files: LabFile[];
    result_sha256: string;
    input_sha256: string;
    data: Inputs;
  };
};
export type HistoryItem = Pick<
  LabRecord,
  "job" | "stamp" | "parent" | "origin"
> & { id: number; bytes: number };
export type LabHistory = {
  items: HistoryItem[];
  next: number | null;
  versions: number[];
};
export const wavField = (s: string) => /^wav(_[ab])?$/.test(s);
export const formatValue = (v: unknown) =>
  typeof v === "string" ? v : JSON.stringify(v, null, 2);
export const example = (item: LabStep): Inputs =>
  Object.fromEntries(item.fields.map((f) => [f.key, f.example]));
export const draftOf = (inputs: Inputs): LabDraft =>
  Object.fromEntries(
    Object.entries(inputs).map(([key, val]) => [key, formatValue(val)]),
  );
export function parseJson(text: string): unknown {
  if (text.length > 2097152) throw Error("内容过长，请控制在 2 MiB 内");
  // Parse only well-formed JSON. Inspect property tokens before accepting
  // JSON.parse's last-key-wins interpretation of repeated business fields.
  let obj;
  try {
    obj = JSON.parse(text);
  } catch {
    throw Error("请检查 JSON 的引号、逗号和括号");
  }
  const stack: Set<string>[] = [];
  for (const found of text.matchAll(/"(?:\\.|[^"\\])*"\s*:?|[\[\]{}]/g)) {
    const token = found[0];
    if (token === "{" || token === "[") {
      if (stack.length >= 29) throw Error("数据层级过深");
      stack.push(new Set());
    } else if (token === "}" || token === "]") stack.pop();
    else if (token.endsWith(":")) {
      const key = JSON.parse(token.slice(0, -1));
      const keys = stack[stack.length - 1];
      if (keys.has(key)) throw Error("同一对象出现重名字段");
      if (["__proto__", "constructor", "prototype"].includes(key))
        throw Error("不支持该字段名");
      keys.add(key);
    }
  }
  const todo = [obj];
  while (todo.length) {
    const v = todo.pop();
    if (
      typeof v === "number" &&
      (!Number.isFinite(v) || Math.abs(v) > Number.MAX_SAFE_INTEGER)
    )
      throw Error("数值超出可精确处理的范围");
    if (v && typeof v === "object") {
      const values = Object.values(v);
      if (values.length > 20000) throw Error("单表最多 20,000 项");
      for (const x of values) todo.push(x);
    }
  }
  return obj;
}
export function fieldsOf(step: LabStep, draft: LabDraft): Inputs {
  const input: Inputs = {};
  for (const f of step.fields) {
    const text = draft[f.key];
    try {
      if (typeof text !== "string") throw Error("缺少内容");
      const value = typeof f.example === "string" ? text : parseJson(text);
      if (
        typeof f.example !== typeof value ||
        value === null ||
        Array.isArray(f.example) !== Array.isArray(value)
      )
        throw Error("类型与样例不同");
      input[f.key] = value;
    } catch (e) {
      throw Error(f.label + " · " + (e as Error).message);
    }
  }
  if (new TextEncoder().encode(JSON.stringify(input)).length > 2097152)
    throw Error("输入超过 2 MiB，请减小文件或分批处理");
  return input;
}
export function importDraft(item: LabStep, raw: string) {
  const obj = parseJson(raw);
  if (
    !obj ||
    Array.isArray(obj) ||
    typeof obj !== "object" ||
    Object.keys(obj).length !== item.fields.length
  )
    throw Error("请导入本工具导出的输入 JSON");
  for (const f of item.fields) {
    if (
      !Object.hasOwn(obj, f.key) ||
      typeof (obj as Inputs)[f.key] !== typeof f.example
    )
      throw Error("缺少或无法识别「" + f.label + "」");
  }
  const draft = draftOf(obj as Inputs);
  fieldsOf(item, draft);
  return draft;
}
const norm = (value: string) => value.normalize("NFKC").toLowerCase().trim();
export function matchLab(
  items: LabStep[],
  query: string,
  group: string,
  starred?: Set<number>,
) {
  const parts = norm(query).split(/\s+/);
  // An exact task number must win over dimensions or a matching label.
  if (
    parts.length === 1 &&
    /^\d{3}$/.test(parts[0]) &&
    items.some((item) => String(item.step) === parts[0])
  )
    return items.filter(
      (f) =>
        String(f.step) === parts[0] &&
        (!group || f.group === group) &&
        (!starred || starred.has(f.step)),
    );
  return items.filter((f) => {
    if (group && group !== f.group) return false;
    if (starred && !starred.has(f.step)) return false;
    const source = norm(
      [
        f.step,
        f.target,
        f.title,
        f.family,
        f.group,
        f.goal,
        ...f.fields.map((x) => x.label),
      ].join(" "),
    );
    return parts.every((word) => source.includes(word));
  });
}
export function changedFields(a: Inputs, b: Inputs) {
  const canonical = (v: unknown): unknown =>
    Array.isArray(v)
      ? v.map(canonical)
      : v && typeof v === "object"
        ? Object.fromEntries(
            Object.entries(v)
              .sort(([x], [y]) => (x < y ? -1 : x > y ? 1 : 0))
              .map(([k, w]) => [k, canonical(w)]),
          )
        : v;
  return Array.from(new Set([...Object.keys(a), ...Object.keys(b)])).filter(
    (key) =>
      JSON.stringify(canonical(a[key])) !== JSON.stringify(canonical(b[key])),
  );
}
export const sameScope = (
  p: { pid: string; v: number },
  n: number,
  row: LabRecord,
) => p.pid === row.pid && p.v === row.v && n === row.result.step;
export function gridRows(text: string) {
  if (text.length > 96000) return;
  try {
    const list = parseJson(text);
    if (
      !Array.isArray(list) ||
      !list.length ||
      list.length > 80 ||
      !list[0] ||
      typeof list[0] !== "object"
    )
      return;
    const keys = Object.keys(list[0]);
    if (keys.length > 10 || !keys.length) return;
    if (
      list.every(
        (row) =>
          row &&
          !Array.isArray(row) &&
          typeof row === "object" &&
          Object.keys(row).length === keys.length &&
          keys.every(
            (k) =>
              Object.hasOwn(row, k) &&
              ["string", "boolean", "number"].includes(typeof row[k]) &&
              typeof row[k] === typeof list[0][k],
          ),
      )
    )
      return { keys, list: list as Inputs[] };
  } catch {
    return;
  }
}
