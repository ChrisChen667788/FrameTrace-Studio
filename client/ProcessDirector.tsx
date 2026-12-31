import { useId, useState } from "react";
import {
  ChevronDown,
  Copy,
  Film,
  ScanEye,
  SlidersHorizontal,
} from "lucide-react";
import "./processDirector.css";

const shots = {
  mill: ["球磨机整机", "沿驱动端靠近筒体，保留完整防护罩。"],
  charge: ["磨矿剖面", "观察筒内磨球、矿石颗粒和矿浆的相对运动。"],
  turbine: ["转子检修展示", "慢转移出的转子，观察轴颈和叶片的光影。"],
  steam: [
    "汽轮机通流剖面",
    "在独立三级剖面中追踪蒸汽做功。光迹标示比总焓变化。",
  ],
} as const;
const routes = {
  local: ["本地规则 · 离线", ""],
  astra: ["WorkBuddy · GPT-6.3 Astra", "--profile gpt-6.3-astra"],
  config: ["自定义 API", '--config "$HOME/Downloads/scene-provider.json"'],
} as const;
type Shot = keyof typeof shots;
type Route = keyof typeof routes;

export function ProcessDirector({ step }: { step: 461 | 477 }) {
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const [shot, setShot] = useState<Shot>(step === 477 ? "charge" : "steam");
  const [route, setRoute] = useState<Route>("local");
  const [metal, setMetal] = useState(false);
  const [finish, setFinish] = useState(false);
  const [render, setRender] = useState(false);
  const mill = shot === "mill" || shot === "charge";
  const output = "process-" + shot + (render ? "-film" : "-draft");
  const command = [
    '.venv/bin/python -B -m tools.process_reel "$FT_ASSEMBLY"',
    output,
    "--shot " + shot,
    mill && finish && '--finish "$FT_FINISH"',
    routes[route][1],
    metal && "--device METAL",
    render && "--render",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <section className="sceneDirector processDirector">
      <button
        className="processToggle"
        type="button"
        aria-controls={id}
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
      >
        <ScanEye aria-hidden="true" />
        工艺剖面与自动审片
        <ChevronDown aria-hidden="true" />
      </button>
      <div id={id} hidden={!expanded}>
        {expanded && (
          <div className="sceneBody">
            <div className="sceneModes" role="group" aria-label="工艺镜头">
              {(Object.keys(shots) as Shot[]).map((key) => (
                <button
                  type="button"
                  key={key}
                  aria-pressed={shot === key}
                  onClick={() => {
                    setShot(key);
                    if (key === "turbine" || key === "steam") setFinish(false);
                  }}
                >
                  {shots[key][0]}
                </button>
              ))}
            </div>
            <p>{shots[shot][1]}</p>
            <p className="processSource">
              将 <code>FT_ASSEMBLY</code> 指向上一步的
              {mill ? "球磨机" : "汽轮机"}新版整机渲染目录，例如{" "}
              <code>{mill ? "mill" : "turbine"}-film</code>。请选择含
              <code> scene.blend </code>
              和复开记录的目录，勿填单个文件或齿轮剖示目录。
            </p>
            {mill && (
              <>
                <label className="processChoice">
                  <input
                    type="checkbox"
                    checked={finish}
                    onChange={(event) => setFinish(event.target.checked)}
                  />
                  用现场照片统计调整材质
                </label>
                {finish && (
                  <p>
                    将 <code>FT_FINISH</code> 指向本地照片标定生成的 JSON
                    文件。原照片留在本机。
                  </p>
                )}
              </>
            )}
            <label>
              审片方式
              <select
                value={route}
                onChange={(event) => setRoute(event.target.value as Route)}
              >
                {(Object.keys(routes) as Route[]).map((key) => (
                  <option key={key} value={key}>
                    {routes[key][0]}
                  </option>
                ))}
              </select>
            </label>
            <p>
              先渲染 5
              帧，检查曝光、明暗变化和边缘细节。建议修改时自动重渲试片，再在本地比较并选片。
            </p>
            {route === "config" && (
              <p>
                使用工坊 401 或 404 导出的{" "}
                <code>~/Downloads/scene-provider.json</code>
                ，密钥保留在本地环境变量。
              </p>
            )}
            {route !== "local" && (
              <p className="sceneWarning">
                执行后，模型仅收到通用审片指令、镜头类型与匿名数值。画面、路径和工程不上传。模型调用可能产生费用。
              </p>
            )}
            <label className="processDevice">
              试片及正片设备
              <select
                value={metal ? "METAL" : "CPU"}
                onChange={(event) => setMetal(event.target.value === "METAL")}
              >
                <option value="CPU">CPU</option>
                <option value="METAL">Apple Metal</option>
              </select>
            </label>
            <div className="sceneModes" role="group" aria-label="工艺输出范围">
              <button
                type="button"
                aria-pressed={!render}
                onClick={() => setRender(false)}
              >
                <SlidersHorizontal aria-hidden="true" />
                仅试片
              </button>
              <button
                type="button"
                aria-pressed={render}
                onClick={() => setRender(true)}
              >
                <Film aria-hidden="true" />
                试片与正片
              </button>
            </div>
            <p>
              {render
                ? "选片后继续渲染 720p 正片，共 96 帧、4 秒。"
                : "完成试片与审片后停止，暂不渲染正片。"}
            </p>
            <ProcessCommand key={command} command={command} />
            <p>
              复制后请在镜证仓库根目录执行。输出目录 <code>{output}</code>{" "}
              须不存在。
            </p>
          </div>
        )}
      </div>
    </section>
  );
}

function ProcessCommand({ command }: { command: string }) {
  const [status, setStatus] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      setStatus("已复制，尚未执行。");
    } catch {
      setStatus("剪贴板不可用，请手动选中下方命令复制。");
    }
  }
  return (
    <>
      <div className="sceneCopy">
        <strong>本机终端</strong>
        <button type="button" onClick={copy}>
          <Copy aria-hidden="true" />
          复制审片命令
        </button>
      </div>
      <span role="status">{status}</span>
      <pre tabIndex={0} aria-label="工艺审片命令">
        {command}
      </pre>
    </>
  );
}
