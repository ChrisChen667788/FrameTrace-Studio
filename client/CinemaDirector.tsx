import { useId, useState } from "react";
import { Aperture, ChevronDown, Copy } from "lucide-react";
import "./processDirector.css";

const subjects = {
  wet: [
    "湿磨截面",
    "二维颗粒碰撞、能量阈值破碎与一维浅水计算。单向作用，示例数据仅供观察。",
  ],
  drum: ["球磨机", "低角度横移，观察车间体积光、筒体涂层和磨损。"],
  rotor: ["转子特写", "沿叶列移动。抽查动叶与周围网格的交点、金属度和对焦。"],
} as const;
const outputs = {
  preview: "三帧试片",
  still: "4K 定帧",
  movie: "1080p 动画",
} as const;
type Shot = keyof typeof subjects;

export function CinemaDirector({ step }: { step: 461 | 477 }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [shot, setShot] = useState<Shot>(step === 461 ? "rotor" : "wet");
  const [mode, setMode] = useState<keyof typeof outputs>("preview");
  const [vision, setVision] = useState(false);
  const [retry, setRetry] = useState(false);
  const [metal, setMetal] = useState(false);
  const [copied, setCopied] = useState("");
  const [failure, setFailure] = useState("");
  const output = ["cinema", shot, mode, vision ? "review" : "local"].join("-");
  const command = [
    ".venv/bin/python -B -m tools.cinema_pass",
    output,
    "--shot " + shot,
    shot !== "wet" && '--source "${FT_PROCESS:?请指定工艺正片目录}"',
    "--mode " + mode,
    metal && "--device METAL",
    vision && '--ollama "${FT_VISION:?请指定本机视觉模型}"',
    vision && retry && mode !== "movie" && "--retry",
  ]
    .filter(Boolean)
    .join(" ");
  async function copyCommand() {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(command);
      setFailure("");
    } catch {
      setCopied("");
      setFailure(command);
    }
  }

  return (
    <section className="sceneDirector cinemaDirector">
      <button
        type="button"
        className="processToggle"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
      >
        <Aperture aria-hidden="true" />
        工业精修与视觉复核
        <ChevronDown aria-hidden="true" />
      </button>
      <div id={id} hidden={!open}>
        {open && (
          <div className="sceneBody">
            <div className="sceneModes" role="group" aria-label="精修场景">
              {(Object.keys(subjects) as Shot[]).map((key) => (
                <button
                  type="button"
                  key={key}
                  aria-pressed={shot === key}
                  onClick={() => setShot(key)}
                >
                  {subjects[key][0]}
                </button>
              ))}
            </div>
            <p>{subjects[shot][1]}</p>
            <p className="processSource">
              {shot === "wet" ? (
                "直接生成独立计算截面，无需设备工程。"
              ) : (
                <>
                  将 <code>FT_PROCESS</code> 指向上一步
                  {shot === "drum" ? "球磨机整机" : "转子检修展示"}的{" "}
                  <code>master</code> 目录，需含工程和复开记录。
                </>
              )}
            </p>
            <label className="processDevice">
              精修规格
              <select
                value={mode}
                onChange={(e) => {
                  setMode(e.target.value as keyof typeof outputs);
                  setRetry(false);
                }}
              >
                {Object.entries(outputs).map(([key, text]) => (
                  <option key={key} value={key}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
            <p>
              {mode === "preview"
                ? "832 × 468，首帧、中帧、尾帧。"
                : mode === "movie"
                  ? `24 fps · ${shot === "wet" ? "72 帧，3 秒" : "48 帧，2 秒"}。逐帧渲染并校验编码。`
                  : "3840 × 2160，原生渲染中间一帧，32 采样。"}
            </p>
            <label className="processChoice">
              <input
                type="checkbox"
                checked={metal}
                onChange={(e) => setMetal(e.target.checked)}
              />
              用 Apple Metal 加速
            </label>
            <label className="processChoice">
              <input
                type="checkbox"
                checked={vision}
                onChange={(e) => {
                  setVision(e.target.checked);
                  setRetry(false);
                }}
              />
              本机视觉模型看图
            </label>
            {vision && (
              <>
                <p>
                  将 <code>FT_VISION</code> 设为 Ollama
                  已安装的视觉模型名。只向本机发送去除文件信息的画面缩略图，仍需人工复核。
                </p>
                {mode !== "movie" && (
                  <label className="processChoice">
                    <input
                      type="checkbox"
                      checked={retry}
                      onChange={(e) => setRetry(e.target.checked)}
                    />
                    允许追加一次调参试渲，保留原稿
                  </label>
                )}
              </>
            )}
            <div className="sceneCopy">
              <strong>本机终端</strong>
              <button type="button" onClick={copyCommand}>
                <Copy aria-hidden="true" />
                复制精修命令
              </button>
            </div>
            <span role="status">
              {copied === command
                ? "已复制，尚未执行。"
                : failure === command
                  ? "无法访问剪贴板，请手动复制。"
                  : ""}
            </span>
            <pre tabIndex={0} aria-label="精修命令">
              {command}
            </pre>
            <p>
              在镜证仓库根目录执行，输出目录须不存在。切换模式后请重新复制。
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
