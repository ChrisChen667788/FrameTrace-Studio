import { useRef, useState } from "react";
import {
  ChevronRight,
  FileSearch,
  FlaskConical,
  ShieldAlert,
  BookOpenCheck,
  Download,
  Binary,
} from "lucide-react";
import { api } from "./model";
import "./evidencePanel.css";

const sources = {
  analogue: "同型示意",
  vendor: "厂商说明",
  site: "现场外观",
  drawing: "设计图纸",
  asbuilt: "竣工图纸",
  inspection: "内部检查",
  measurement: "现场实测",
  nameplate: "实物铭牌",
  acceptance: "验收记录",
};
const claims = {
  exterior: "设备外观",
  installed: "现场实装",
  internal: "内部结构",
  parameter: "实测参数",
  principle: "工作原理",
  design: "设计要求",
};
const initial = {
  equipment: "",
  revision: "",
  text: "",
  claim: "installed",
  id: "",
  kind: "analogue",
  device: "",
  version: "",
  page: "",
  line: "",
  sha256: "",
};
type Result = {
  state: "blocked" | "review";
  checked_on: string;
  markdown: string;
  claims: {
    issues: { code: string; reason: string }[];
    anchors: { id: string; grade: string; page: number; line: number }[];
  }[];
};
export default function EvidencePanel({
  prefix,
  first,
}: {
  prefix: string;
  first: string;
}) {
  const [fields, set] = useState(initial),
    [result, show] = useState<Result>(),
    [error, fail] = useState(""),
    [mode, run] = useState(""),
    [sample, demo] = useState(false);
  const picker = useRef<HTMLInputElement>(null),
    notice = useRef<HTMLDivElement>(null);
  function update(patch: Partial<typeof fields>) {
    show(undefined);
    fail("");
    demo(false);
    set((old) => ({ ...old, ...patch }));
  }
  function input(
    key: keyof typeof fields,
    label: string,
    hint: string,
    options?: Record<string, string>,
  ) {
    const props = {
      value: fields[key],
      onChange: (e: { target: { value: string } }) =>
        update({ [key]: e.target.value }),
    };
    return (
      <label>
        {label}
        {options ? (
          <select {...props}>
            {Object.entries(options).map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </select>
        ) : (
          <input
            {...props}
            maxLength={key === "text" ? 600 : 64}
            inputMode={key === "page" || key === "line" ? "numeric" : "text"}
            placeholder={hint}
            autoComplete="off"
          />
        )}
      </label>
    );
  }
  async function digest(file?: File) {
    if (!file) return;
    run("正在本机计算摘要…");
    update({ sha256: "" });
    try {
      if (file.size > 64 * 1024 * 1024 || !file.size || !crypto.subtle)
        throw Error("请选择 64 MB 以内的有效原件，或手动填写摘要。");
      const bytes = new Uint8Array(
        await crypto.subtle.digest("SHA-256", await file.arrayBuffer()),
      );
      update({
        sha256: Array.from(bytes, (x) => x.toString(16).padStart(2, "0")).join(
          "",
        ),
      });
    } catch (e) {
      fail(e instanceof Error ? e.message : "无法读取原件，请手动填写摘要。");
    } finally {
      run("");
    }
  }
  async function check(example = false, download = false) {
    if (mode) return;
    run("正在核对来源与许可…");
    show(undefined);
    demo(example);
    fail("");
    try {
      const {
        equipment,
        revision,
        id,
        kind,
        device,
        version,
        page,
        line,
        sha256,
        claim,
        text,
      } = fields;
      if (
        !example &&
        (![equipment, revision, id, device, version, text].every((x) =>
          x.trim(),
        ) ||
          ![page, line].every((x) => /^[1-9]\d{0,7}$/.test(x.trim())))
      )
        throw Error(
          "请填写讲稿、目标和资料的设备号及修订、来源编号、有效页码和行号。",
        );
      const body = example
        ? await api(prefix + "evidence/sample")
        : {
            equipment: equipment.trim(),
            revision: revision.trim(),
            sources: [
              {
                id: id.trim(),
                kind,
                equipment: device.trim(),
                revision: version.trim(),
                page: Number(page),
                line: Number(line),
                sha256: sha256.trim().toLowerCase(),
              },
            ],
            claims: [
              { id: "C01", claim, text: text.trim(), refs: [id.trim()] },
            ],
          };
      const data: Result = await api(prefix + "evidence", "POST", body);
      show(data);
      if (!example && download && data.state === "review" && data.markdown) {
        const a = document.createElement("a");
        const url = URL.createObjectURL(
          new Blob([data.markdown], { type: "text/markdown;charset=utf-8" }),
        );
        a.href = url;
        a.download = "evidence-review.md";
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 5000);
      }
    } catch (e) {
      fail(e instanceof Error ? e.message : "检查未完成，请核对资料或重试。");
    } finally {
      run("");
      requestAnimationFrame(() =>
        notice.current?.scrollIntoView({ block: "nearest" }),
      );
    }
  }
  return (
    <details className="ftEvidence">
      <summary>
        <FileSearch />
        核对现场依据<small>可选</small>
        <ChevronRight />
      </summary>
      <fieldset disabled={!!mode}>
        <div className="evIntro">
          <small>
            逐句核对资料等级和展示许可。此处填写的内容仅供本次检查，切换工序前请保存复核稿。
          </small>
          <button onClick={() => check(true)}>
            <FlaskConical />
            检查同型误用示例
          </button>
        </div>
        <div className="evGrid">
          {input("equipment", "目标设备号", "如 P01")}
          {input("revision", "目标修订", "如 R2")}
          {input("claim", "讲稿要说明", "", claims)}
        </div>
        <div className="evLine">
          {input("text", "待核对的讲稿", "输入一句话，最多 600 字")}
          <button
            disabled={!first || first.length > 600 || !!fields.text}
            onClick={() => update({ text: first })}
          >
            使用材料首行
          </button>
        </div>
        <div className="evGrid">
          {input("id", "来源编号", "如 REF01")}
          {input("device", "资料设备号", "按原件填写")}
          {input("version", "资料修订", "按原件填写")}
          {input("kind", "资料类型", "", sources)}
          {input("page", "原件页码", "页")}
          {input("line", "原件行号", "行")}
        </div>
        <div className="evLine">
          {input("sha256", "原件 SHA-256", "手动填写或选择本机原件")}
          <input
            hidden
            type="file"
            ref={picker}
            aria-label="选择原件计算摘要"
            onChange={(e) => {
              digest(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
          <button onClick={() => picker.current?.click()}>
            <Binary />
            计算摘要
          </button>
        </div>
        <div className="evIntro">
          <small>在浏览器内计算，仅提交摘要及填写的信息，原件留在本机。</small>
          <button onClick={() => check()}>
            <FileSearch />
            核对这句话
          </button>
        </div>
      </fieldset>
      <div role="status" ref={notice} className="evReport">
        {mode ||
          error ||
          (result && (
            <>
              <strong>
                {result.state === "blocked" ? (
                  <ShieldAlert />
                ) : (
                  <BookOpenCheck />
                )}
                {sample
                  ? "示例 · 同型照片用作现场实装"
                  : result.state === "blocked"
                    ? "请补充依据"
                    : "记录匹配 · 待人工复核"}
              </strong>
              {result.claims[0].issues.map((i) => (
                <span key={i.code}>{i.reason}</span>
              ))}
              {result.claims[0].anchors.map((a) => (
                <span key={a.id}>
                  {a.id} · {a.grade} · 第 {a.page} 页第 {a.line} 行
                </span>
              ))}
              {!sample && result.markdown && (
                <button onClick={() => check(false, true)}>
                  <Download />
                  复查并下载复核稿
                </button>
              )}
              {sample && (
                <small>
                  本次仅核对示例，未更改你的讲稿。实际实装请核对验收记录或实物铭牌。
                </small>
              )}
            </>
          ))}
      </div>
    </details>
  );
}
