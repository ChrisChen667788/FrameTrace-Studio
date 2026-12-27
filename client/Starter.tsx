import { useId, useState, useRef } from "react";
import { FileCheck2, UploadCloud, X } from "lucide-react";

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
  onFile,
}: {
  film: boolean;
  onFile: (valid: boolean) => void;
}) {
  const field = useRef<HTMLInputElement>(null);
  const [drag, hover] = useState(false),
    [error, warn] = useState(""),
    [name, set] = useState("");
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
    const input = field.current!;
    if (msg || !f) input.value = "";
    else if (files !== input.files) input.files = files;
    set(!msg && f ? f.name : "");
    warn(msg);
    onFile(!!f && !msg);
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
          required={!film}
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
