import { useState } from "react";
import { Boxes, ChevronDown, Copy, Cog, Fan } from "lucide-react";
import "./sceneDirector.css";
import "./assemblyDirector.css";
import { ProcessDirector } from "./ProcessDirector";
import { CinemaDirector } from "./CinemaDirector";

const assemblies = {
  mill: {
    label: "湿式球磨机",
    variable: "FT_MILL_BLEND",
    detail: "从磨矿装置群推向筒体和驱动端，对照缓慢回转的筒体与固定支座。",
    icon: Cog,
  },
  turbine: {
    label: "汽轮机通流段",
    variable: "FT_TURBINE_BLEND",
    detail: "从下半汽缸移向检修架上的转子，观察叶片反光和转轴慢转。",
    icon: Fan,
  },
} as const;

const modes = {
  preview: "预览提示词",
  fixed: "离线基准",
  replay: "导入导演稿",
  live: "模型导演",
} as const;

type Kind = keyof typeof assemblies;
type Mode = keyof typeof modes;
type Source = "config" | "astra";
type Device = "CPU" | "METAL";

function commands(
  kind: Kind,
  mode: Mode,
  source: Source,
  device: Device,
  drive: boolean,
) {
  const tool = ".venv/bin/python -B -m tools.";
  const plan = kind + (mode === "preview" ? "-preview" : "-plan");
  const direct = tool + "direct_assembly " + plan + " --kind " + kind;
  if (mode === "preview") return direct;
  const online =
    source === "astra"
      ? "--live --profile gpt-6.3-astra"
      : '--live --config "$HOME/Downloads/scene-provider.json"';
  const flags = {
    live: online,
    replay: '--replay "$HOME/Downloads/' + kind + '.json"',
    fixed: "--fixed",
  };
  const cutaway = kind === "mill" && drive;
  const render =
    tool +
    "render_assembly " +
    plan +
    ' "$' +
    assemblies[kind].variable +
    '" ' +
    (cutaway ? "mill-drive --motion --drive" : kind + "-film --motion") +
    (device === "METAL" ? " --device METAL" : "");
  return direct + " " + flags[mode] + " &&\n" + render;
}

export function AssemblyDirector({ step }: { step: 461 | 477 }) {
  return (
    <>
      <AssemblySetup step={step} />
      <ProcessDirector key={step} step={step} />
      <CinemaDirector key={"cinema" + step} step={step} />
    </>
  );
}

function AssemblySetup({ step }: { step: 461 | 477 }) {
  const [kind, setKind] = useState<Kind>(step === 477 ? "mill" : "turbine");
  const [mode, setMode] = useState<Mode>("preview");
  const [source, setSource] = useState<Source>("config");
  const [device, setDevice] = useState<Device>("CPU");
  const [drive, setDrive] = useState(false);
  const { variable, detail } = assemblies[kind];
  const command = commands(kind, mode, source, device, drive);

  return (
    <details className="sceneDirector assemblyDirector">
      <summary>
        <Boxes aria-hidden="true" />
        复杂装配导演 <span>教学慢放</span>
        <ChevronDown aria-hidden="true" />
      </summary>
      <div className="sceneBody">
        <div
          className="sceneModes assemblyKinds"
          role="group"
          aria-label="装配场景"
        >
          {(Object.keys(assemblies) as Kind[]).map((id) => {
            const { icon: Icon, label } = assemblies[id];
            return (
              <button
                key={id}
                type="button"
                aria-pressed={kind === id}
                onClick={() => setKind(id)}
              >
                <Icon aria-hidden="true" />
                {label}
              </button>
            );
          })}
        </div>
        <p>{detail}</p>
        <div className="sceneModes" role="group" aria-label="装配导演模式">
          {(Object.keys(modes) as Mode[]).map((id) => (
            <button
              key={id}
              type="button"
              aria-pressed={mode === id}
              onClick={() => setMode(id)}
            >
              {modes[id]}
            </button>
          ))}
        </div>
        {mode === "preview" ? (
          <p>
            在本机生成 <code>{kind}-preview/prompt.txt</code>{" "}
            和运行记录。无需工程或模型，不渲染。
          </p>
        ) : mode === "fixed" ? (
          <p>
            使用固定材质、灯光与轨道方案，本地输出可编辑工程及短片，无需模型。
          </p>
        ) : mode === "replay" ? (
          <div className="sceneReplay">
            <ol>
              <li>
                用预览命令生成 <code>{kind}-preview/prompt.txt</code>
                ，将提示词交给自选模型。
              </li>
              <li>
                将回复中的纯 JSON 对象存为 <code>~/Downloads/{kind}.json</code>
                ，再离线校验和渲染。
              </li>
            </ol>
          </div>
        ) : (
          <>
            <label>
              模型来源
              <select
                value={source}
                onChange={(event) =>
                  setSource(event.target.value === "astra" ? "astra" : "config")
                }
              >
                <option value="config">自定义 API · 本地配置</option>
                <option value="astra">WorkBuddy · GPT-6.3 Astra</option>
              </select>
            </label>
            {source === "config" && (
              <p>
                复用工坊 401 或 404「三维导演」导出的{" "}
                <code>~/Downloads/scene-provider.json</code>
                。密钥只放在本地环境变量中。
              </p>
            )}
            <p className="sceneWarning">
              执行命令会发送通用装配提示词，可能产生费用。请先核实模型权限、预算与本地工程。
            </p>
          </>
        )}
        {mode !== "preview" && (
          <>
            <label className="assemblyDevice">
              渲染设备
              <select
                value={device}
                onChange={(event) =>
                  setDevice(event.target.value === "METAL" ? "METAL" : "CPU")
                }
              >
                <option value="CPU">CPU</option>
                <option value="METAL">Apple Metal</option>
              </select>
            </label>
            {kind === "mill" && (
              <div className="assemblyCutaway">
                <label>
                  <input
                    type="checkbox"
                    checked={drive}
                    onChange={(event) => setDrive(event.target.checked)}
                  />
                  虚拟齿轮剖示
                </label>
                <p>
                  {drive
                    ? "仅为教学显示大、小齿轮，另存至 mill-drive，原工程不变。"
                    : "保留完整外罩。勾选后仅为教学展示传动结构。"}
                </p>
              </div>
            )}
            <p className="assemblySource">
              将环境变量 <code>{variable}</code> 设为本机可信 .blend
              文件的绝对路径。仅支持工坊文档指定的装配结构，需 Blender、FFmpeg
              和 ffprobe。
            </p>
          </>
        )}
        <CopyCommand key={command} command={command} />
        <p>
          在镜证仓库根目录执行，输出目录须不存在。本面板不读取工坊输入或上传客户文件。
        </p>
      </div>
    </details>
  );
}

function CopyCommand({ command }: { command: string }) {
  const [notice, setNotice] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      setNotice("命令已复制，尚未执行。");
    } catch {
      setNotice("无法访问剪贴板，请手动选中上方命令复制。");
    }
  }

  return (
    <>
      <div className="sceneCopy">
        <strong>终端命令</strong>
        <button type="button" onClick={copy}>
          <Copy aria-hidden="true" />
          复制命令
        </button>
      </div>
      <pre tabIndex={0} aria-label="装配导演命令">
        {command}
      </pre>
      <span role="status">{notice}</span>
    </>
  );
}
