import { useEffect, useState } from "react";
import { Download, Camera, RefreshCcw, Clapperboard } from "lucide-react";
import { api, fileURL, Project } from "./model";

export function Photo({
  p,
  locked,
  onUse,
}: {
  p: Project;
  locked: boolean;
  onUse: (b: Blob) => void;
}) {
  const [state, set] = useState("check"),
    [error, warn] = useState("");
  const [copying, setCopying] = useState(false);
  const path = "p/" + p.pid + "/" + p.v + "/photo";
  async function status(create = false) {
    try {
      warn("");
      if (create) set("check");
      const r = await api(path, create ? "POST" : "GET");
      set(r.status);
    } catch (e: any) {
      warn(e.message);
      set("error");
    }
  }
  useEffect(() => {
    status();
  }, []);
  useEffect(() => {
    if (state === "running") {
      const t = setTimeout(() => status(), 2000);
      const h = setInterval(() => status(), 5000);
      return () => {
        clearTimeout(t);
        clearInterval(h);
      };
    }
  }, [state]);
  const image = fileURL(p, "studio.png");
  if (state === "ready")
    return (
      <div className="photo">
        <img className="drawing" alt="Blender 产品效果图" src={image} />
        <div className="orbit">
          <a href={image} download={p.data.title + "-R" + p.v + ".png"}>
            <Download />
            PNG · 1600 × 1200
          </a>
          <button
            disabled={locked || copying}
            title={locked ? "请在可编辑的已保存版本中使用" : undefined}
            onClick={async () => {
              warn("");
              setCopying(true);
              try {
                const r = await fetch(image);
                if (!r.ok) throw new Error();
                onUse(await r.blob());
              } catch {
                warn("未能读取效果图，请检查本机文件后重试。");
              } finally {
                setCopying(false);
              }
            }}
          >
            {copying ? <RefreshCcw className="spin" /> : <Clapperboard />}
            用于讲解
          </button>
        </div>
        {error && (
          <p className="photoError" role="alert">
            {error}
          </p>
        )}
      </div>
    );
  return (
    <div className="missing photoStatus" aria-live="polite">
      {state === "running" || state === "check" ? (
        <RefreshCcw className="spin" />
      ) : (
        <Camera />
      )}
      <h2>
        {state === "check"
          ? "正在检查渲染状态"
          : state === "running"
            ? "Blender 正在本机处理"
            : "生成产品效果图"}
      </h2>
      <p>Cycles · 4 线程 CPU · 1600 × 1200</p>
      {error && <p role="alert">{error}</p>}
      {state === "running" ? (
        <p>可以离开此页，稍后回到本版查看。</p>
      ) : state === "check" ? null : locked ? (
        <p>请在可编辑的已保存版本中启动渲染。</p>
      ) : (
        <button className="primary" onClick={() => status(true)}>
          启动本机 Blender
        </button>
      )}
      {state === "error" && (
        <button
          onClick={() => {
            set("check");
            status();
          }}
        >
          <RefreshCcw />
          重新检查渲染状态
        </button>
      )}
    </div>
  );
}
