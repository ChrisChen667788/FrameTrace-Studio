// Worker only. JS decoder works with the existing restrictive CSP (no Wasm eval).
import { MeshoptDecoder } from "meshoptimizer/meshopt_decoder_reference.js";

export type DecodeJob = {
  type: "decode";
  count: number;
  size: number;
  bytes: Uint8Array;
  mode: string;
  filter: string;
};
export type LodJob = {
  type: "preview";
  positions: Float32Array;
  normals?: Float32Array;
  uv?: Float32Array;
  indices: Uint32Array;
};

// Use the original vertex attributes. Only the transient index buffer is coarsened.
// Keep seam and sharp edge vertices in separate clusters to limit shading errors.
function coarse({ positions, indices, normals, uv }: LodJob) {
  const lo = [Infinity, Infinity, Infinity],
    hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < positions.length; i++) {
    const k = i % 3,
      v = positions[i];
    if (!Number.isFinite(v)) return null;
    lo[k] = Math.min(lo[k], v);
    hi[k] = Math.max(hi[k], v);
  }
  const span = Math.max(...hi.map((v, i) => v - lo[i]));
  if (!span) return null;
  const cells = 128 / span;
  const clusters = new Map<number, number>();
  const vertex = new Uint32Array(positions.length / 3);
  for (let i = 0; i < vertex.length; i++) {
    const p = i * 3;
    const key =
      Math.floor((positions[p] - lo[0]) * cells) +
      256 * Math.floor((positions[p + 1] - lo[1]) * cells) +
      65536 * Math.floor((positions[p + 2] - lo[2]) * cells);
    const j = clusters.get(key);
    if (j === undefined) {
      clusters.set(key, i);
      vertex[i] = i;
    } else if (
      (normals &&
        normals[p] * normals[3 * j] +
          normals[p + 1] * normals[3 * j + 1] +
          normals[p + 2] * normals[3 * j + 2] <
          0.94) ||
      (uv &&
        (Math.abs(uv[i * 2] - uv[j * 2]) > 0.04 ||
          Math.abs(uv[i * 2 + 1] - uv[j * 2 + 1]) > 0.04))
    ) {
      vertex[i] = i;
    } else vertex[i] = j;
  }
  let cursor = 0;
  for (let i = 0; i < indices.length; i += 3) {
    const a = vertex[indices[i]],
      b = vertex[indices[i + 1]],
      c = vertex[indices[i + 2]];
    if (a === undefined || b === undefined || c === undefined) return null;
    if (a === b || b === c || c === a) continue;
    indices[cursor++] = a;
    indices[cursor++] = b;
    indices[cursor++] = c;
  }
  return cursor >= 300 && cursor < indices.length * 0.85
    ? indices.slice(0, cursor)
    : null;
}
function decode(job: DecodeJob) {
  const { count, size, bytes, mode, filter } = job;
  const out = new Uint8Array(count * size);
  MeshoptDecoder.decodeGltfBuffer(out, count, size, bytes, mode, filter);
  return out;
}
const worker = self as unknown as {
  postMessage: (m: unknown, transfer: Transferable[]) => void;
};
self.onmessage = ({
  data,
}: {
  data: { id: number; job: DecodeJob | LodJob };
}) => {
  const { id, job } = data;
  try {
    const result = job.type === "decode" ? decode(job) : coarse(job);
    worker.postMessage({ id, result }, result ? [result.buffer] : []);
  } catch {
    worker.postMessage({ id, error: true }, []);
  }
};
