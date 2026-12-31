/** The report is the authority. Never adopt an identifier from the video
 * element, a redirected response, the filename, or the first playback. */
export type ReceiptFile = { name: string; sha256?: string; size?: number };
type Build = { sha256?: string; shots?: { id: string; sha256?: string }[] };
export type Proof = {
  src?: string;
  digest?: string;
  pending: boolean;
  fault: string;
  retry: () => void;
};
export function expectedFile(report: Build | undefined, name: string) {
  if (name === "movie.mp4") return report?.sha256;
  if (!/^S\d\d\.mp4$/.test(name) || !Array.isArray(report?.shots)) return;
  const rows = report.shots.filter((s) => s.id === name.slice(0, -4));
  if (rows.length === 1) return rows[0].sha256;
}
export function expectedMix(job?: { files?: ReceiptFile[] }) {
  if (!Array.isArray(job?.files)) return;
  const rows = job.files.filter((f) => f.name === "program.mp4");
  return rows.length === 1 ? rows[0].sha256 : undefined;
}
export function validReceipt(hash?: string): hash is string {
  return typeof hash === "string" && /^[a-f0-9]{64}$/.test(hash);
}
export function samePlayback(
  video:
    | Pick<HTMLVideoElement, "src" | "currentSrc" | "srcObject">
    | null
    | undefined,
  url?: string,
) {
  return (
    !!url &&
    url.startsWith("blob:") &&
    !!video &&
    video.src === url &&
    video.currentSrc === url &&
    video.srcObject == null
  );
}
export async function verifiedPreview(
  url: string,
  expected: string,
  signal: AbortSignal,
): Promise<Blob> {
  if (!validReceipt(expected))
    throw Error("缺少生成时的文件摘要，请重新生成预览");
  const source = new URL(url, location.origin);
  if (
    source.origin !== location.origin ||
    !source.pathname.startsWith("/api/") ||
    source.search ||
    source.hash
  )
    throw Error("预览来源与工程不符");
  const binary = expected.match(/../g)!.map((hex) => parseInt(hex, 16));
  const integrity = "sha256-" + btoa(String.fromCharCode(...binary));
  const request = new Request(source.href, {
    signal,
    cache: "no-store",
    redirect: "error",
    mode: "same-origin",
    headers: { "x-ft-review": expected },
    integrity,
  });
  let res: Response;
  try {
    res = await fetch(request);
  } catch {
    throw Error("无法核对原件，请检查文件内容与本机服务");
  }
  if (
    res.status !== 200 ||
    res.redirected ||
    res.url !== source.href ||
    res.headers.has("content-range")
  ) {
    throw Error("原件缺失、权限受限或与生成回执不符");
  }
  const file = await res.blob();
  if (!file.size || !file.type.startsWith("video/mp4"))
    throw Error("未读取到完整 MP4 预览");
  // SRI checks the entire response in the browser. For short previews also
  // check the blob directly, including when a local client lacks fetch SRI.
  if (file.size <= 64 * 1024 * 1024 || request.integrity !== integrity) {
    if (!globalThis.crypto?.subtle || file.size > 64 * 1024 * 1024)
      throw Error("当前环境无法核验完整预览，请换用支持完整性校验的浏览器");
    const digest = await crypto.subtle.digest(
      "SHA-256",
      await file.arrayBuffer(),
    );
    if (!new Uint8Array(digest).every((b, i) => b === binary[i]))
      throw Error("预览内容与生成回执不符");
  }
  signal.throwIfAborted();
  return file;
}
