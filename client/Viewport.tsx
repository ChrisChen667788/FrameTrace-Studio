import {
  GeometryJobs,
  SceneDetail,
  type PartStats,
  type Precision,
} from "./SceneDetail";
import "./sceneDetail.css";
import { bench, finish } from "./StudioSurface";
import { useEffect, useRef, useState } from "react";
import * as T from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import {
  Box,
  Camera,
  Maximize,
  Minimize,
  ZoomIn,
  ZoomOut,
  Move3d,
  Bookmark,
  BookmarkCheck,
  LocateFixed,
  Ruler,
  ChevronDown,
  Cuboid,
  Rotate3d,
  Square,
  VectorSquare,
  Grid2x2,
} from "lucide-react";

// World Z is the normal of the drawing plane. Preserve the legacy front,
// back and side poses when adding the other three principal directions.
const principal = {
  x: ["side", "left"],
  y: ["positiveY", "negativeY"],
  z: ["front", "back"],
} as const;
const views: Record<string, [string, number, number, number]> = {
  iso: ["三维视角", 1.16, -1.63, 1.54],
  front: ["正视图", 0, -0.00001, 1],
  back: ["背视图", 0, -0.00001, -1],
  side: ["侧视图", 1, 0, 0],
  left: ["左视角", -1, 0, 0],
  positiveY: ["+Y 视角", 0, 1, 0],
  negativeY: ["−Y 视角", 0, -1, 0],
};
export default function Viewport({
  url,
  report,
  send,
  selected,
}: {
  selected?: number;
  url: string;
  report: any;
  send: (img: Blob) => void;
}) {
  const [angle, nameView] = useState("三维视角"),
    [markers, showMarkers] = useState(true);
  const [feedback, notify] = useState(""),
    [saved, remember] = useState(false);
  const [open, reveal] = useState(false);
  const selector = useRef<HTMLDivElement>(null);
  const selectorButton = useRef<HTMLButtonElement>(null);
  const key = "ft.camera." + url;
  const centre = report.cylinders?.find((c: any) => c.feature === "centre");
  const mounting = report.cylinders?.find((c: any) =>
    c.feature?.startsWith("mount-"),
  );
  const outside = report.cylinders?.find((c: any) => c.feature === "shell");
  const bore = useRef<HTMLSpanElement>(null),
    shell = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!feedback) return;
    const timer = window.setTimeout(() => notify(""), 2400);
    return () => clearTimeout(timer);
  }, [feedback]);
  useEffect(() => {
    if (!open) return;
    function away(e: Event) {
      if (!selector.current?.contains(e.target as Node)) reveal(false);
    }
    document.addEventListener("pointerdown", away, true);
    document.addEventListener("focusin", away, true);
    return () => {
      document.removeEventListener("pointerdown", away, true);
      document.removeEventListener("focusin", away, true);
    };
  }, [open]);
  const [stats, inspect] = useState<PartStats>();
  const [lod, lodState] = useState<
    "idle" | "ready" | "pending" | "unavailable"
  >("idle");
  const [precision, quality] = useState<Precision>("auto");
  const [layer, solo] = useState("all");
  const selection = useRef(selected);
  selection.current = selected;
  const sender = useRef(send);
  const stage = useRef<HTMLDivElement>(null),
    compass = useRef<SVGSVGElement>(null);
  const [expanded, expand] = useState(false),
    [loading, busy] = useState(true);
  const finishName = useRef("steel"),
    lines = useRef(true);
  const fullscreen = async () => {
    try {
      if (document.fullscreenElement === stage.current)
        await document.exitFullscreen();
      else await stage.current?.requestFullscreen();
    } catch {
      notify("当前窗口无法全屏，请在独立窗口中打开");
    }
  };
  useEffect(() => {
    const changed = () => expand(document.fullscreenElement === stage.current);
    document.addEventListener("fullscreenchange", changed);
    return () => document.removeEventListener("fullscreenchange", changed);
  }, []);
  sender.current = send;
  const host = useRef<HTMLDivElement>(null),
    action = useRef((cmd: string) => {}),
    pin = useRef<HTMLSpanElement>(null);
  const [bad, fail] = useState(""),
    [look, style] = useState("steel"),
    [grid, toggle] = useState(true);
  useEffect(() => {
    const mount = host.current!;
    fail("");
    busy(true);
    inspect(undefined);
    lodState("idle");
    quality("auto");
    solo("all");
    let renderer: T.WebGLRenderer;
    try {
      renderer = new T.WebGLRenderer({
        antialias: true,
        alpha: true,
        preserveDrawingBuffer: true,
      });
    } catch {
      fail("WebGL 不可用，请切换到尺寸图或下载模型");
      return;
    }
    let maxRatio = Math.min(devicePixelRatio, 2);
    renderer.setPixelRatio(maxRatio);
    renderer.toneMapping = T.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 0.93;
    mount.appendChild(renderer.domElement);
    const scene = new T.Scene(),
      camera = new T.PerspectiveCamera(27, 1, 0.025, 40);
    const generator = new T.PMREMGenerator(renderer),
      room = new RoomEnvironment();
    const env = generator.fromScene(room, 0.04);
    scene.environment = env.texture;
    camera.up.set(0, 0, 1);
    const floor = bench();
    let sessionPose: number[] | null = null;
    try {
      const pose = JSON.parse(localStorage.getItem(key) || "null");
      if (
        Array.isArray(pose) &&
        pose.length === 3 &&
        pose.every(Number.isFinite) &&
        Math.hypot(...pose) > 0.01 &&
        Math.hypot(...pose) < 16
      )
        sessionPose = pose;
    } catch {
      /* local storage is optional */
    }
    remember(!!sessionPose);
    reveal(false);
    const generated = !!report.dimensions_mm && !!report.kind;
    floor.visible = false;
    scene.add(floor);
    const outlines = new T.Group();
    const rim = new T.LineBasicMaterial({
      color: 0xe0eeff,
      opacity: 0.52,
      transparent: true,
      depthWrite: false,
    });
    const orbit = new OrbitControls(camera, renderer.domElement);
    orbit.enablePan = false;
    orbit.addEventListener("start", () => nameView("自由视角"));
    orbit.minDistance = 1.35;
    orbit.maxDistance = 15;
    const part = new T.Group();
    scene.add(part);
    for (const [x, y, z, c, b] of [
      [-3, 5, 2, 0xfff8ef, 2.4],
      [4, -2, 1, 0x90bdff, 0.84],
      [1, 4, -4, 0xc1ecff, 2.6],
    ]) {
      const light = new T.DirectionalLight(c, b);
      light.position.set(x, y, z);
      scene.add(light);
    }
    const materials = new Map<T.MeshStandardMaterial, T.MeshStandardMaterial>();
    const jobs = new GeometryJobs();
    let detail: SceneDetail | undefined;
    let precision: Precision = "auto",
      layer = "all",
      renderID = 0,
      finishID = 0,
      idleTimer = 0;
    let moving = false,
      applyEdges = true;
    let disposed = false,
      distance = 4.9,
      anchor: T.Vector3 | undefined;
    // Coalesce wheel, drag, repeat keys, layout and highlight changes. Restore
    // source detail after idle and synchronously before a frame is exported.
    function schedule() {
      if (disposed || renderID) return;
      renderID = requestAnimationFrame(() => {
        renderID = 0;
        draw();
      });
    }
    // Keyboard/button commands already have a discrete destination. Flush after
    // the input task so they do not have to wait for the next animation frame.
    // Pointer, wheel and resize events keep their once-per-frame scheduling.
    let commandQueued = false;
    function flushCommand() {
      if (commandQueued || !renderID) return;
      commandQueued = true;
      queueMicrotask(() => {
        commandQueued = false;
        if (disposed || !renderID) return;
        cancelAnimationFrame(renderID);
        renderID = 0;
        draw();
      });
    }
    function settle() {
      clearTimeout(idleTimer);
      cancelAnimationFrame(finishID);
      finishID = 0;
      moving = false;
    }
    function motion() {
      if (detail?.stats.heavy && precision === "auto") {
        settle();
        moving = true;
        idleTimer = window.setTimeout(() => {
          finishID = requestAnimationFrame(() => {
            finishID = requestAnimationFrame(() => {
              moving = false;
              schedule();
            });
          });
        }, 140);
      }
      schedule();
    }
    function updateAnchor() {
      const holes = (report.cylinders ?? []).filter((f: any) =>
        f.feature?.startsWith("mount"),
      );
      const feat =
        holes.find((f: any) => f.feature === "mount-" + selection.current) ||
        holes.reduce(
          (pick: any, f: any) =>
            !pick ||
            f.centre_mm[0] + f.centre_mm[1] >
              pick.centre_mm[0] + pick.centre_mm[1]
              ? f
              : pick,
          undefined,
        );
      anchor =
        feat && generated
          ? new T.Vector3(
              feat.centre_mm[0],
              feat.centre_mm[1],
              report.dimensions_mm[2] / 2,
            ).multiplyScalar(2 / Math.max(...report.dimensions_mm))
          : undefined;
    }
    function draw() {
      if (disposed) return;
      const fast = moving && precision === "auto" && !!detail?.stats.heavy;
      const ratio = fast ? Math.min(0.8, maxRatio) : maxRatio;
      if (renderer.getPixelRatio() !== ratio) renderer.setPixelRatio(ratio);
      detail?.display(precision, layer, fast);
      outlines.visible = applyEdges && !fast && layer === "all";
      const phase = fast ? "motion" : "full";
      if (mount.dataset.detail !== phase) mount.dataset.detail = phase;
      floor.material.uniforms.fade.value = T.MathUtils.smoothstep(
        camera.position.z / camera.position.length(),
        0.04,
        0.34,
      );
      floor.material.uniforms.showGrid.value = lines.current ? 1 : 0;
      if (compass.current) {
        const inv = camera.quaternion.clone().invert();
        const vectors = [
          new T.Vector3(1, 0, 0),
          new T.Vector3(0, 1, 0),
          new T.Vector3(0, 0, 1),
        ];
        vectors.forEach((vec, i) => {
          const { x, y } = vec.applyQuaternion(inv);
          const g = compass.current!.children[i];
          g.children[0].setAttribute("x2", String(39 + 24 * x));
          g.children[0].setAttribute("y2", String(39 - 24 * y));
          g.children[1].setAttribute(
            "transform",
            `translate(${39 + 27 * x} ${39 - 27 * y})`,
          );
        });
      }
      renderer.render(scene, camera);
      // Project analytic edges into the current view. Keep leaders away from the HUD.
      const w = mount.clientWidth,
        h = mount.clientHeight;
      const visible =
        camera.position.z / camera.position.length() > 0.2 &&
        w >= 476 &&
        layer === "all" &&
        !fast;
      const used: { x: number; y: number }[] = [];
      function label(
        node: HTMLSpanElement | null,
        point: T.Vector3 | undefined,
        dx: number,
        dy: number,
      ) {
        if (!node) return;
        node.style.display = "none";
        if (!point || !visible) return;
        const pt = point.project(camera),
          x = ((pt.x + 1) * w) / 2,
          y = ((1 - pt.y) * h) / 2;
        const u = x + dx,
          v = y + dy;
        if (
          pt.z < -1 ||
          pt.z > 1 ||
          u < 65 ||
          u > w - 65 ||
          v < 75 ||
          v > h - 76 ||
          x < 10 ||
          x > w - 10 ||
          y < 15 ||
          y > h - 10
        )
          return;
        if (used.some((a) => Math.abs(a.x - u) < 133 && Math.abs(a.y - v) < 52))
          return;
        used.push({ x: u, y: v });
        node.style.left = x + "px";
        node.style.top = y + "px";
        node.style.display = "flex";
      }
      label(pin.current, anchor?.clone(), 94, -31);
      if (generated) {
        const unit = 1 / Math.max(...report.dimensions_mm);
        const edge = (feature: any, angle: number) => {
          if (!feature) return;
          const a = Math.atan2(camera.position.y, camera.position.x) + angle;
          return new T.Vector3(
            Math.cos(a) * feature.diameter_mm * unit,
            Math.sin(a) * feature.diameter_mm * unit,
            report.dimensions_mm[2] * unit,
          );
        };
        label(bore.current, edge(centre, -2.35), -108, -57);
        label(shell.current, edge(outside, 1.03), 98, 39);
      }
    }
    const view = (cmd: string) => {
      if (disposed) return;
      if (cmd === "anchor") {
        updateAnchor();
        schedule();
        return;
      }
      if (cmd.startsWith("quality:")) {
        precision = cmd.slice(8) as Precision;
        settle();
        schedule();
        return;
      }
      if (cmd.startsWith("layer:")) {
        layer = cmd.slice(6);
        settle();
        schedule();
        return;
      }
      if (cmd === "save") {
        sessionPose = camera.position.clone().divideScalar(distance).toArray();
        remember(true);
        try {
          localStorage.setItem(key, JSON.stringify(sessionPose));
          notify("已保存本版机位 · R 恢复");
        } catch {
          notify("存储受限，仅在当前画布保留机位");
        }
        return;
      }
      if (cmd === "restore") {
        if (!sessionPose) {
          notify("请先保存机位");
          return;
        }
        camera.position.fromArray(sessionPose).multiplyScalar(distance);
        nameView("已存机位");
        orbit.update();
        settle();
        schedule();
        return;
      }
      if (cmd === "in" || cmd === "out") {
        camera.position.multiplyScalar(cmd === "in" ? 1 / 1.22 : 1.22);
        orbit.update();
      } else if (cmd === "grid") {
        schedule();
        return;
      } else if (cmd.startsWith("orbit")) {
        nameView("自由视角");
        const v = camera.position;
        const around = new T.Vector3(0, 0, 1);
        if (cmd === "orbitLeft" || cmd === "orbitRight")
          v.applyAxisAngle(around, cmd === "orbitLeft" ? -0.15 : 0.15);
        else {
          const axis = new T.Vector3().crossVectors(around, v).normalize();
          const angle = v.angleTo(around);
          v.applyAxisAngle(
            axis,
            T.MathUtils.clamp(
              angle + (cmd === "orbitUp" ? -0.14 : 0.14),
              0.001,
              Math.PI - 0.001,
            ) - angle,
          );
        }
        orbit.update();
      } else if (Object.hasOwn(views, cmd)) {
        const [name, x, y, z] = views[cmd];
        nameView(name);
        camera.position.set(x, y, z).normalize().multiplyScalar(distance);
        orbit.update();
        settle();
      } else if (cmd === "shot" || cmd === "send") {
        settle();
        cancelAnimationFrame(renderID);
        renderID = 0;
        if (renderer.getPixelRatio() !== maxRatio)
          renderer.setPixelRatio(maxRatio);
        const c = document.createElement("canvas"),
          canvas = renderer.domElement;
        c.width = canvas.width;
        c.height = canvas.height;
        const ctx = c.getContext("2d")!;
        floor.visible = false;
        draw();
        ctx.fillStyle = "#202630";
        ctx.fillRect(0, 0, c.width, c.height);
        ctx.drawImage(canvas, 0, 0);
        floor.visible = generated;
        draw();
        c.toBlob((b) => {
          if (!b) return;
          if (cmd === "send") {
            sender.current(b);
            return;
          }
          const a = document.createElement("a");
          a.href = URL.createObjectURL(b);
          a.download = "FrameTrace-render.png";
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 2000);
        });
        return;
      } else {
        applyEdges = cmd !== "wire";
        for (const [m, orig] of materials) {
          m.copy(orig);
          m.onBeforeCompile = orig.onBeforeCompile;
          m.customProgramCacheKey = orig.customProgramCacheKey;
          if (cmd === "dark") {
            m.color.multiplyScalar(0.17);
            m.roughness = 0.37;
          }
          if (generated)
            finish(
              m,
              ["flange", "sleeve"].includes(report.kind),
              cmd === "dark",
            );
          if (cmd === "wire") {
            m.onBeforeCompile = () => {};
            m.customProgramCacheKey = () => "wire";
            m.color.set(0x72cdbc);
            m.wireframe = true;
          }
          m.needsUpdate = true;
        }
      }
      schedule();
      if (cmd.startsWith("orbit") || cmd === "in" || cmd === "out")
        flushCommand();
    };
    action.current = view;
    function fit() {
      const w = mount.clientWidth,
        h = mount.clientHeight;
      if (!w || !h) return;
      maxRatio = Math.min(devicePixelRatio, 2);
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      const last = distance;
      distance = 5.35 / Math.min(1, camera.aspect * 0.87);
      orbit.maxDistance = Math.max(15, distance * 1.4);
      if (camera.position.length() > 0.1)
        camera.position.multiplyScalar(distance / last);
      if (camera.position.length() < 0.1) view("iso");
      else schedule();
    }
    const observer = new ResizeObserver(fit);
    observer.observe(mount);
    orbit.addEventListener("change", motion);
    window.addEventListener("resize", fit);
    fit();
    jobs.install(new GLTFLoader()).load(
      url,
      (obj) => {
        if (disposed) return;
        const box = new T.Box3().setFromObject(obj.scene);
        if (box.isEmpty() || !(box.getSize(new T.Vector3()).lengthSq() > 0)) {
          jobs.close();
          fail("模型不含可显示几何，请检查原始文件");
          busy(false);
          return;
        }
        const dimensions = generated
          ? report.dimensions_mm
          : box
              .getSize(new T.Vector3())
              .toArray()
              .map((v) => 1000 * v);
        if (!generated) obj.scene.position.sub(box.getCenter(new T.Vector3()));
        const size = Math.max(...dimensions),
          scale = 2 / size;
        part.scale.setScalar(1000 * scale);
        detail = new SceneDetail(obj.scene, obj.animations.length === 0);
        inspect(detail.stats);
        part.add(obj.scene, detail.packed);
        if (detail.stats.candidate) {
          lodState("pending");
          detail
            .prepare(jobs)
            .then((ready) => {
              if (!disposed) lodState(ready ? "ready" : "unavailable");
            })
            .catch(() => {
              if (!disposed) lodState("unavailable");
            })
            .finally(() => jobs.close());
        } else jobs.close();
        floor.visible = generated;
        floor.position.z = -dimensions[2] / size - 0.065;
        floor.material.uniforms.radius.value = dimensions[0] / size;
        floor.material.uniforms.aspect.value = dimensions[1] / dimensions[0];
        floor.material.uniforms.disc.value = ["flange", "sleeve"].includes(
          report.kind,
        )
          ? 1
          : 0;
        obj.scene.traverse((node) => {
          if (!(node instanceof T.Mesh)) return;
          for (const m of Array.isArray(node.material)
            ? node.material
            : [node.material])
            if (m instanceof T.MeshStandardMaterial && !materials.has(m))
              materials.set(m, m.clone());
          // Decorative edge extraction creates an in-memory adjacency graph.
          // Large scenes retain the analytic report and explicit wireframe mode.
          if (
            generated &&
            detail &&
            !detail.stats.heavy &&
            detail.stats.objects <= 32
          ) {
            const edge = new T.LineSegments(
              new T.EdgesGeometry(node.geometry, 36),
              rim,
            );
            edge.applyMatrix4(node.matrixWorld);
            outlines.add(edge);
          }
        });
        part.add(outlines);
        if (!obj.animations.length && detail.stats.heavy) {
          // Orbit moves the unparented camera. Static model and light transforms
          // are fixed after fitting. Do not walk every matrix on every frame.
          scene.updateMatrixWorld(true);
          scene.matrixWorldAutoUpdate = false;
        }
        updateAnchor();
        view(finishName.current);
        view("iso");
        cancelAnimationFrame(renderID);
        renderID = 0;
        draw();
        busy(false);
      },
      undefined,
      () => {
        if (!disposed) {
          jobs.close();
          fail("无法载入模型，请检查文件、压缩格式或内存余量");
          busy(false);
        }
      },
    );
    return () => {
      disposed = true;
      cancelAnimationFrame(renderID);
      settle();
      observer.disconnect();
      window.removeEventListener("resize", fit);
      jobs.close();
      detail?.dispose();
      orbit.dispose();
      const geometries = new Set<T.BufferGeometry>();
      const paints = new Set<T.Material>();
      const textures = new Set<T.Texture>();
      part.traverse((node) => {
        if (
          node instanceof T.Mesh ||
          node instanceof T.Points ||
          node instanceof T.Line
        ) {
          geometries.add(node.geometry);
          for (const m of Array.isArray(node.material)
            ? node.material
            : [node.material])
            paints.add(m);
        }
      });
      for (const g of geometries) g.dispose();
      for (const m of paints) {
        for (const t of Object.values(m))
          if (t instanceof T.Texture) textures.add(t);
        m.dispose();
      }
      for (const t of textures) {
        t.dispose();
        if (
          typeof ImageBitmap !== "undefined" &&
          t.image instanceof ImageBitmap
        )
          t.image.close();
      }
      for (const o of materials.values()) o.dispose();
      floor.material.dispose();
      floor.geometry.dispose();

      room.dispose();
      env.dispose();
      generator.dispose();
      renderer.dispose();
      mount.innerHTML = "";
    };
  }, [url]);
  useEffect(() => {
    action.current("anchor");
  }, [selected]);
  return (
    <div
      ref={stage}
      data-annotations={markers && layer === "all"}
      data-preview-lod={lod}
      className={"viewport " + (grid && !report.kind ? "dots" : "")}
    >
      <div
        ref={host}
        className="canvas"
        tabIndex={0}
        role="group"
        aria-label="三维预览。拖动或方向键旋转，加减号缩放，Home 复位，D 切换标注，R 恢复机位。X、Y、Z 从对应正轴观察，按住 Shift 切换负轴"
        aria-keyshortcuts="X Y Z Shift+X Shift+Y Shift+Z Home R D"
        onKeyDown={(e) => {
          if (e.metaKey || e.ctrlKey || e.altKey || e.nativeEvent.isComposing)
            return;
          const axis = e.key.toLowerCase();
          if (axis === "x" || axis === "y" || axis === "z") {
            e.preventDefault();
            e.stopPropagation();
            action.current(principal[axis][e.shiftKey ? 1 : 0]);
            return;
          }
          if (e.key.toLowerCase() === "d") {
            e.preventDefault();
            showMarkers((v) => !v);
            return;
          }
          const cmd = (
            {
              ArrowLeft: "orbitLeft",
              ArrowRight: "orbitRight",
              ArrowUp: "orbitUp",
              ArrowDown: "orbitDown",
              "+": "in",
              "=": "in",
              "-": "out",
              Home: "iso",
              r: "restore",
              R: "restore",
            } as Record<string, string>
          )[e.key];
          if (cmd) {
            e.preventDefault();
            e.stopPropagation();
            action.current(cmd);
          }
        }}
      />
      {loading && !bad && (
        <div className="viewportLoading" role="status">
          正在加载模型…
        </div>
      )}
      {bad ? (
        <div className="fallback" role="alert">
          {bad}
        </div>
      ) : (
        <>
          <div
            className="cameraSelect"
            ref={selector}
            onKeyDown={(e) => {
              if (e.key === "Escape" && open) {
                e.stopPropagation();
                e.preventDefault();
                reveal(false);
                selectorButton.current?.focus();
              }
            }}
          >
            <button
              type="button"
              aria-label={"选择机位 · " + angle}
              data-tip="切换视角或保存机位"
              aria-expanded={open}
              ref={selectorButton}
              disabled={loading}
              onClick={() => reveal(!open)}
            >
              <Cuboid />
              {angle}
              <ChevronDown />
            </button>
            {open && (
              <div className="poses" role="group" aria-label="机位设置">
                {stats && (stats.heavy || stats.combined > 0) && (
                  <div className="sceneChoices">
                    <label>
                      显示精度
                      <select
                        aria-label="显示精度"
                        value={precision}
                        onChange={(e) => {
                          const v = e.target.value as Precision;
                          quality(v);
                          action.current("quality:" + v);
                        }}
                      >
                        <option value="auto">自适应</option>
                        <option value="full">全精度</option>
                        <option value="source">原始节点</option>
                      </select>
                    </label>
                    {stats.layers.length > 1 && (
                      <label>
                        显示图层
                        <select
                          aria-label="显示图层"
                          value={layer}
                          onChange={(e) => {
                            solo(e.target.value);
                            action.current("layer:" + e.target.value);
                          }}
                        >
                          <option value="all">全部材质</option>
                          {stats.layers.map((l, i) => (
                            <option key={l.id} value={l.id}>
                              {i + 1} · {l.label} ({l.count})
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                    <small>
                      {stats.objects.toLocaleString()} 个网格 ·{" "}
                      {stats.triangles.toLocaleString()} 面
                    </small>
                    <small>
                      {precision === "source"
                        ? "逐节点显示，保留原网格"
                        : precision === "full"
                          ? "始终使用完整网格"
                          : lod === "ready"
                            ? "操作时简化，停手恢复原网格"
                            : lod === "pending"
                              ? "正在准备交互预览"
                              : "操作时降低分辨率，保留原网格"}
                    </small>
                  </div>
                )}
                <div className="axisPad" role="group" aria-label="沿坐标轴观察">
                  {(["x", "y", "z"] as const).map((axis) => (
                    <div key={axis} data-axis={axis}>
                      {principal[axis].map((cmd, i) => {
                        const name = (i ? "−" : "+") + axis.toUpperCase();
                        const shortcut =
                          (i ? "Shift+" : "") + axis.toUpperCase();
                        return (
                          <button
                            key={cmd}
                            aria-label={"从 " + name + " 轴观察"}
                            title={views[cmd][0] + " · " + shortcut}
                            aria-pressed={angle === views[cmd][0]}
                            onClick={() => {
                              action.current(cmd);
                              reveal(false);
                              host.current?.focus({ preventScroll: true });
                            }}
                          >
                            {name}
                          </button>
                        );
                      })}
                    </div>
                  ))}
                </div>
                {(
                  [
                    ["iso", "三维视角", Box],

                    [
                      "save",
                      saved ? "更新机位" : "保存机位",
                      saved ? BookmarkCheck : Bookmark,
                    ],
                    ["restore", "恢复机位", LocateFixed],
                  ] as const
                ).map(([cmd, label, Icon]) => (
                  <button
                    key={cmd}
                    data-kind={cmd}
                    disabled={cmd === "restore" && !saved}
                    data-chosen={label === angle}
                    onClick={() => {
                      action.current(cmd);
                      reveal(false);
                      selectorButton.current?.focus();
                    }}
                  >
                    <Icon />
                    {label}
                    {cmd === "restore" && <kbd>R</kbd>}
                    {cmd === "iso" && <kbd>Home</kbd>}
                  </button>
                ))}
                {!!(centre || outside || mounting) && (
                  <button
                    aria-pressed={markers}
                    onClick={() => {
                      showMarkers(!markers);
                      reveal(false);
                      host.current?.focus();
                    }}
                  >
                    <Ruler />
                    {markers ? "隐藏标注" : "显示标注"}
                    <kbd>D</kbd>
                  </button>
                )}
              </div>
            )}
          </div>
          {layer !== "all" && (
            <button
              className="clearIsolation"
              onClick={() => {
                solo("all");
                action.current("layer:all");
              }}
            >
              已隔离 · 显示全部
            </button>
          )}
          {markers && layer === "all" && (centre || outside || mounting) && (
            <div className="mobileDims" aria-label="模型直径，单位毫米">
              {centre && <span>内 ⌀{+centre.diameter_mm.toFixed(2)}</span>}
              {outside && <span>外 ⌀{+outside.diameter_mm.toFixed(2)}</span>}
              {mounting && (
                <span>
                  {report.hole_count} × ⌀{+mounting.diameter_mm.toFixed(2)}
                </span>
              )}{" "}
              mm
            </div>
          )}
          <div className="cameraNotice" role="status">
            {feedback}
          </div>
          <div className="meta mono">
            <Move3d />
            GLB <i />{" "}
            {report.mesh?.triangles
              ? report.mesh.triangles.toLocaleString() + " 三角面"
              : stats?.heavy
                ? stats.triangles.toLocaleString() + " 三角面"
                : "工坊预览"}
          </div>
          <span ref={pin} className="pin">
            <b />
            {selected ? "#" + selected + " ·" : report.hole_count + " ×"} ⌀
            {mounting?.diameter_mm.toFixed(2)} mm
          </span>
          {centre && (
            <span className="pin dimBore" ref={bore}>
              <b />⌀{centre.diameter_mm.toFixed(2)} mm
            </span>
          )}
          {outside && (
            <span className="pin dimShell" ref={shell}>
              <b />⌀{outside.diameter_mm.toFixed(2)} mm
            </span>
          )}
          <svg
            ref={compass}
            viewBox="0 0 78 78"
            className="compass"
            aria-label="模型坐标轴"
            role="img"
          >
            {["X", "Y", "Z"].map((axis, i) => (
              <g key={axis} color={["#ff988e", "#8de4bc", "#90bdff"][i]}>
                <line
                  x1="39"
                  y1="39"
                  x2="39"
                  y2="39"
                  stroke="currentColor"
                  strokeWidth="1.5"
                />
                <g>
                  <circle
                    r="8.5"
                    fill="#1b232e"
                    stroke="currentColor"
                    strokeWidth="1.2"
                  />
                  <text textAnchor="middle" y="3.4" fill="currentColor">
                    {axis}
                  </text>
                </g>
              </g>
            ))}
          </svg>
          <div className="colors" role="group" aria-label="外观">
            {[
              ["steel", "银灰金属"],
              ["dark", "石墨金属"],
              ["wire", "网格线框"],
            ].map(([k, n]) => (
              <button
                key={k}
                aria-pressed={look === k}
                aria-label={n}
                title={n}
                className={k + " " + (look === k ? "active" : "")}
                onClick={() => {
                  style(k);
                  finishName.current = k;
                  action.current(k);
                }}
              >
                {k === "wire" ? <VectorSquare /> : <span />}
              </button>
            ))}
          </div>
          {document.fullscreenEnabled && (
            <button
              className="viewFocus"
              aria-label={expanded ? "退出全屏" : "全屏预览"}
              title={expanded ? "退出全屏" : "全屏预览"}
              onClick={fullscreen}
            >
              {expanded ? <Minimize /> : <Maximize />}
            </button>
          )}
          <div className="orbit" role="group" aria-label="视图控制">
            <button
              title="缩小 · −"
              aria-label="缩小模型"
              onClick={() => action.current("out")}
            >
              <ZoomOut />
            </button>
            <button
              title="放大 · +"
              aria-label="放大模型"
              onClick={() => action.current("in")}
            >
              <ZoomIn />
            </button>
            <i />
            <button
              title="复位视角 · Home"
              aria-label="复位视角"
              onClick={() => action.current("iso")}
            >
              <Box />
            </button>
            <button
              title="正视图"
              aria-label="正视图"
              onClick={() => action.current("front")}
            >
              <Square />
            </button>
            <button
              title="网格"
              aria-label="网格"
              aria-pressed={grid}
              onClick={() => {
                lines.current = !grid;
                toggle(!grid);
                action.current("grid");
              }}
            >
              <Grid2x2 />
            </button>
            <i />
            <button
              title="保存当前视角 PNG"
              aria-label="保存当前视角 PNG"
              onClick={() => action.current("shot")}
            >
              <Camera />
            </button>
            {!report.auto && (
              <button onClick={() => action.current("send")}>
                <Rotate3d />
                用于讲解
              </button>
            )}
          </div>
        </>
      )}
    </div>
  );
}
