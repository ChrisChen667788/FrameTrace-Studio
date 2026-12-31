import { useId, useState, useRef, useMemo } from "react";
import {
  FileCheck2,
  UploadCloud,
  X,
  Film,
  Check,
  BookOpenText,
  ArrowRight,
  ArrowUpRight,
  HardDrive,
} from "lucide-react";

import { navigateSections } from "./Revision";
import { previewShots } from "./ShotEstimate";
import { command } from "./QuickJump";

// Schematic icons only. The uploaded drawing and parameters remain authoritative.
export function Blueprint({ kind }: { kind: string }) {
  const id = "l" + useId().replace(/:/g, "");
  const face = `url(#${id})`;
  return (
    <svg
      className="blueprint"
      viewBox="0 0 92 50"
      aria-hidden="true"
      stroke="currentColor"
      strokeWidth="1.3"
      fill="none"
      strokeLinejoin="round"
      strokeLinecap="round"
    >
      <defs>
        <linearGradient id={id} x2=".6" y2="1">
          <stop stopColor="currentColor" stopOpacity=".34" />
          <stop offset="1" stopColor="currentColor" stopOpacity=".05" />
        </linearGradient>
      </defs>
      {kind === "film" ? (
        <>
          <path d="M14 32V8h52M18 36V12h52" opacity=".6" />
          <rect x="22" y="16" width="53" height="26" rx="3" fill={face} />
          <path d="M45 23l10 6-10 6Z" fill="currentColor" />
          <path
            d="M28 20v18m41-18v18"
            strokeDasharray="2 4"
            strokeWidth="2.4"
          />
        </>
      ) : kind === "drawing" ? (
        <>
          <path d="M23 7h41l6 6v30H23z" fill={face} />
          <path d="M64 7v7h6M29 17h29m-26-3v6m23-6v6M29 38h33m-7-4v4m4-4v4" />
          <circle cx="43" cy="27" r="7" />
          <path d="M33 27h20M43 18v18" strokeDasharray="2 2" />
        </>
      ) : kind === "heat" ? (
        <>
          <rect x="22" y="13" width="49" height="25" rx="4" fill={face} />
          <path d="M11 30h66l-4-4m4 4-4 4M33 9v32m27-32v32" />
          <path d="M81 21H15l4-4m-4 4 4 4" stroke="#ffbb88" />
        </>
      ) : kind === "flange" || kind === "sleeve" ? (
        <g
          transform={
            kind === "sleeve"
              ? "translate(46 12) scale(.74 .76)"
              : "translate(46 21)"
          }
        >
          <path
            d={
              kind === "sleeve"
                ? "M-29 0v32a29 14 0 0 0 58 0V0a29 14 0 0 1-58 0"
                : "M-29 0v8a29 14 0 0 0 58 0V0a29 14 0 0 1-58 0"
            }
            fill={face}
          />
          <g transform="scale(1 .49)">
            <circle r="29" fill={face} strokeWidth="1.7" />
            <circle r={kind === "sleeve" ? 18 : 12} strokeWidth="1.7" />
            {kind === "flange" &&
              Array.from({ length: 8 }, (_, i) => (
                <circle
                  key={i}
                  cy="-21"
                  r="2.1"
                  transform={`rotate(${i * 45 + 22.5})`}
                />
              ))}
          </g>
        </g>
      ) : (
        <g transform="matrix(1 .22 -.66 .64 25 7)">
          <path d="M0 0h58v32H0z" fill={face} />
          <path d="M0 32l4 5h58V5l-4-5m0 32 4 5" />
          {kind === "panel" && <circle cx="29" cy="16" r="10" />}
          {(kind === "panel" ? [6, 52] : [6, 17.5, 29, 40.5, 52]).flatMap((x) =>
            [6, 26].map((y) => (
              <circle key={x + "-" + y} cx={x} cy={y} r="2.4" />
            )),
          )}
        </g>
      )}
    </svg>
  );
}

