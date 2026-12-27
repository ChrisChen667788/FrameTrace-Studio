import { useState, useRef } from "react";
import {
  FolderInput,
  LoaderCircle,
  CircleCheck,
  CircleAlert,
} from "lucide-react";
// Plain ZIP (UTF-8, stored, no execution, no remote requests).
const table = Array.from({ length: 256 }, (_, x) => {
  for (let i = 0; i < 8; i++) x = (x >>> 1) ^ (x & 1 ? 0xedb88320 : 0);
  return x;
});
function zipFields(...fields: number[]) {
  const out = new Uint8Array(
    fields.reduce((n, k, i) => (i % 2 ? n : n + k), 0),
  );
  let at = 0;
  for (let i = 0; i < fields.length; i += 2)
    for (let j = 0; j < fields[i]; j++)
      out[at++] = (fields[i + 1] >>> (8 * j)) & 255;
  return out;
}
async function pack(pairs: [string, File][]) {
  if (
    !pairs.length ||
    pairs.length > 256 ||
    pairs.reduce((s, [_, f]) => s + f.size, 0) > 40 * 1024 ** 2
  )
    throw Error("目录最多 256 件，总计不超过 40 MiB");
  const parts: BlobPart[] = [],
    records: BlobPart[] = [];
  let offset = 0,
    length = 0;
  for (const [relative, f] of pairs) {
    const name = new TextEncoder().encode(relative.normalize("NFC"));
    if (
      relative.startsWith("/") ||
      relative.split("/").some((s) => s === "..") ||
      name.length > 1024
    )
      throw Error("路径无效");
    let crc = 0xffffffff;
    const bytes = new Uint8Array(await f.arrayBuffer());
    for (const b of bytes) crc = (crc >>> 8) ^ table[(crc ^ b) & 255];
    const info = [
      2,
      20,
      2,
      2048,
      2,
      0,
      2,
      0,
      2,
      33,
      4,
      crc ^ 0xffffffff,
      4,
      f.size,
      4,
      f.size,
      2,
      name.length,
      2,
      0,
    ];
    const h = zipFields(4, 0x04034b50, ...info);
    const d = zipFields(
      4,
      0x02014b50,
      2,
      20,
      ...info,
      2,
      0,
      2,
      0,
      2,
      0,
      4,
      0,
      4,
      offset,
    );
    parts.push(h, name, bytes);
    records.push(d, name);
    length += d.length + name.length;
    offset += h.length + name.length + f.size;
  }
  const footer = zipFields(
    4,
    0x06054b50,
    2,
    0,
    2,
    0,
    2,
    pairs.length,
    2,
    pairs.length,
    4,
    length,
    4,
    offset,
    2,
    0,
  );
  const output = new File([...parts, ...records, footer], "inbox.zip", {
    type: "application/zip",
  });
  if (output.size > 40 * 1024 ** 2)
    throw Error("含目录信息超过 40 MiB，请拆分");
  return output;
}
type Pair = [string, File];
async function walk(entry: FileSystemEntry, items: Pair[]) {
  if (entry.name === ".DS_Store") return;
  if (entry.isFile) {
    const f = await new Promise<File>((yes, no) =>
      (entry as FileSystemFileEntry).file(yes, no),
    );
    items.push([entry.fullPath.slice(1), f]);
    if (items.length > 256) throw Error("超过 256 项，请拆分");
  } else if (entry.isDirectory) {
    const r = (entry as FileSystemDirectoryEntry).createReader();
    for (;;) {
      const page = await new Promise<FileSystemEntry[]>((yes, no) =>
        r.readEntries(yes, no),
      );
      if (!page.length) break;
      for (const child of page) await walk(child, items);
    }
  }
}
export default function Folder8({
  onFile,
}: {
  onFile: (f: File | null) => void;
}) {
  const [note, say] = useState(
      "拖入文件夹或多份文件 · 最多 256 件、40 MiB，仅在本机打包",
    ),
    [busy, wait] = useState(false),
    [dragging, hover] = useState(false),
    [status, mark] = useState<"idle" | "success" | "error">("idle");
  const input = useRef<HTMLInputElement>(null);
  async function read(source: () => Promise<Pair[]>) {
    if (busy) return;
    wait(true);
    mark("idle");
    onFile(null);
    say("正在清点文件…");
    try {
      const a = await source();
      const file = await pack(a);
      onFile(file);
      mark("success");
      say(
        "已装入 " +
          a.length +
          " 件 · " +
          (file.size < 1024 ** 2
            ? Math.ceil(file.size / 1024) + " KiB"
            : (file.size / 1024 ** 2).toFixed(2) + " MiB") +
          "，请核对后执行",
      );
    } catch (e: any) {
      mark("error");
      say(e.message || "请检查本机文件是否可读");
    } finally {
      wait(false);
    }
  }
  return (
    <div
      className="ftDrop"
      data-dragging={dragging}
      data-status={status}
      onDragOver={(e) => {
        e.preventDefault();
        if (
          busy ||
          input.current?.matches(":disabled") ||
          !e.dataTransfer.types.includes("Files")
        )
          return;
        e.dataTransfer.dropEffect = "copy";
        hover(true);
      }}
      onDragLeave={(e) => {
        if (
          !(e.relatedTarget instanceof Node) ||
          !e.currentTarget.contains(e.relatedTarget)
        )
          hover(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        hover(false);
        if (
          busy ||
          input.current?.matches(":disabled") ||
          !e.dataTransfer.types.includes("Files")
        )
          return;
        const entries = Array.from(e.dataTransfer.items)
          .map((x) => x.webkitGetAsEntry?.())
          .filter((x): x is FileSystemEntry => !!x);
        const files = Array.from(e.dataTransfer.files).filter(
          (x) => x.name !== ".DS_Store",
        );
        read(async () => {
          if (!entries.length)
            return files.map(
              (f) => [f.webkitRelativePath || f.name, f] as Pair,
            );
          const items: Pair[] = [];
          for (const entry of entries) await walk(entry, items);
          return items;
        });
      }}
    >
      <input
        type="file"
        multiple
        hidden
        ref={(el) => {
          input.current = el;
          el?.setAttribute("webkitdirectory", "");
        }}
        aria-label="选择本机目录"
        onChange={(e) => {
          const a = Array.from(e.target.files || []).filter(
            (x) => x.name !== ".DS_Store",
          );
          if (a.length)
            read(async () => a.map((x) => [x.webkitRelativePath || x.name, x]));
          e.target.value = "";
        }}
      />
      <button
        type="button"
        disabled={busy}
        onClick={() => input.current?.click()}
      >
        {busy ? <LoaderCircle className="spin" /> : <FolderInput />}
        选择文件夹
      </button>
      <small role={status === "error" ? "alert" : "status"}>
        {!dragging &&
          (status === "error" ? (
            <CircleAlert />
          ) : status === "success" ? (
            <CircleCheck />
          ) : null)}
        {dragging ? "松开鼠标，在本机打包" : note}
      </small>
    </div>
  );
}
