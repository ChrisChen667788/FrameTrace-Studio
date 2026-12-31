import { useMemo, useState } from "react";
import {
  Plus,
  Minus,
  Upload,
  Braces,
  Table2,
  FileAudio,
  FileImage,
  Check,
} from "lucide-react";
import {
  formatValue,
  gridRows,
  wavField,
  type Inputs,
  type LabField,
} from "./LabModel";

function cell(value: unknown) {
  return typeof value === "boolean" ? (value ? "是" : "否") : String(value);
}
export function Grid({
  rows,
  keys,
  edit,
}: {
  rows: Inputs[];
  keys: string[];
  edit?: (s: string) => void;
}) {
  const change = (i: number, k: string, v: unknown) =>
    edit?.(formatValue(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r))));
  return (
    <div
      className="labGrid"
      tabIndex={0}
      aria-label={edit ? "可编辑明细" : "结果明细"}
    >
      <table>
        <thead>
          <tr>
            <th scope="col">行</th>
            {keys.map((k) => (
              <th scope="col" key={k}>
                {k}
              </th>
            ))}
            {edit && <th scope="col">操作</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <th scope="row">{i + 1}</th>
              {keys.map((k) => {
                const val = r[k],
                  name = "第 " + (i + 1) + " 行 " + k;
                return (
                  <td key={k}>
                    {!edit ? (
                      cell(val)
                    ) : typeof val === "boolean" ? (
                      <input
                        type="checkbox"
                        aria-label={name}
                        checked={val}
                        onChange={(e) => change(i, k, e.target.checked)}
                      />
                    ) : (
                      <input
                        aria-label={name}
                        type={typeof val === "number" ? "number" : "text"}
                        required={typeof val === "number"}
                        step="any"
                        defaultValue={String(val)}
                        key={String(val)}
                        onBlur={(e) => {
                          const text = e.target.value;
                          if (
                            typeof val === "number" &&
                            (!text.trim() || !Number.isFinite(Number(text)))
                          ) {
                            e.target.setAttribute("aria-invalid", "true");
                            return;
                          }
                          e.target.removeAttribute("aria-invalid");
                          if (text !== String(val))
                            change(
                              i,
                              k,
                              typeof val === "number" ? Number(text) : text,
                            );
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                            e.preventDefault();
                            e.currentTarget.blur();
                          }
                        }}
                      />
                    )}
                  </td>
                );
              })}
              {edit && (
                <td>
                  <button
                    type="button"
                    aria-label={"删除第 " + (i + 1) + " 行"}
                    disabled={rows.length === 1}
                    onClick={() =>
                      edit(formatValue(rows.filter((_, j) => j !== i)))
                    }
                  >
                    <Minus />
                  </button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {edit && (
        <button
          disabled={rows.length >= 80}
          type="button"
          onClick={() =>
            edit(formatValue([...rows, { ...rows[rows.length - 1] }]))
          }
        >
          <Plus />
          复制末行
        </button>
      )}
    </div>
  );
}

export function Field({
  field,
  text,
  set,
  fail,
}: {
  field: LabField;
  text: string;
  set: (s: string) => void;
  fail: (s: string) => void;
}) {
  const [raw, showRaw] = useState(false);
  const [loading, load] = useState(false);
  const complex = typeof field.example === "object";
  const grid = useMemo(
    () => (complex ? gridRows(text) : undefined),
    [complex, text],
  );
  const id = "ft-lab-" + field.key;
  const audio = wavField(field.key) && typeof field.example === "string";
  const image =
    /^png(_[ab])?$/.test(field.key) && typeof field.example === "string";
  return (
    <div className="labField">
      <div>
        <label htmlFor={grid && !raw ? undefined : id}>{field.label}</label>
        <code>{field.key}</code>
        {grid && (
          <button type="button" onClick={() => showRaw(!raw)}>
            {raw ? <Table2 /> : <Braces />}
            {raw ? "表格" : "JSON"}
          </button>
        )}
      </div>
      {grid && !raw ? (
        <Grid keys={grid.keys} rows={grid.list} edit={set} />
      ) : audio || image ? (
        <div className="labWav">
          <label className="labButton">
            {image ? <FileImage /> : <FileAudio />}
            {loading ? "正在读入…" : image ? "载入 PNG" : "载入 WAV"}
            <input
              type="file"
              id={id}
              disabled={loading}
              accept={image ? "image/png,.png" : "audio/wav,.wav"}
              onChange={async (e) => {
                const file = e.currentTarget.files?.[0];
                e.currentTarget.value = "";
                if (!file) return;
                if (file.size > 1_572_864) {
                  fail(
                    image
                      ? "PNG 超过 1.5 MiB，请裁剪后重试"
                      : "WAV 超过 1.5 MiB，请截取需要核对的一小段",
                  );
                  return;
                }
                load(true);
                try {
                  const bytes = new Uint8Array(await file.arrayBuffer());
                  let b = "";
                  if (image) {
                    if (
                      [137, 80, 78, 71, 13, 10, 26, 10].some(
                        (n, i) => bytes[i] !== n,
                      )
                    )
                      throw Error("请提供标准 PNG 文件");
                  } else if (
                    String.fromCharCode(...bytes.slice(0, 4)) !== "RIFF" ||
                    String.fromCharCode(...bytes.slice(8, 12)) !== "WAVE"
                  )
                    throw Error("请提供标准 WAV 文件");
                  for (let i = 0; i < bytes.length; i += 8192)
                    b += String.fromCharCode(...bytes.subarray(i, i + 8192));
                  set(btoa(b));
                } catch (e) {
                  fail((e as Error).message);
                } finally {
                  load(false);
                }
              }}
            />
          </label>
          <small>
            {text ? (
              <>
                <Check />
                {size(Math.floor((text.length * 3) / 4))}
              </>
            ) : (
              "请导入片段"
            )}
          </small>
        </div>
      ) : typeof field.example === "boolean" ? (
        <select id={id} value={text} onChange={(e) => set(e.target.value)}>
          <option value="true">是</option>
          <option value="false">否</option>
        </select>
      ) : complex ||
        String(field.example).length > 64 ||
        text.includes("\n") ? (
        <textarea
          rows={Math.min(11, Math.max(3, text.split("\n").length))}
          className={complex ? "labCode" : ""}
          id={id}
          spellCheck={false}
          value={text}
          onChange={(e) => set(e.target.value)}
        />
      ) : (
        <input
          id={id}
          type={typeof field.example === "number" ? "number" : "text"}
          step="any"
          value={text}
          onChange={(e) => set(e.target.value)}
        />
      )}
    </div>
  );
}

export function size(n: number) {
  return n < 1024
    ? n + " B"
    : n < 1048576
      ? (n / 1024).toFixed(1) + " KiB"
      : (n / 1048576).toFixed(1) + " MiB";
}
export function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
export function Results({ data }: { data: Inputs }) {
  return (
    <div className="labData">
      {Object.entries(data).map(([key, val]) => {
        const text = formatValue(val),
          table = typeof val === "object" ? gridRows(text) : undefined;
        return (
          <div key={key}>
            <span>{key}</span>
            {table ? (
              <Grid keys={table.keys} rows={table.list} />
            ) : typeof val === "object" || text.length > 150 ? (
              <details>
                <summary>
                  展开详情 ·{" "}
                  {Array.isArray(val) ? val.length + " 项" : size(text.length)}
                </summary>
                <pre>
                  {text.length < 30000
                    ? text
                    : text.slice(0, 30000) + "\n请下载完整报告查看剩余数据"}
                </pre>
              </details>
            ) : (
              <b>{cell(val)}</b>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function UploadInput({
  load,
  fail,
}: {
  load: (text: string) => void;
  fail: (msg: string) => void;
}) {
  return (
    <label className="labButton">
      <Upload />
      载入输入
      <input
        type="file"
        accept="application/json,.json"
        onChange={async (e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (!file) return;
          try {
            if (file.size > 2 * 1024 ** 2) throw Error("文件超过 2 MiB");
            load(await file.text());
          } catch (e) {
            fail((e as Error).message);
          }
        }}
      />
    </label>
  );
}