export function SourceFile({
  film,
  file,
  onFile,
}: {
  film: boolean;
  file?: File | null;
  onFile: (file: File | null) => void;
}) {
  const field = useRef<HTMLInputElement>(null);
  const [drag, hover] = useState(false),
    [error, warn] = useState("");
  const name = file?.name;
  const hint = useId();
  const accept = film ? ".pdf,.txt,.md" : ".svg,.json";
  function change(files: FileList | null) {
    const f = files?.[0],
      size = film ? 8000000 : 500000;
    const msg = !f
      ? ""
      : files.length !== 1
        ? "一次只能导入一个文件"
        : !accept.split(",").some((ext) => f.name.toLowerCase().endsWith(ext))
          ? "请选择 " + accept.split(",").join("、") + " 文件"
          : !f.size
            ? "文件为空，请重新选择"
            : f.size > size
              ? "文件超过 " + (film ? "8 MB" : "500 KB") + "，请缩小后重新导入"
              : "";
    if (msg || !f) field.current!.value = "";
    warn(msg);
    onFile(!msg && f ? f : null);
  }
  return (
    <div className="sourceDrop" data-drag={drag} data-error={!!error}>
      <label
        onDragOver={(e) => {
          e.preventDefault();
          hover(true);
        }}
        onDragLeave={() => hover(false)}
        onDrop={(e) => {
          e.preventDefault();
          hover(false);
          change(e.dataTransfer.files);
        }}
      >
        <input
          ref={field}
          type="file"
          name="file"
          aria-label={film ? "导入讲解原文" : "导入参数图纸"}
          aria-invalid={!!error}
          aria-describedby={hint}
          accept={accept}
          required={!film && !file}
          onChange={(e) => change(e.target.files)}
        />
        {name ? <FileCheck2 /> : <UploadCloud />}
        <span>
          <b>{name || (film ? "选择或拖入讲解资料" : "选择或拖入镜证图纸")}</b>
          <small id={hint}>
            {name
              ? film
                ? "更换文件可点击此处，移除文件可使用右侧按钮"
                : "创建后请对照原图复核尺寸"
              : film
                ? "TXT、Markdown 或文字 PDF（最多 20 页） · 8 MB 以内"
                : "镜证导出的 SVG 或尺寸 JSON · 500 KB 以内"}
          </small>
        </span>
      </label>
      {(name || error) && (
        <button
          type="button"
          aria-label="移除导入文件"
          onClick={() => {
            change(null);
            field.current?.focus();
          }}
        >
          <X />
        </button>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

const templates = [
  ["film", "资料成片", "将原文拆成可编辑的分镜"],
  ["flange", "连接法兰", "分度圆与等距孔"],
  ["panel", "仪器面板", "中心开孔与四角孔"],
  ["sleeve", "机械轴套", "同心内孔与外径"],
  ["rail", "多孔仪表板", "双列孔与节距"],
  ["drawing", "参数图纸", "还原已有工程尺寸"],
  ["heat", "换热算例", "四镜联动教学"],
] as const;

const sampleText = [
  "先从正面看连接法兰，找到八个均匀分布的安装孔。",
  "把第一个孔设为基准，再选正对面的第五个孔。",
  "在这件样品上，两孔的中心距等于分度圆直径，都是一百零八毫米。",
].join("\n");

export function NewForm({
  create,
  busy,
}: {
  create: (form: FormData) => void;
  busy: boolean;
}) {
  const [template, choose] = useState<(typeof templates)[number]>(templates[0]);
  const [k, label, detail] = template;
  const [source, changeSource] = useState("");
  const [inputs, setInputs] = useState<Record<string, File | null>>({});
  const [choice, selectSource] = useState("");
  const [name, rename] = useState("");
  const field = useRef<HTMLTextAreaElement>(null);
  const film = k === "film";
  const file = inputs[k];
  const defaultTitle =
    (
      {
        film: "技术讲解",
        drawing: "导入零件",
        heat: "逆流换热原理",
        panel: "仪器安装面板",
      } as Record<string, string>
    )[k] ?? label;
  const multiple = film && !!file && !!source.trim();
  const cuts = useMemo(() => previewShots(source), [source]);
  const shots = cuts.length;
  const useText = film && (!file || (multiple && choice === "text"));
  const invalid = useText && (!shots || shots > 24);
  const ambiguous = multiple && !choice;
  const disabled = busy || invalid || ambiguous || (k === "drawing" && !file);
  function locate(start: number, end: number) {
    const area = field.current;
    if (!area) return;
    area.focus();
    area.setSelectionRange(start, end);
    area.scrollIntoView({ block: "nearest" });
  }
  return (
    <form
      className="startProject"
      onKeyDown={(e) => {
        if (
          !e.nativeEvent.isComposing &&
          (e.metaKey || e.ctrlKey) &&
          e.key === "Enter"
        ) {
          e.preventDefault();
          if (!disabled && !e.repeat) e.currentTarget.requestSubmit();
        }
      }}
      onSubmit={(e) => {
        e.preventDefault();
        if (e.currentTarget.querySelector(".sourceDrop[data-error=true]")) {
          e.currentTarget
            .querySelector<HTMLInputElement>("input[type=file]")
            ?.focus();
          return;
        }
        if (disabled) return;
        // Only submit the selected source, even after switching templates.
        const data = new FormData();
        data.set("kind", k);
        data.set("title", name);
        if (useText) data.set("text", source);
        else if (file) data.set("file", file);
        create(data);
      }}
    >
      <div
        className="choose templates"
        onKeyDown={navigateSections}
        role="group"
        aria-label="项目模板"
      >
        {templates.map((item) => {
          const [key, n, hint] = item;
          return (
            <button
              key={key}
              type="button"
              aria-label={n}
              aria-pressed={key === k}
              onClick={() => choose(item)}
            >
              <Blueprint kind={key} />
              <span>
                <span>{n}</span>
                <small aria-hidden="true">{hint}</small>
              </span>
              {k === key && <Check aria-hidden="true" />}
            </button>
          );
        })}
      </div>
      <div className="entryFields">
        <label>
          <span className="startLabel">
            项目名称<small aria-hidden="true">{name.length} / 18</small>
          </span>
          <input
            name="title"
            aria-label="项目名称"
            value={name}
            onChange={(e) => rename(e.target.value)}
            maxLength={18}
            placeholder={"留空使用「" + defaultTitle + "」"}
          />
        </label>
        {film && (
          <>
            <div className="startLabel">
              <label htmlFor="entryScript">讲解原文</label>
              {!source && !file && (
                <button
                  type="button"
                  className="entryExample"
                  onClick={() => {
                    changeSource(sampleText);
                    field.current?.focus();
                  }}
                >
                  <BookOpenText />
                  填入法兰示例
                </button>
              )}
              <small
                id="shotEstimate"
                aria-live="polite"
                data-warn={shots > 24 && useText}
              >
                {shots > 24
                  ? "超过 24 镜，请按章节拆分"
                  : shots
                    ? "预计 " + shots + " / 24 镜"
                    : "最多 24 镜"}
              </small>
            </div>
            <textarea
              id="entryScript"
              ref={field}
              aria-label="讲解原文"
              aria-describedby="shotEstimate"
              aria-invalid={
                useText && !!source.trim() && (!shots || shots > 24)
              }
              name="text"
              value={source}
              onChange={(e) => {
                if (!e.target.value.trim()) selectSource("");
                changeSource(e.target.value);
              }}
              rows={4}
              placeholder="粘贴讲解稿或在下方导入文件。换行、句号、问号和感叹号会拆分镜头。"
            />
          </>
        )}
        {film || k === "drawing" ? (
          <SourceFile
            key={k}
            film={film}
            file={file}
            onFile={(value) => {
              setInputs((old) => ({ ...old, [k]: value }));
              if (film) selectSource("");
            }}
          />
        ) : (
          <div className="entrySample">
            <Blueprint kind={k} />
            <strong>{detail}</strong>
            <p>
              {k === "heat"
                ? "打开逆流换热示例，调整冷侧热容流率，对照温升和出口温度的变化。"
                : "从示例尺寸开始，在工业工程中按原图修改毫米数值。当前模板仅支持直通孔。"}
            </p>
          </div>
        )}
        {multiple && (
          <fieldset className="sourcePick">
            <legend>检测到两份资料，请选择本次使用的来源</legend>
            {["text", "file"].map((key) => (
              <label key={key}>
                <input
                  type="radio"
                  name="sourceChoice"
                  value={key}
                  checked={choice === key}
                  onChange={() => selectSource(key)}
                />
                {key === "text" ? "讲解原文" : "导入文件"}
              </label>
            ))}
          </fieldset>
        )}
        {k === "drawing" && (
          <div className="entryHint">
            <Blueprint kind="drawing" />
            <div>
              <strong>从镜证工程恢复零件参数</strong>
              <p>
                仅支持镜证导出的参数文件。若只有普通图纸或扫描件，请先选择零件模板，再根据原图填入尺寸。
              </p>
            </div>
          </div>
        )}
        {film && !ambiguous && (!useText || !source.trim()) && (
          <div className="entryHint">
            <Film />
            <div>
              <strong>{file ? "创建时解析文件" : "先分镜，再制作"}</strong>
              <p>
                {file
                  ? "在本机读取文本并保留原文行号。请将扫描件转写为文字稿后导入。"
                  : "粘贴后即可预览每一镜并定位原文。创建后，画面文案与旁白都可单独修改。"}
              </p>
            </div>
          </div>
        )}
        {useText && !!source.trim() && !shots && (
          <p role="alert">未读到文字，请补充原文。</p>
        )}
        {useText && shots > 0 && (
          <div className="entryPreview">
            <div>
              <Film /> 分镜预览 <small>选择镜头可定位原文</small>
            </div>
            {shots > 24 && (
              <button
                type="button"
                className="entryLimit"
                onClick={() => locate(cuts[24].start, cuts[24].end)}
              >
                第 25 镜从第 {cuts[24].line} 行开始 <ArrowUpRight />
              </button>
            )}
            <ol aria-label="分镜预览">
              {cuts.slice(0, 24).map((cut, n) => (
                <li key={n}>
                  <button
                    type="button"
                    onClick={() => locate(cut.start, cut.end)}
                    title={cut.quote}
                  >
                    <b>S{String(n + 1).padStart(2, "0")}</b>
                    <span>{cut.quote}</span>
                    <small>行 {cut.line}</small>
                  </button>
                </li>
              ))}
            </ol>
          </div>
        )}
      </div>
      <div className="entryConfirm">
        <span>
          <HardDrive />{" "}
          {film
            ? useText
              ? source.trim()
                ? "原文分镜"
                : "资料成片"
              : ambiguous
                ? "请选择资料"
                : "文件分镜"
            : label}{" "}
          <i /> 本机创建
        </span>
        <button
          className="primary"
          aria-keyshortcuts="Meta+Enter Control+Enter"
          disabled={disabled}
        >
          {busy ? "正在创建…" : "创建项目"}{" "}
          <kbd aria-hidden="true">{command} ↵</kbd>
          <ArrowRight />
        </button>
      </div>
    </form>
  );
}
