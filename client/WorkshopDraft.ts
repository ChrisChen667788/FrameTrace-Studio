// Confirmation is tied to the current material and field values. It must never
// survive draft/history restore, undo, or a change to the reviewed material.
type Field = {
  key: string;
  type: string;
  default: unknown;
  options?: unknown[];
};
type Data = Record<string, unknown>;
const transient = new Set([
  "allow",
  "confirmed",
  "confirm",
  "consent",
  "unit",
  "ok",
  "okA",
  "okB",
  "okC",
  "rights",
  "source",
  "checked",
  "apply",
  "accept",
  "render",
  "review",
  "c0",
  "c1",
  "c2",
  "c3",
  "c4",
  "mesh",
  "trusted",
  "release",
  "approved",
]);
export function confirmation(f: Field) {
  return f.type === "bool" && f.default === false && transient.has(f.key);
}
export function mayCache(id: string) {
  return !/^(n00[123]|n08[19]|n09[012]|v50[0-9]|x5|x601)/.test(id);
}
export function freshInputs(fields: Field[], values: Data, editedKey?: string) {
  if (editedKey && fields.some((f) => f.key === editedKey && confirmation(f)))
    return values;
  const next = { ...values };
  for (const f of fields) if (confirmation(f)) next[f.key] = false;
  return next;
}
export function encodeDraft(fields: Field[], input: Data) {
  return JSON.stringify(
    Object.fromEntries(
      fields
        .filter((f) => f.type !== "file" && !confirmation(f))
        .map((f) => [f.key, input[f.key]]),
    ),
  );
}
export function decodeDraft(fields: Field[], source: string) {
  const data = JSON.parse(source);
  if (!data || Array.isArray(data) || typeof data !== "object")
    throw Error("草稿格式异常");
  const definitions = new Map(fields.map((f) => [f.key, f]));
  const next: Data = {};
  for (const [key, x] of Object.entries(data)) {
    const f = definitions.get(key);
    if (!f || f.type === "file") throw Error("草稿与当前工具的参数不一致");
    if (confirmation(f)) continue;
    let valid = false;
    switch (f.type) {
      case "bool":
        valid = typeof x === "boolean";
        break;
      case "number":
        valid =
          (typeof x === "number" && Number.isFinite(x)) ||
          (typeof x === "string" &&
            (x === "" || (x.trim() !== "" && Number.isFinite(Number(x)))));
        break;
      case "select":
        valid = !!f.options?.includes(x);
        break;
      case "json":
        valid = typeof x === "string" || (!!x && typeof x === "object");
        break;
      case "text":
      case "textarea":
        valid = typeof x === "string";
        break;
    }
    if (!valid) throw Error("草稿参数类型或选项已变化");
    next[key] = x;
  }
  return next;
}
export function storeDraft(cache: string, data: string) {
  try {
    sessionStorage.setItem(cache, data);
    return true;
  } catch {
    // Never resurface an older draft as the user's most recent edit.
    try {
      sessionStorage.removeItem(cache);
    } catch {
      /* blocked storage */
    }
    return false;
  }
}
