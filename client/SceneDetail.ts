import * as T from "three";
import type { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import type { DecodeJob, LodJob } from "./GeometryWorker";

export type Precision = "auto" | "full" | "source";
export type PartStats = {
  triangles: number;
  objects: number;
  combined: number;
  layers: { id: string; label: string; count: number }[];
  heavy: boolean;
  candidate: boolean;
};
type Pending = {
  timer: number;
  done: (data: any) => void;
  reject: (e: Error) => void;
};
export class GeometryJobs {
  private worker?: Worker;
  private closed = false;
  private next = 0;
  private pending = new Map<number, Pending>();
  private allocated = 0;
  private send<T>(
    job: DecodeJob | LodJob,
    transfer: Transferable[],
  ): Promise<T> {
    return new Promise((done, reject) => {
      if (this.closed) throw Error("几何任务已关闭");
      if (!this.worker) {
        this.worker = new Worker(
          new URL("./GeometryWorker.ts", import.meta.url),
          { type: "module" },
        );
        this.worker.onmessage = ({ data }) => {
          const action = this.pending.get(data.id);
          if (action) clearTimeout(action.timer);
          this.pending.delete(data.id);
          if (data.error) action?.reject(Error("几何数据处理失败"));
          else action?.done(data.result);
        };
        this.worker.onerror = () => this.close();
      }
      const id = ++this.next;
      const timer = window.setTimeout(() => this.close(), 30000);
      this.pending.set(id, { done, reject, timer });
      try {
        this.worker.postMessage({ id, job }, transfer);
      } catch (e) {
        clearTimeout(timer);
        this.pending.delete(id);
        reject(e);
      }
    });
  }
  install(loader: GLTFLoader) {
    // GLTFLoader checks supported and prefers decodeGltfBufferAsync.
    const decoder = {
      supported: typeof Worker !== "undefined",
      decodeGltfBufferAsync: (
        count: number,
        size: number,
        bytes: Uint8Array,
        mode: string,
        filter: string,
      ) => {
        if (
          !Number.isSafeInteger(count) ||
          count <= 0 ||
          !Number.isSafeInteger(size) ||
          size < 1 ||
          size > 256 ||
          !["ATTRIBUTES", "TRIANGLES", "INDICES"].includes(mode) ||
          ![
            "NONE",
            "OCTAHEDRAL",
            "QUATERNION",
            "EXPONENTIAL",
            undefined,
          ].includes(filter) ||
          (mode === "ATTRIBUTES" ? size % 4 !== 0 : ![2, 4].includes(size)) ||
          (this.allocated += size * count) > 256 * 1024 * 1024
        )
          throw Error("压缩几何数据超出限制");
        const copy = bytes.slice();
        return this.send<Uint8Array>(
          { type: "decode", count, size, bytes: copy, mode, filter },
          [copy.buffer],
        );
      },
    };
    return loader.setMeshoptDecoder(
      decoder as Parameters<GLTFLoader["setMeshoptDecoder"]>[0],
    );
  }
  async preview(g: T.BufferGeometry) {
    const attr = (key: string, n: number) => {
      const a = g.getAttribute(key);
      if (!a || a.itemSize !== n) return;
      const out = new Float32Array(a.count * n);
      // getX/Y/Z also work for normalized and interleaved attributes.
      for (let i = 0; i < a.count; i++) {
        out[i * n] = a.getX(i);
        out[i * n + 1] = a.getY(i);
        if (n === 3) out[i * n + 2] = a.getZ(i);
      }
      return out;
    };
    const positions = attr("position", 3);
    if (!positions || !g.index) return;
    const normals = attr("normal", 3),
      uv = attr("uv", 2);
    const indices = new Uint32Array(g.index.array);
    const transfer: Transferable[] = [positions.buffer, indices.buffer];
    if (normals) transfer.push(normals.buffer);
    if (uv) transfer.push(uv.buffer);
    const data = await this.send<Uint32Array | null>(
      { type: "preview", positions, indices, normals, uv },
      transfer,
    );
    if (!data || this.closed) return;
    // Independent index. Original vertex buffers and report values remain authoritative.
    const proxy = new T.BufferGeometry();
    for (const [name, a] of Object.entries(g.attributes))
      proxy.setAttribute(name, a);
    proxy.setIndex(new T.BufferAttribute(data, 1));
    proxy.boundingBox = g.boundingBox;
    proxy.boundingSphere = g.boundingSphere;
    return proxy;
  }
  close() {
    this.closed = true;
    this.worker?.terminate();
    for (const p of this.pending.values()) {
      clearTimeout(p.timer);
      p.reject(Error("已取消几何任务"));
    }
    this.pending.clear();
  }
}

type Entry = {
  node: T.Mesh;
  mask: number;
  g: T.BufferGeometry;
  layer: string;
  batch?: T.InstancedMesh;
  eligible: boolean;
};
function supported(node: T.Mesh) {
  const m = node.material;
  return !(
    node instanceof T.SkinnedMesh ||
    node instanceof T.InstancedMesh ||
    node.morphTargetInfluences ||
    node.children.length ||
    Array.isArray(m) ||
    m.transparent ||
    !(m instanceof T.MeshStandardMaterial) ||
    (m instanceof T.MeshPhysicalMaterial && m.transmission > 0) ||
    !m.visible ||
    node.layers.mask !== 1 ||
    node.renderOrder !== 0 ||
    node.castShadow ||
    node.receiveShadow
  );
}
function positiveTRS(matrix: T.Matrix4) {
  const x = new T.Vector3(),
    y = x.clone(),
    z = x.clone();
  matrix.extractBasis(x, y, z);
  x.normalize();
  y.normalize();
  z.normalize();
  return (
    matrix.determinant() > 0 &&
    Math.abs(x.dot(y)) < 1e-6 &&
    Math.abs(x.dot(z)) < 1e-6 &&
    Math.abs(y.dot(z)) < 1e-6
  );
}
export class SceneDetail {
  readonly packed = new T.Group();
  readonly stats: PartStats;
  private entries: Entry[] = [];
  private batches: Entry[] = [];
  private todo = new Set<T.BufferGeometry>();
  private previews = new Map<T.BufferGeometry, T.BufferGeometry>();
  private previous = "";
  constructor(source: T.Group, staticScene: boolean) {
    // Called before attaching to the scaled preview parent. Instance matrices
    // retain nested glTF node transforms in the GLB's own units.
    source.updateMatrixWorld(true);
    const groups = new Map<string, Entry[]>();
    const layers = new Map<
      string,
      { label: string; id: string; count: number }
    >();
    let triangles = 0,
      objects = 0,
      combined = 0;
    source.traverseVisible((node) => {
      if (!(node instanceof T.Mesh)) return;
      const g: T.BufferGeometry = node.geometry;
      const count = node instanceof T.InstancedMesh ? node.count : 1;
      const faces =
        (g.index?.count ?? g.getAttribute("position")?.count ?? 0) / 3;
      triangles += faces * count;
      objects += count;
      const material = Array.isArray(node.material)
        ? undefined
        : (node.material as T.Material);
      const layer = !node.children.length && material ? material.uuid : "other";
      if (!layers.has(layer))
        layers.set(layer, {
          id: layer,
          count: 0,
          label:
            layer === "other"
              ? "组合部件"
              : material?.name.trim() || "材质 " + (layers.size + 1),
        });
      layers.get(layer)!.count += count;
      const eligible = staticScene && supported(node);
      const entry: Entry = { node, g, eligible, layer, mask: node.layers.mask };
      this.entries.push(entry);
      if (!eligible) return;
      if (
        g.index &&
        faces >= 80000 &&
        faces <= 1800000 &&
        g.getAttribute("position").count <= 1200000 &&
        g.drawRange.start === 0 &&
        g.drawRange.count >= g.index.count &&
        this.todo.size < 4
      )
        this.todo.add(g);
      if (!positiveTRS(node.matrixWorld)) return;
      const key = g.uuid + ":" + layer;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key)!.push(entry);
    });
    for (const group of groups.values()) {
      if (group.length < 4) continue;
      const { node, g, layer } = group[0];
      const batch = new T.InstancedMesh(g, node.material, group.length);
      for (const [i, e] of group.entries()) {
        batch.setMatrixAt(i, e.node.matrixWorld);
        e.batch = batch;
      }
      this.packed.add(batch);
      this.batches.push({ node: batch, g, layer, eligible: true, mask: 1 });
      combined += group.length - 1;
    }
    this.stats = {
      objects,
      triangles,
      combined,
      heavy: triangles >= 80000 || objects >= 120,
      candidate: !!this.todo.size,
      layers: Array.from(layers.values()),
    };
  }
  async prepare(jobs: GeometryJobs) {
    for (const g of this.todo) {
      const proxy = await jobs.preview(g);
      if (proxy) this.previews.set(g, proxy);
    }
    return this.previews.size > 0;
  }
  display(mode: Precision, layer: string, moving: boolean) {
    const reduced = moving && mode === "auto" && this.previews.size > 0;
    const key = mode + ":" + layer + ":" + reduced;
    if (key === this.previous) return;
    this.previous = key;
    const packed = mode !== "source";
    this.packed.visible = packed;
    const apply = (e: Entry) => {
      // Three's layer mask excludes a parent mesh without hiding its descendants.
      e.node.layers.mask = layer === "all" || e.layer === layer ? e.mask : 0;
      e.node.visible = !(packed && e.batch);
      e.node.geometry =
        (reduced && e.eligible && this.previews.get(e.g)) || e.g;
    };
    this.entries.forEach(apply);
    this.batches.forEach(apply);
  }
  dispose() {
    this.display("source", "all", false);
    for (const e of this.batches) (e.node as T.InstancedMesh).dispose();
    for (const proxy of this.previews.values()) proxy.dispose();
  }
}
