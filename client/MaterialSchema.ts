// The reviewed catalog is the source of truth for key names and primitive
// types. Never use a sample value as a customer's input, even inside arrays.
export type Value = number | boolean | string | null | Value[] | Fields;
export type Fields = { [key: string]: Value };
export type Contract = {
  id: string;
  title: string;
  requires: string[];
  example: Fields;
};

export const isObject = (v: Value): v is Fields =>
  v !== null && typeof v === "object" && !Array.isArray(v);

export function itemShape(rows: Value[], key: string): Value {
  if (rows.length) return rows[0];
  if (key === "orders")
    return { id: "", request_sha256: "0".repeat(64), state: "" };
  return "";
}
export function emptyShape(shape: Value, name = ""): Value {
  if (Array.isArray(shape)) {
    if (!shape.length) return [];
    // Preserve coordinate tuples, edges and intervals. A variable list starts
    // with a single blank item, not the demonstrated number of observations.
    const tuple = ["p", "normal", "a", "b"].includes(name) || name === "[]";
    return (tuple ? shape : shape.slice(0, 1)).map((x) => emptyShape(x, "[]"));
  }
  if (isObject(shape))
    return Object.fromEntries(
      Object.entries(shape).map(([k, v]) => [k, emptyShape(v, k)]),
    );
  return typeof shape === "string" ? "" : null;
}

export function digestField(shape: Value, key: string) {
  return (
    typeof shape === "string" &&
    /^[a-f0-9]{64}$/i.test(shape) &&
    !["original_pcm", "joined_pcm"].includes(key)
  );
}

export function validateFields(action: Contract, input: Fields) {
  function visit(shape: Value, v: Value, key: string, path: string) {
    const bad = (why: string) => {
      throw Error(path + " · " + why);
    };
    if (Array.isArray(shape)) {
      if (!Array.isArray(v)) return bad("需要列表");
      v.forEach((x, i) =>
        visit(itemShape(shape, key), x, key, path + "[" + (i + 1) + "]"),
      );
    } else if (isObject(shape)) {
      if (!isObject(v)) return bad("需要分组");
      if (["terms", "scores", "documents"].includes(key)) {
        for (const k of Object.keys(v))
          visit(Object.values(shape)[0], v[k], k, path + "." + k);
      } else
        for (const [k, x] of Object.entries(shape))
          visit(x, v[k], k, path + "." + k);
    } else if (
      v === null &&
      action.id === "film_scores" &&
      ["correct", "replay"].includes(key)
    )
      return;
    else if (v == null || typeof shape !== typeof v) bad("请填写或选择");
    else if (typeof v === "string") {
      if (!v.trim()) bad("请填写内容");
      if (digestField(shape, key) && !/^[a-f0-9]{64}$/i.test(v))
        bad("需要 64 位十六进制摘要");
    } else if (
      typeof v === "number" &&
      (!Number.isFinite(v) || (Number.isInteger(v) && !Number.isSafeInteger(v)))
    )
      bad("数值超出安全范围");
  }
  for (const k of action.requires) visit(action.example[k], input[k], k, k);
}

export async function fileDigest(file: Blob) {
  if (file.size < 1 || file.size > 64 * 1024 * 1024)
    throw Error("请选择非空且不超过 64 MB 的文件");
  const digest = await crypto.subtle.digest(
    "SHA-256",
    await file.arrayBuffer(),
  );
  return Array.from(new Uint8Array(digest), (x) =>
    x.toString(16).padStart(2, "0"),
  ).join("");
}
