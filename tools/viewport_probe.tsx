// Bundled only by benchmark_viewport.py. No project API or user data.
import { createRoot } from "react-dom/client";
import * as T from "three";
import { GLTFExporter } from "three/examples/jsm/exporters/GLTFExporter.js";
import Viewport from "./Viewport";
import "./style.css";
import "./workbench.css";

const root = createRoot(document.querySelector("#root")!);
const tick = () => new Promise((r) => requestAnimationFrame(r));
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const once = async (fn: () => unknown, timeout = 30000) => {
  const deadline = performance.now() + timeout;
  while (!fn()) {
    if (performance.now() > deadline)
      throw Error("Timed out waiting for " + fn.toString());
    await tick();
  }
};
const api: any = window;
const submit: any[] = [];
let renderer: T.WebGLRenderer;
let drag: {
  start: number;
  events: number;
  pending: number[];
  samples: number[];
} | null = null;
api.beginDrag = () => {
  drag = { start: submit.length, events: 0, pending: [], samples: [] };
};
document.addEventListener(
  "pointermove",
  (e) => {
    if (!drag || !(e.buttons & 1)) return;
    drag.events++;
    drag.pending.push(performance.now());
  },
  true,
);
api.endDrag = () => {
  if (!drag || drag.samples.length < 4 || drag.pending.length)
    throw Error("incomplete pointer drag");
  const rows = submit.slice(drag.start);
  const result = {
    events: drag.events,
    submissions: rows.length,
    inputToSubmitMs: stats(drag.samples),
    last: rows.at(-1),
  };
  drag = null;
  return result;
};
api.observed = (r: T.WebGLRenderer) => {
  renderer = r;
  if (drag) {
    const now = performance.now();
    for (const event of drag.pending) drag.samples.push(now - event);
    drag.pending.length = 0;
  }
  submit.push({
    calls: r.info.render.calls,
    triangles: r.info.render.triangles,
    time: performance.now(),
    pixels: r.domElement.width * r.domElement.height,
  });
};
const waitGPU = () => {
  const gl = renderer.getContext();
  gl.readPixels(1, 1, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
};
const pixels = () => {
  const canvas = renderer.domElement;
  const ctx = document.createElement("canvas");
  ctx.width = canvas.width;
  ctx.height = canvas.height;
  const c = ctx.getContext("2d")!;
  c.drawImage(canvas, 0, 0);
  return c.getImageData(0, 0, canvas.width, canvas.height).data;
};
const compare = (a: Uint8ClampedArray, b: Uint8ClampedArray) => {
  if (a.length !== b.length) throw Error("frame dimensions changed");
  let diff = 0,
    sum = 0,
    peak = 0;
  for (let i = 0; i < a.length; i++) {
    const d = Math.abs(a[i] - b[i]);
    sum += d;
    peak = Math.max(d, peak);
    if (d > 3) diff++;
  }
  return { mae: sum / a.length, peak, percentOver3: (100 * diff) / a.length };
};
const stats = (a: number[]) => {
  const v = a.slice().sort((x, y) => x - y);
  const q = (p: number) => +v[Math.ceil(v.length * p) - 1].toFixed(2);
  return { n: v.length, p50: q(0.5), p95: q(0.95), max: q(1) };
};
function fixture(kind: string, side: number) {
  const make = (name: string, color: number) =>
    new T.MeshStandardMaterial({
      color,
      name,
      roughness: 0.48,
      metalness: 0.68,
    });
  const group = new T.Group();
  const steel = make("紧固件", 0xabbccc),
    housing = make("轴承座", 0x4a7ea5),
    copper = make("铜套", 0xc59049);
  if (kind !== "assembly") {
    const mesh = new T.Mesh(
      new T.TorusKnotGeometry(0.72, 0.22, side * 2, Math.floor(side / 2), 3, 7),
      steel,
    );
    mesh.name = "曲面采样件";
    group.add(mesh);
  } else {
    const foot = new T.BoxGeometry(0.88, 0.72, 0.14);
    const core = new T.CylinderGeometry(0.27, 0.27, 0.36, 24).rotateX(
      Math.PI / 2,
    );
    const ring = new T.TorusGeometry(0.222, 0.062, 6, 18);
    const bolt = new T.CylinderGeometry(0.066, 0.066, 0.12, 6).rotateX(
      Math.PI / 2,
    );
    for (let y = 0; y < side; y++)
      for (let x = 0; x < side; x++) {
        const assembly = new T.Group();
        assembly.name = "座-" + x + "-" + y;
        assembly.position.set(
          x - side / 2 + 0.5,
          y - side / 2 + 0.5,
          0.13 * Math.sin(y * 0.7),
        );
        assembly.rotation.z = (x % 2) * 0.13;
        const push = (
          g: T.BufferGeometry,
          m: T.Material,
          x: number,
          y: number,
          z: number,
        ) => {
          const n = new T.Mesh(g, m);
          n.position.set(x, y, z);
          assembly.add(n);
        };
        push(foot, housing, 0, 0, 0);
        push(core, housing, 0, 0, 0.2);
        push(ring, copper, 0, 0, 0.395);
        for (const a of [-0.34, 0.34])
          for (const b of [-0.246, 0.246]) push(bolt, steel, a, b, 0.12);
        group.add(assembly);
      }
  }
  return group;
}
const canvas = () => document.querySelector<HTMLDivElement>(".canvas")!;
const key = (value: string) =>
  canvas().dispatchEvent(
    new KeyboardEvent("keydown", {
      bubbles: true,
      key: value,
      cancelable: true,
    }),
  );
const openCamera = () =>
  document.querySelector<HTMLButtonElement>(".cameraSelect > button")!.click();
const btn = (label: string) =>
  document.querySelector<HTMLButtonElement>('[aria-label="' + label + '"]')!;
api.probe = async (
  kind: string,
  side: number,
  count: number,
  current: boolean,
) => {
  const local = kind === "private";
  const group = local ? new T.Group() : fixture(kind, side);
  const bytes = local
    ? await fetch("/private.glb").then((r) => r.arrayBuffer())
    : ((await new GLTFExporter().parseAsync(group, {
        binary: true,
      })) as ArrayBuffer);
  const url = URL.createObjectURL(
    new Blob([bytes], { type: "model/gltf-binary" }),
  );
  const signature = local
    ? undefined
    : Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)))
        .map((v) => v.toString(16).padStart(2, "0"))
        .join("");
  let expected = 0,
    nodes = 0;
  group.traverse((m) => {
    if (m instanceof T.Mesh) {
      expected +=
        (m.geometry.index?.count ?? m.geometry.attributes.position.count) / 3;
      nodes++;
    }
  });
  if (local) {
    const count = new DataView(bytes).getUint32(12, true);
    const desc = JSON.parse(
      new TextDecoder().decode(new Uint8Array(bytes, 20, count)),
    );
    for (const node of desc.nodes) {
      if (node.mesh == null) continue;
      for (const face of desc.meshes[node.mesh].primitives) {
        nodes++;
        expected +=
          desc.accessors[face.indices ?? face.attributes.POSITION].count / 3;
      }
    }
  }
  const mount = performance.now();
  root.render(
    <Viewport
      url={url}
      report={{ auto: true, cylinders: [] }}
      send={() => {}}
    />,
  );
  await once(
    () =>
      document.querySelector(".viewport canvas") &&
      !document.querySelector(".viewportLoading") &&
      submit.at(-1)?.triangles >= expected,
  );
  waitGPU();
  const load = performance.now() - mount;
  if (current && kind !== "assembly")
    await once(() => document.querySelector('[data-preview-lod="ready"]'));
  await pause(400);
  waitGPU();
  const idle = submit.at(-1);
  const initialFrame = pixels();
  const eventFrames = submit.length;
  await pause(500);
  if (submit.length !== eventFrames) throw Error("idle redraw loop");
  const interval = [],
    motion: any[] = [];
  const round = async () => {
    await tick();
    const i = submit.length,
      start = performance.now();
    key("ArrowRight");
    await tick();
    waitGPU();
    if (i === submit.length) throw Error("orbit did not render");
    return {
      ms: performance.now() - start,
      draws: submit.length - i,
      ...submit.at(-1),
    };
  };
  for (let i = 0; i < 4; i++) await round();
  for (let i = 0; i < count; i++) {
    const a = await round();
    motion.push(a);
    interval.push(a.ms);
  }
  await pause(500);
  await tick();
  waitGPU();
  const after = submit.at(-1);
  if (after.triangles !== expected || after.pixels !== idle.pixels)
    throw Error("final geometry not restored");
  key("Home");
  await pause(500);
  await tick();
  waitGPU();
  const reset = compare(initialFrame, pixels());
  const streaming: number[] = [];
  const sustainedStart = submit.length;
  await tick();
  const first = performance.now();
  let prev = first;
  for (let i = 0; i < count; i++) {
    key("ArrowRight");
    await tick();
    const at = performance.now();
    streaming.push(at - prev);
    prev = at;
  }
  waitGPU();
  const sustained = {
    frameIntervalMs: stats(streaming),
    rate: +((1000 * count) / (performance.now() - first)).toFixed(2),
    submissions: submit.length - sustainedStart,
  };
  key("Home");
  await pause(450);
  await tick();
  waitGPU();
  const result: any = {
    sustained,
    kind,
    side,
    nodes,
    bytes: bytes.byteLength,
    sha256: signature,
    expected,
    loadMs: +load.toFixed(2),
    idleRenders500ms: 0,
    stationary: idle,
    restored: after,
    reset,
    latencyMs: stats(interval),
    drawsPerInput: stats(motion.map((x) => x.draws)),
    callsPerRender: stats(motion.map((x) => x.calls)),
    trianglesPerRender: stats(motion.map((x) => x.triangles)),
    timesMs: interval.map((v) => +v.toFixed(2)),
    hw: renderer
      .getContext()
      .getParameter(
        renderer.getContext().getExtension("WEBGL_debug_renderer_info")
          ?.UNMASKED_RENDERER_WEBGL ?? renderer.getContext().RENDERER,
      ),
  };
  if (current) {
    openCamera();
    await tick();
    const mode = document.querySelector<HTMLSelectElement>(
      '[aria-label="显示精度"]',
    )!;
    if (!mode) throw Error("detail mode missing");
    const pick = async (el: HTMLSelectElement, value: string) => {
      el.value = value;
      el.dispatchEvent(new Event("change", { bubbles: true }));
      await tick();
      await tick();
      waitGPU();
    };
    await pick(mode, "source");
    const source = submit.at(-1);
    if (source.triangles !== expected || source.calls !== nodes)
      throw Error(
        "native mesh fallback failed " +
          JSON.stringify({ source, nodes, expected, after, idle }),
      );
    const difference = compare(initialFrame, pixels());
    if (difference.mae > 0.25)
      throw Error("raster drift: " + JSON.stringify(difference));
    result.fallback = { source, difference };
    await pick(mode, "auto");
    if (kind === "assembly") {
      const layer = document.querySelector<HTMLSelectElement>(
        '[aria-label="显示图层"]',
      )!;
      if (!layer || layer.options.length < 4) throw Error("layers unavailable");
      await pick(layer, layer.options[1].value);
      result.isolated = submit.at(-1).triangles;
      if (!(result.isolated > 0 && result.isolated < expected))
        throw Error("isolation failed");
      await pick(layer, "all");
      if (submit.at(-1).triangles !== expected)
        throw Error("isolation reset failed");
    }
    openCamera();
    await tick();
    const before = submit.length;
    for (let i = 0; i < 8; i++) key("ArrowRight");
    await tick();
    waitGPU();
    result.rendersPerEightKeyBurst = submit.length - before;
    if (submit.length - before !== 1) throw Error("event burst not coalesced");
    if (!local) btn("保存当前视角 PNG").click();
    else await pause(500);
    await tick();
    waitGPU();
    if (
      submit.at(-1).triangles !== expected ||
      submit.at(-1).pixels !== idle.pixels
    )
      throw Error("export resolution changed");
    key("Home");
    await pause(500);
  } else {
    const before = submit.length;
    for (let i = 0; i < 8; i++) key("ArrowRight");
    await tick();
    waitGPU();
    result.rendersPerEightKeyBurst = submit.length - before;
    key("Home");
    await pause(500);
  }
  URL.revokeObjectURL(url);
  return result;
};
