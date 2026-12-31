export type LibraryPhoto = { file: File; width: number; height: number };

export function readOriginal(
  id: string,
  original: string,
  width: number,
  height: number,
): LibraryPhoto {
  const bad = () => new Error("照片库原件或尺寸无效，当前参考图未更改。");
  if (
    ![width, height].every(
      (x) => Number.isInteger(x) && x >= 16 && x <= 4096,
    ) ||
    width * height > 8847360
  )
    throw bad();
  const comma = original.indexOf(",");
  const format = /^data:image\/(png|jpeg|webp);base64$/.exec(
    original.slice(0, comma),
  )?.[1];
  const body = original.slice(comma + 1);
  if (
    !format ||
    !body ||
    body.length > 8 * 1024 * 1024 ||
    body.length % 4 !== 0
  )
    throw bad();
  let binary: string;
  try {
    binary = atob(body);
  } catch {
    throw bad();
  }
  if (!binary || btoa(binary) !== body) throw bad();
  const safe = id.replace(/[^\p{L}\p{N}._-]/gu, "_").slice(0, 96);
  const ext = format === "jpeg" ? "jpg" : format;
  const name = safe.toLowerCase().endsWith("." + ext) ? safe : safe + "." + ext;
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < bytes.length; i++) bytes[i] = binary.charCodeAt(i);
  return {
    file: new File([bytes], name, { type: "image/" + format }),
    width,
    height,
  };
}

export function changesOnUse(
  files: Record<string, File | undefined>,
  box: string,
  hasEstimate: boolean,
) {
  const removing = [];
  if (files.reference) removing.push("当前参考图");
  if (box.trim()) removing.push("锁定区域");
  if (Object.keys(files).some((k) => k !== "reference" && files[k]))
    removing.push("已选候选图");
  if (hasEstimate) removing.push("本次报价与确认");
  return removing;
}
