import { useState } from "react";
import { Aperture, ChevronDown, Copy, Download } from "lucide-react";
import { download } from "./LabFields";
import "./sceneDirector.css";

const modes = {
  preview: "预览提示词",
  baseline: "离线基准",
  live: "模型导演",
  replay: "导入导演稿",
} as const;
type Mode = keyof typeof modes;
type Source = "astra" | "minimax" | "config";
const protocols = {
  responses: "OpenAI Responses",
  chat_completions: "Chat Completions",
  messages: "Anthropic Messages",
};
const paths = {
  responses: "/v1/responses",
  chat_completions: "/v1/chat/completions",
  messages: "/v1/messages",
};

function validEndpoint(text: string) {
  if (
    !/^https?:\/\/[^/]+\/[^/]/.test(text) ||
    /[\\\s?#\x00-\x1f\x7f]/.test(text)
  )
    return false;
  try {
    const url = new URL(text);
    if (
      url.username ||
      url.password ||
      text.split("/")[2].includes("@") ||
      url.port === "0" ||
      url.pathname === "/"
    )
      return false;
    if (url.protocol === "https:") return true;
    return /^http:\/\/(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?\//i.test(
      text,
    );
  } catch {
    return false;
  }
}

// Only trusted, fixed choices enter shell commands. Custom settings travel in JSON.
function commands(step: 401 | 404, mode: Mode, source: Source) {
  const name = step === 401 ? "401" : "404";
  const route =
    source === "config" ? "custom" : source === "minimax" ? "minimax" : "astra";
  const suffix = mode === "live" ? route : mode;
  const folder = "scene-" + name + "-" + suffix;
  const model =
    source !== "astra"
      ? '--config "${HOME}/Downloads/scene-provider.json"'
      : "--profile gpt-6.3-astra";
  const flags =
    mode === "baseline"
      ? " --baseline"
      : mode === "live"
        ? " --live " + model
        : mode === "replay"
          ? ' --replay "${HOME}/Downloads/scene-' + name + '.json"'
          : "";
  const prepare =
    ".venv/bin/python -B -m tools.direct_scene " +
    folder +
    " --step " +
    name +
    flags;
  return mode === "preview"
    ? prepare
    : prepare +
        " &&\n.venv/bin/python -B -m tools.render_scene " +
        folder +
        " " +
        folder +
        "-render --motion";
}

export function SceneDirector({ step }: { step: 401 | 404 }) {
  const [mode, setMode] = useState<Mode>("preview");
  const [source, setSource] = useState<Source>("astra");
  const [protocol, setProtocol] = useState<keyof typeof protocols>("responses");
  const [endpoint, setEndpoint] = useState("");
  const [model, setModel] = useState("");
  const [variable, setVariable] = useState("SCENE_API_KEY");
  const [status, report] = useState("");
  const online = mode === "live",
    custom = online && source !== "astra";
  const profile = {
    protocol,
    endpoint: endpoint.trim(),
    model: model.trim(),
    api_key_env: variable.trim(),
  };
  const problem =
    /(?:^|[\/])(?:sk-|Bearer +|ghp_|github_pat_)/i.test(profile.model) ||
    /\/(?:sk-|ghp_|github_pat_)/i.test(profile.endpoint)
      ? "请移除疑似密钥，只填写接口、模型名和变量名。"
      : !validEndpoint(profile.endpoint)
        ? "请输入完整 HTTPS 接口路径。本机可用 HTTP，不含账户、查询参数或片段。"
        : !/^[a-zA-Z0-9][a-zA-Z0-9._/:@+-]{0,159}$/.test(profile.model)
          ? "请填写服务商提供的模型 ID。"
          : !/^[a-zA-Z_][a-zA-Z_0-9]{0,127}$/.test(profile.api_key_env)
            ? "变量名仅用字母、数字、下划线，不能以数字开头。"
            : "";
  const command = commands(step, mode, source);
  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      report("已复制，尚未执行。");
    } catch {
      report("浏览器限制剪贴板访问，请手动选中命令复制。");
    }
  }
  return (
    <details className="sceneDirector" onChangeCapture={() => report("")}>
      <summary>
        <Aperture />
        三维导演 <span>标准件演练</span>
        <ChevronDown />
      </summary>
      <div className="sceneBody">
        <p>
          仅使用内置 #{step} {step === 401 ? "法兰接管" : "换热器错排管板"}
          ，不读取本页表单或项目资料。
        </p>
        <div className="sceneModes" role="group" aria-label="导演模式">
          {(Object.keys(modes) as Mode[]).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={mode === m}
              onClick={() => {
                setMode(m);
                report("");
              }}
            >
              {modes[m]}
            </button>
          ))}
        </div>
        {online ? (
          <>
            <label>
              模型来源
              <select
                value={source}
                onChange={(e) => {
                  const value = e.target.value as Source;
                  if (value === "minimax") {
                    setProtocol("chat_completions");
                    setEndpoint("");
                    setModel("MiniMax-M4");
                    setVariable("MINIMAX_API_KEY");
                  }
                  setSource(value);
                }}
              >
                <option value="astra">WorkBuddy · GPT-6.3 Astra</option>
                <option value="minimax">MiniMax-M4 · 独立 API</option>
                <option value="config">自定义 API</option>
              </select>
            </label>
            {custom && (
              <>
                {source === "minimax" && (
                  <p>
                    本机 WorkBuddy 的 MiniMax
                    接口仅限其应用内调用。请使用独立授权的完整接口地址和环境变量，确认模型
                    ID 可用。也可以在 WorkBuddy
                    中生成方案，再选「导入导演稿」离线回放。
                  </p>
                )}
                <p>只填密钥所在的环境变量名。请勿在任何字段粘贴密钥。</p>
                <label>
                  协议
                  <select
                    value={protocol}
                    onChange={(e) => {
                      setProtocol(e.target.value as keyof typeof protocols);
                      setEndpoint("");
                    }}
                  >
                    {Object.entries(protocols).map(([v, label]) => (
                      <option key={v} value={v}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  完整接口地址
                  <input
                    type="url"
                    placeholder={"https://host.example" + paths[protocol]}
                    maxLength={512}
                    autoComplete="off"
                    spellCheck={false}
                    value={endpoint}
                    onChange={(e) => setEndpoint(e.target.value)}
                  />
                </label>
                <label>
                  模型 ID
                  <input
                    autoComplete="off"
                    maxLength={160}
                    placeholder="模型的实际调用名称"
                    spellCheck={false}
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                  />
                </label>
                <label>
                  密钥环境变量名
                  <input
                    autoComplete="off"
                    maxLength={128}
                    spellCheck={false}
                    value={variable}
                    onChange={(e) => setVariable(e.target.value)}
                  />
                </label>
                {problem && (
                  <p className="sceneWarning" role="status">
                    {problem}
                  </p>
                )}
                <button
                  type="button"
                  disabled={!!problem}
                  onClick={() => {
                    download(
                      new Blob([JSON.stringify(profile, null, 2) + "\n"], {
                        type: "application/json",
                      }),
                      "scene-provider.json",
                    );
                    report("已请求下载，请核对文件名与位置。");
                  }}
                >
                  <Download />
                  下载模型配置
                </button>
                <p>
                  将配置保存到
                  ~/Downloads/scene-provider.json，确认可信域名，并在本机终端设置对应环境变量。若下载时文件重名，请核对实际读取的配置。
                </p>
              </>
            )}
            <p className="sceneWarning">
              执行在线命令会向所选接口发送标准件提示词，可能消耗额度。页面不会发起请求。
            </p>
          </>
        ) : mode === "replay" ? (
          <div className="sceneReplay">
            <strong>离线回放 · 无需 API 配置</strong>
            <ol>
              <li>
                先执行「预览提示词」的命令，打开{" "}
                <code>scene-{step}-preview/prompt.txt</code>。
              </li>
              <li>
                将提示词交给 WorkBuddy 中的 MiniMax-M4 或其他模型。把回复中的纯
                JSON 对象另存为 <code>~/Downloads/scene-{step}.json</code>
                ，不含代码围栏或说明文字。
              </li>
              <li>
                确认导演稿对应 #{step}
                ，再执行下方命令。本地校验通过后渲染，不再请求模型。
              </li>
            </ol>
            <p>
              复审时与离线基准对照，检查孔壁是否清楚、金属高光是否过曝、起落幅是否平稳。
            </p>
          </div>
        ) : (
          <p>
            {mode === "preview"
              ? "只生成 prompt.txt 和 run.json，先检查将发送的提示词。"
              : "使用固定三点布光，在本机生成 Blender 工程与运镜短片，不请求模型。"}
          </p>
        )}
        <div className="sceneCopy">
          <strong>终端命令</strong>
          <button type="button" disabled={custom && !!problem} onClick={copy}>
            <Copy />
            复制命令
          </button>
        </div>
        <pre tabIndex={0}>{command}</pre>
        <p>
          在镜证仓库根目录手动执行。输出目录必须尚不存在。
          {mode !== "preview" && "渲染需要 Blender 与 FFmpeg。"}
        </p>
        <span role="status">{status}</span>
      </div>
    </details>
  );
}
