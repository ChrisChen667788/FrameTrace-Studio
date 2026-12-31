import { useRef, useState } from "react";
import {
  ArrowLeft,
  ShieldCheck,
  FileSearch,
  Download,
  FileText,
  X,
  AlertTriangle,
  ChevronDown,
} from "lucide-react";
import { api } from "./model";
import "./servicePanel.css";
type Transfer = {
  connection: string;
  transport: string;
  requires_auth: boolean;
  approval_required: boolean;
};
type Step = {
  id: string;
  title: string;
  status: string;
  reason?: string;
  transfers?: Transfer[];
};
type Result = {
  sent: false;
  revision: number;
  catalog_revision: number;
  steps: Step[];
  constraints: string[];
  diagnostics: {
    schema: string;
    sent: false;
    file_count: number;
    material_bytes: number;
  };
};
const transports: Record<string, string> = {
  process: "本机进程",
  loopback: "本机接口",
  lan: "内网",
  external: "外部服务",
};
const states: Record<string, string> = {
  blocked: "已阻止",
  skipped: "已跳过",
  planned: "已编排",
};
const limits: Record<string, string> = {
  no_network: "禁止联网",
  no_external: "禁止外部云服务",
  no_music: "不加配乐",
  no_voice: "不配音",
  no_object_change: "保留主体",
};
const mb = 1024 * 1024;
function readFile(file: File) {
  return new Promise<{ name: string; base64: string }>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () =>
      resolve({ name: file.name, base64: String(reader.result).split(",")[1] });
    reader.onerror = reader.onabort = () =>
      reject(new Error("读取附件失败，请重新选择本机文件。"));
    reader.readAsDataURL(file);
  });
}
function download(result: Result) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(result.diagnostics, null, 2)], {
      type: "application/json",
    }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = "frametrace-transfer-r" + result.revision + ".json";
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
type Props = {
  prefix: string;
  steps: Step[];
  revision: number;
  catalogRevision: number;
  unsaved: boolean;
  close: () => void;
};
export function TransferPanel({
  prefix,
  steps,
  revision,
  catalogRevision,
  unsaved,
  close,
}: Props) {
  const [file, choose] = useState<File>(),
    [rule, write] = useState(""),
    [result, save] = useState<Result>(),
    [error, report] = useState(""),
    [busy, working] = useState(false),
    [only, limit] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  function update(next?: File) {
    choose(next);
    save(undefined);
    report("");
    if (input.current) input.current.value = "";
  }
  async function check() {
    if (busy || unsaved) return;
    save(undefined);
    report("");
    working(true);
    try {
      if (file && file.size > 2 * mb)
        throw Error("单个附件限 2 MiB，请分批检查。");
      const data = await api(prefix + "transfer", "POST", {
        revision,
        catalog_revision: catalogRevision,
        instruction: rule.trim(),
        attachments: file ? [await readFile(file)] : [],
      });
      if (
        data.sent !== false ||
        data.revision !== revision ||
        data.catalog_revision !== catalogRevision ||
        data.diagnostics?.sent !== false ||
        data.diagnostics.schema !== "ft-transfer-summary/1"
      )
        throw Error("版本或诊断格式已变更，请重新打开管线设置。");
      save(data);
    } catch (e) {
      report(e instanceof Error ? e.message : "无法检查，请重试。");
    } finally {
      working(false);
    }
  }
  const display = (result?.steps || steps).map((s) => ({
    ...s,
    title: steps.find((t) => t.id === s.id)?.title || s.id,
    routes: s.transfers || [],
  }));
  const outside = (row: (typeof display)[number]) =>
    row.routes.some((r) => ["lan", "external"].includes(r.transport));
  const count = display.filter(outside).length;
  return (
    <section className="svPanel" aria-label="外发预检">
      <div className="svHead">
        <button onClick={close}>
          <ArrowLeft />
          返回工序
        </button>
        <h3>外发预检</h3>
        <small className="svRight">仅检查 · 不发单</small>
      </div>
      <p>
        查看材料会经过哪些服务。可添加限制或一份附件，在当前工作台服务上检查。材料不会发送给模型供应商。
      </p>
      {unsaved ? (
        <div className="ftAlert">
          <AlertTriangle />
          以下为预演路径。先保存配置或放弃预演，再检查附件。
        </div>
      ) : (
        <>
          <fieldset disabled={busy}>
            <div className="svInputs">
              <input
                aria-label="附加限制"
                value={rule}
                placeholder="附加限制，例如禁止联网"
                maxLength={512}
                onChange={(e) => {
                  write(e.target.value);
                  save(undefined);
                  report("");
                }}
              />
              <input
                hidden
                type="file"
                aria-label="检查本地附件"
                accept=".txt,.md,.log,.json,.jsonl,.csv,.zip"
                ref={input}
                onChange={(e) => update(e.target.files?.[0])}
              />
              <button onClick={() => input.current?.click()}>
                <FileText />
                {file ? "更换附件" : "选择附件"}
              </button>
              <button className="primary" onClick={check}>
                <FileSearch />
                {busy ? "检查中…" : "开始预检"}
              </button>
            </div>
            {file ? (
              <div className="svCount">
                <span>
                  {file.name} · {Math.ceil(file.size / 1024)} KiB
                </span>
                <button onClick={() => update()}>
                  <X />
                  移除附件
                </button>
              </div>
            ) : (
              <small>
                可选 TXT、MD、CSV、LOG、JSON、JSONL 或 ZIP，单个文件不超过 2
                MiB。离开此页会清空检查材料。
              </small>
            )}
          </fieldset>
          {error && (
            <p className="ftFlag" role="alert">
              {error}
            </p>
          )}
          {result && (
            <div className="svChecked" role="status">
              <ShieldCheck />
              <span>
                已检查 {result.diagnostics.file_count} 份文件，未外发。
                <small>
                  诊断仅含数量、状态和传输类型，请勿将预检作为正式授权。
                </small>
              </span>
              <button onClick={() => download(result)}>
                <Download />
                导出脱敏诊断
              </button>
            </div>
          )}
        </>
      )}
      {result && (
        <p className="svRuleSummary">
          有效限制　
          {result.constraints.length
            ? result.constraints.map((k) => limits[k] ?? k).join(" · ")
            : "无附加限制"}
          {rule.trim() && (
            <small>
              请确认上方列出了你的全部限制。若有遗漏，请返回工序手动勾选，保存后复查。
            </small>
          )}
        </p>
      )}
      <div className="svCount">
        <small role="status">
          {result ? "本次检查" : "配置路径"} · {count} 个工序涉及内网或外部服务
          · {display.filter((s) => s.status === "blocked").length} 个被阻止
        </small>
        <button aria-pressed={only} onClick={() => limit(!only)}>
          {only ? "显示全部" : "仅看离机路径"}
        </button>
      </div>
      {only && !count && <p>当前没有离开本机的路径。</p>}
      {display
        .filter((s) => !only || outside(s))
        .map((s) => (
          <div className="svPath" key={s.id}>
            <span>{s.title}</span>
            <small className={s.status === "blocked" ? "ftFlag" : ""}>
              {states[s.status] || s.status}
            </small>
            {s.routes.length ? (
              <details>
                <summary>
                  <ChevronDown />
                  {[
                    ...new Set(s.routes.map((r) => transports[r.transport])),
                  ].join(" · ")}
                  {s.routes.some((r) => r.approval_required) && <em>需授权</em>}
                </summary>
                {s.routes.map((r) => (
                  <small key={r.connection}>
                    {r.connection} · {transports[r.transport]} ·{" "}
                    {r.requires_auth ? "需要凭据" : "未要求凭据"}
                  </small>
                ))}
              </details>
            ) : (
              <small>{s.reason || "无传输"}</small>
            )}
          </div>
        ))}
    </section>
  );
}
