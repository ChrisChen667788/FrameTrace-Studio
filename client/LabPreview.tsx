import { useEffect, useRef, useState } from "react";
import type * as Three from "three";
import type { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { Box, FileText, Image, Music2, RotateCcw, X } from "lucide-react";
import "./labPreview.css";

type Props = { name: string; bytes: ArrayBuffer; close: () => void };
type Asset = Pick<Props, "bytes">;
type ModelInfo = { faces: number; dimensions: string; fallback: boolean };
const maxText = 64 * 1024;
const media: Record<string, string> = {
  svg: "image/svg+xml",
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  wav: "audio/wav",
};

function message(detail: string) {
  return (
    <p className="labPreviewMessage" role="status">
      {detail}
    </p>
  );
}

function TextSample({ bytes }: Asset) {
  const truncated = bytes.byteLength > maxText;
  let sample: string;
  try {
    // Streaming mode drops a partial trailing code point at the preview boundary.
    sample = new TextDecoder("utf-8", { fatal: true }).decode(
      new Uint8Array(bytes, 0, Math.min(maxText, bytes.byteLength)),
      { stream: truncated },
    );
  } catch {
    return message("无法按 UTF-8 读取，请下载后用原工具查看。");
  }
  if (!sample || sample.includes("\0")) return message("没有可预览的文本。");
  return (
    <>
      <pre className="labPreviewText" tabIndex={0} aria-label="附件文本">
        {sample}
      </pre>
      {truncated && message("仅显示前 64 KiB。下载可查看完整内容。")}
    </>
  );
}

function MediaSample({
  bytes,
  mime,
  name,
}: Asset & { mime: string; name: string }) {
  const [file, setFile] = useState<{ bytes: ArrayBuffer; src: string } | null>(
    null,
  );
  const [failed, fail] = useState(false);
  useEffect(() => {
    fail(false);
    const src = URL.createObjectURL(new Blob([bytes], { type: mime }));
    setFile({ bytes, src });
    return () => URL.revokeObjectURL(src);
  }, [bytes, mime]);
  if (file?.bytes !== bytes) return message("正在读取附件…");
  if (failed) return message("该附件不能在当前浏览器中解码。");
  // SVG remains in a static image context, never inline markup or a browsing context.
  return mime === "audio/wav" ? (
    <audio
      aria-label={name}
      controls
      preload="metadata"
      src={file.src}
      onError={() => fail(true)}
    />
  ) : (
    <img
      alt={name + " 图层预览"}
      src={file.src}
      onLoad={(event) => {
        // The initial scroll can run before the image acquires its height.
        event.currentTarget
          .closest(".labPreview")
          ?.scrollIntoView({ block: "nearest" });
      }}
      onError={() => fail(true)}
    />
  );
}

function checkPart(bytes: ArrayBuffer) {
  // The lab writes static, uncompressed, self-contained CAD meshes only.
  const view = new DataView(bytes);
  if (
    bytes.byteLength < 28 ||
    bytes.byteLength > 24 * 1024 * 1024 ||
    view.getUint32(0, true) !== 0x46546c67 ||
    view.getUint32(4, true) !== 2 ||
    view.getUint32(8, true) !== bytes.byteLength ||
    view.getUint32(16, true) !== 0x4e4f534a
  )
    throw Error();
  const n = view.getUint32(12, true);
  if (
    !n ||
    n > 2 * 1024 * 1024 ||
    n % 4 !== 0 ||
    n + 28 > bytes.byteLength ||
    view.getUint32(n + 24, true) !== 0x004e4942 ||
    view.getUint32(n + 20, true) !== bytes.byteLength - n - 28
  )
    throw Error();
  const doc = JSON.parse(
    new TextDecoder("utf-8", { fatal: true }).decode(
      new Uint8Array(bytes, 20, n),
    ),
    (key, value) => {
      if (["uri", "sparse", "extensions", "__proto__"].includes(key))
        throw Error();
      return value;
    },
  );
  if (
    doc.asset?.version !== "2.0" ||
    doc.buffers?.length !== 1 ||
    doc.images?.length ||
    doc.textures?.length ||
    doc.skins?.length ||
    doc.animations?.length ||
    !Array.isArray(doc.nodes) ||
    doc.nodes.length > 2048 ||
    !Array.isArray(doc.accessors) ||
    doc.accessors.length > 4096
  )
    throw Error();
  let count = 0;
  for (const entry of doc.accessors) {
    if (
      !Number.isSafeInteger(entry.count) ||
      entry.count < 1 ||
      !Number.isSafeInteger(entry.bufferView)
    )
      throw Error();
    count += entry.count;
    if (count > 8_000_000) throw Error();
  }
}

function release(models: Three.Object3D[]) {
  const materials = new Set<Three.Material>();
  const geometries = new Set<Three.BufferGeometry>();
  for (const model of models)
    model.traverse((object) => {
      const mesh = object as Three.Mesh;
      if (mesh.geometry) geometries.add(mesh.geometry);
      if (Array.isArray(mesh.material))
        mesh.material.forEach((material) => materials.add(material));
      else if (mesh.material) materials.add(mesh.material);
    });
  materials.forEach((material) => material.dispose());
  geometries.forEach((geometry) => geometry.dispose());
}

function Solid({ bytes }: Asset) {
  const mount = useRef<HTMLDivElement>(null);
  const reset = useRef<() => void>(() => {});
  const [info, show] = useState<ModelInfo | null>(null);
  const [error, fail] = useState(false);
  useEffect(() => {
    const host = mount.current!;
    let closed = false;
    let models: Three.Object3D[] = [];
    let controls: OrbitControls | undefined;
    let renderer: Three.WebGLRenderer | undefined;
    let observer: ResizeObserver | undefined;
    let animation = 0;
    let stats: ModelInfo | undefined;
    const canvas = document.createElement("canvas");
    function dispose() {
      cancelAnimationFrame(animation);
      observer?.disconnect();
      controls?.dispose();
      renderer?.dispose();
      canvas.removeEventListener("webglcontextlost", lost);
      canvas.onkeydown = null;
      renderer?.forceContextLoss();
      renderer = undefined;
      canvas.remove();
      release(models);
      models = [];
      reset.current = () => {};
    }
    function lost() {
      dispose();
      if (!closed && stats) show({ ...stats, fallback: true });
    }
    async function load() {
      checkPart(bytes);
      const [T, { GLTFLoader }, { OrbitControls }] = await Promise.all([
        import("three"),
        import("three/examples/jsm/loaders/GLTFLoader.js"),
        import("three/examples/jsm/controls/OrbitControls.js"),
      ]);
      if (closed) return;
      const manager = new T.LoadingManager();
      manager.setURLModifier(() => {
        throw Error("预览不加载外部文件");
      });
      const asset = await new GLTFLoader(manager).parseAsync(bytes, "");
      if (closed) {
        release(asset.scenes);
        return;
      }
      models = asset.scenes;
      const root = asset.scene;
      const box = new T.Box3().setFromObject(root, true);
      const dimensions = box.getSize(new T.Vector3());
      const radius = dimensions.length() / 2;
      let faces = 0;
      root.traverse((o) => {
        if (o instanceof T.Mesh) {
          const geometry = o.geometry;
          faces +=
            (geometry.index?.count ?? geometry.getAttribute("position").count) /
            3;
          if (!geometry.hasAttribute("normal")) geometry.computeVertexNormals();
        }
      });
      if (
        !Number.isFinite(radius) ||
        radius <= 0 ||
        !Number.isSafeInteger(faces) ||
        faces < 1
      )
        throw Error();
      const fmt = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 4 });
      stats = {
        faces,
        dimensions: dimensions
          .toArray()
          .map((m) => fmt.format(m * 1000))
          .join(" × "),
        fallback: false,
      };
      const gl = canvas.getContext("webgl2", { alpha: true, antialias: true });
      if (!gl) {
        lost();
        return;
      }
      renderer = new T.WebGLRenderer({
        canvas,
        context: gl,
        antialias: true,
        alpha: true,
      });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      const camera = new T.PerspectiveCamera(34, 1, radius / 200, radius * 100);
      camera.up.set(0, 0, 1);
      root.position.sub(box.getCenter(new T.Vector3()));
      const scene = new T.Scene();
      scene.add(root, new T.HemisphereLight(0xffffff, 0x97b4e3, 1.8));
      for (const [x, y, z, level] of [
        [3, -5, 6, 3.3],
        [-2, 3, 1, 2.1],
        [-4, -2, -3, 1.1],
      ]) {
        const light = new T.DirectionalLight(0xffffff, level);
        light.position.set(x, y, z);
        scene.add(light);
      }
      function redraw() {
        if (closed || animation || !renderer) return;
        animation = requestAnimationFrame(() => {
          animation = 0;
          if (closed || !renderer) return;
          try {
            renderer.render(scene, camera);
          } catch {
            lost();
          }
        });
      }
      function resize() {
        if (closed || !renderer) return;
        const { clientWidth: w, clientHeight: h } = host;
        if (!w || !h) return;
        camera.aspect = w / h;
        // Preserve the framing on the shorter axis, including narrow side panels.
        camera.fov = T.MathUtils.radToDeg(
          2 *
            Math.atan(Math.tan(T.MathUtils.degToRad(17)) / Math.min(1, w / h)),
        );
        camera.updateProjectionMatrix();
        renderer.setSize(w, h, false);
        redraw();
      }
      const distance = (radius * 1.12) / Math.sin(T.MathUtils.degToRad(17));
      camera.position.set(1, -1.45, 0.95).setLength(distance);
      canvas.tabIndex = 0;
      canvas.setAttribute(
        "aria-label",
        "模型视角，拖动或方向键旋转，双指、滚轮或加减键缩放，Home 复位",
      );
      canvas.setAttribute("role", "group");
      canvas.setAttribute("aria-roledescription", "三维预览");
      host.appendChild(canvas);
      controls = new OrbitControls(camera, canvas);
      controls.enablePan = false;
      controls.minDistance = radius * 1.04;
      controls.maxDistance = radius * 40;
      controls.addEventListener("change", redraw);
      controls.update();
      controls.saveState();
      canvas.onkeydown = (e) => {
        if (!controls || e.altKey || e.ctrlKey || e.metaKey || e.isComposing)
          return;
        const p = camera.position;
        const step = Math.PI / 18;
        switch (e.key) {
          case "ArrowLeft":
          case "ArrowRight":
            p.applyAxisAngle(camera.up, e.key === "ArrowLeft" ? -step : step);
            break;
          case "ArrowDown":
          case "ArrowUp": {
            const tilt = Math.atan2(p.z, Math.hypot(p.x, p.y));
            const limit = Math.PI / 2 - 0.01;
            const target = T.MathUtils.clamp(
              tilt + (e.key === "ArrowUp" ? step : -step),
              -limit,
              limit,
            );
            p.applyAxisAngle(
              new T.Vector3(p.y, -p.x, 0).normalize(),
              target - tilt,
            );
            break;
          }
          case "+":
          case "=":
            p.multiplyScalar(1 / 1.15);
            break;
          case "-":
            p.multiplyScalar(1.15);
            break;
          case "Home":
            controls.reset();
            break;
          default:
            return;
        }
        e.preventDefault();
        e.stopPropagation();
        controls.update();
      };
      reset.current = () => controls?.reset();
      canvas.addEventListener("webglcontextlost", lost);
      observer = new ResizeObserver(resize);
      observer.observe(host);
      resize();
      show(stats);
    }
    fail(false);
    show(null);
    load().catch(() => {
      if (closed) return;
      if (stats) lost();
      else {
        dispose();
        fail(true);
      }
    });
    return () => {
      closed = true;
      dispose();
    };
  }, [bytes]);
  return (
    <>
      <div
        className="labPreviewModel"
        ref={mount}
        hidden={error || info?.fallback}
      >
        {!info && message("正在读取模型…")}
      </div>
      {error && message("无法读取模型，仅支持本机导出的内嵌静态网格。")}
      {info && (
        <div className="labPreviewMeasures">
          <div>
            <span>网格包围盒 XYZ · mm</span>
            <strong>{info.dimensions}</strong>
          </div>
          <div>
            <span>三角面</span>
            <strong>{info.faces.toLocaleString("zh-CN")}</strong>
          </div>
          {info.fallback ? (
            message("当前环境无法显示三维视图，已读取网格尺寸与面数。")
          ) : (
            <div className="labPreviewTools">
              <small>拖动或方向键旋转 · 滚轮、双指或加减键缩放</small>
              <button type="button" onClick={() => reset.current()}>
                <RotateCcw />
                复位
              </button>
            </div>
          )}
        </div>
      )}
    </>
  );
}

export default function LabPreview({ name, bytes, close }: Props) {
  const [take, restart] = useState(0);
  const ext = name.split(".").at(-1)?.toLowerCase() || "";
  const mime = Object.hasOwn(media, ext) ? media[ext] : undefined;
  const Icon =
    ext === "glb" ? Box : ext === "wav" ? Music2 : mime ? Image : FileText;
  return (
    <section className="labPreview" aria-label="附件预览">
      <header>
        <Icon aria-hidden="true" />
        <strong>{name}</strong>
        {ext === "svg" && (
          <button
            type="button"
            onClick={() => restart((t) => t + 1)}
            aria-label="重新播放图层"
          >
            <RotateCcw />
            重播
          </button>
        )}
        <button
          type="button"
          onClick={close}
          aria-label="关闭预览"
          title="关闭预览"
        >
          <X aria-hidden="true" />
        </button>
      </header>
      {ext === "glb" ? (
        <Solid bytes={bytes} />
      ) : mime ? (
        <MediaSample key={take} name={name} bytes={bytes} mime={mime} />
      ) : (
        <TextSample bytes={bytes} />
      )}
    </section>
  );
}
