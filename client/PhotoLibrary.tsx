import { useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  CircleAlert,
  CircleCheck,
  FileQuestion,
  FolderOpen,
  ImageOff,
  Images,
  Layers3,
  RefreshCw,
  Search,
  ImagePlus,
  ArrowDownToLine,
} from "lucide-react";
import { api } from "./model";
import "./photoLibrary.css";

type Props = {
  prefix: string;
  onUse: (id: string, original: string, width: number, height: number) => void;
};
type Kind = "original" | "concept";
type Overview = {
  originals: number;
  concepts: number;
  identifiers: number;
  recent: { id: string; kind: Kind; sha256: string }[];
};
type Match = {
  id: string;
  state: "matched" | "missing" | "conflict" | "concept";
  sha256: string;
  aliases: string[];
  choices: string[];
  concepts?: string[];
  quarantined: number;
};
type Picture = {
  preview: string;
  width: number;
  height: number;
  kind: Kind;
  sha256: string;
};

const states = {
  matched: ["唯一原件", CircleCheck],
  missing: ["缺件", FileQuestion],
  conflict: ["同号异图", CircleAlert],
  concept: ["仅概念图", ImageOff],
} as const;

function read(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(Error("无法读取 " + file.name));
    reader.onload = () => resolve(String(reader.result));
    reader.readAsDataURL(file);
  });
}
function identifier(file: File) {
  const id = file.name
    .replace(/\.[^.]*$/, "")
    .normalize("NFKC")
    .trim();
  if (
    !id ||
    Array.from(id).length > 64 ||
    /[/\\]/.test(id) ||
    id.includes("..")
  )
    throw Error("请为文件使用 1 至 64 字的编号，去掉路径和连续句点。");
  if (
    !/^image\/(jpeg|png|webp)$/.test(file.type) ||
    !file.size ||
    file.size > 6 * 1024 ** 2
  )
    throw Error(
      file.name + " 需要是有效的 PNG、JPEG 或 WebP，且不超过 6 MiB。",
    );
  return id;
}

export default function PhotoLibrary(props: Props) {
  return <Library key={props.prefix} {...props} />;
}

function Library({ prefix, onUse }: Props) {
  const endpoint = prefix + "photos";
  const [overview, setOverview] = useState<Overview>();
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<Match[]>([]);
  const [group, setGroup] = useState("最近导入");
  const [selected, select] = useState<Match>();
  const [image, show] = useState<Picture>();
  const [progress, setProgress] = useState("");
  const [info, tell] = useState("");
  const [error, warn] = useState("");
  const current = useRef(true);
  const detail = useRef<HTMLDivElement>(null);

  useEffect(() => {
    current.current = true;
    return () => {
      current.current = false;
    };
  }, []);

  async function work(message: string, action: () => Promise<void>) {
    if (progress) return;
    setProgress(message);
    warn("");
    tell("");
    try {
      await action();
    } catch (e) {
      warn(e instanceof Error ? e.message : "操作失败，请刷新照片库。");
    } finally {
      setProgress("");
    }
  }

  async function lookup(wanted: string[]): Promise<Match[]> {
    if (!wanted.length) return [];
    wanted = [
      ...new Set(wanted.map((id) => id.normalize("NFKC").trim().toLowerCase())),
    ];
    if (wanted.length > 500) throw Error("一次最多查询 500 个编号。");
    return (await api(endpoint + "/lookup", "POST", { wanted })).items;
  }

  async function preview(item: Match, sha256: string) {
    show(undefined);
    const data: Picture = await api(endpoint + "/preview", "POST", {
      id: item.id,
      sha256,
    });
    show({ ...data, sha256 });
  }

  async function inspect(item: Match) {
    select(item);
    show(undefined);
    const choices = item.concepts ?? [];
    if (item.state === "matched" && item.sha256)
      await preview(item, item.sha256);
    else if (item.state === "concept" && choices.length === 1)
      await preview(item, choices[0]);
  }

  async function list(wanted: string[], title: string) {
    show(undefined);
    select(undefined);
    setRows([]);
    setGroup(title);
    const items = await lookup(wanted);
    setRows(items);
    if (items.length === 1 && title !== "最近导入") await inspect(items[0]);
  }

  async function reload() {
    setQuery("");
    select(undefined);
    show(undefined);
    const summary: Overview = await api(endpoint);
    setOverview(summary);
    await list([...new Set(summary.recent.map((row) => row.id))], "最近导入");
  }

  function find() {
    const ids = [
      ...new Set(
        query
          .split(/[,，、\n]+/)
          .map((id) => id.trim())
          .filter(Boolean),
      ),
    ];
    return work("正在查找…", () =>
      ids.length ? list(ids, "查询结果") : reload(),
    );
  }

  function importFiles(files: File[], kind: Kind) {
    if (!files.length) return;
    return work("正在导入本机照片…", async () => {
      if (
        files.length > 100 ||
        files.reduce((n, f) => n + f.size, 0) > 28 * 1024 ** 2
      )
        throw Error("每批最多 100 张，合计不超过 28 MiB，请分批导入。");
      const ids = files.map(identifier);
      const photos = await Promise.all(
        files.map(async (file, i) => ({
          id: ids[i],
          kind,
          image: await read(file),
        })),
      );
      if (!current.current) return;
      show(undefined);
      select(undefined);
      const summary = await api(endpoint + "/import", "POST", { photos });
      tell(`已新增 ${summary.added} 项，重复 ${summary.deduplicated} 项。`);
      setOverview(summary);
      setQuery("");
      await list([...new Set(ids)], "本次导入");
    });
  }

  function usePhoto(item: Match, pic: Picture) {
    return work("核对编号与原件…", async () => {
      if (
        pic.kind !== "original" ||
        item.state !== "matched" ||
        pic.sha256 !== item.sha256
      )
        return;
      try {
        const result = await api(endpoint + "/original", "POST", {
          id: item.id,
          sha256: pic.sha256,
        });
        if (!current.current) return;
        if (
          result.kind !== "original" ||
          result.sha256 !== pic.sha256 ||
          result.width !== pic.width ||
          result.height !== pic.height
        )
          throw Error("原件与预览不符，请重新查询。");
        onUse(item.id, result.original, result.width, result.height);
        tell("原件已取回，请核对参考图。");
      } catch (e) {
        show(undefined);
        throw e;
      }
    });
  }

  const available =
    image?.kind === "original" &&
    selected?.state === "matched" &&
    !!selected.sha256 &&
    selected.sha256 === image.sha256;

  return (
    <details
      className="ftLibrary"
      onToggle={(e) => {
        if (e.currentTarget.open && !overview)
          void work("正在读取照片库…", reload);
      }}
    >
      <summary>
        <Images />
        照片库
        <small>
          {overview
            ? `${overview.originals} 原件 · ${overview.concepts} 概念图`
            : "按编号查找参考图"}
        </small>
        <ChevronDown />
      </summary>
      <fieldset disabled={!!progress} aria-busy={!!progress}>
        <div className="photoHead">
          <div className="photoSearch">
            <input
              aria-label="照片编号"
              placeholder="编号，多个用逗号分隔"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  void find();
                }
              }}
            />
            <button type="button" onClick={find}>
              <Search />
              查询
            </button>
            <button
              type="button"
              className="ftIconOnly"
              aria-label="刷新最近导入"
              title="刷新最近导入"
              onClick={() => work("正在刷新…", reload)}
            >
              <RefreshCw />
            </button>
          </div>
          <div className="photoImport">
            {(["original", "concept"] as const).map((kind) => (
              <label className="photoChoose" key={kind}>
                {kind === "original" ? (
                  <>
                    <ImagePlus />
                    导入原件
                  </>
                ) : (
                  <>
                    <Layers3 />
                    导入概念图
                  </>
                )}
                <input
                  type="file"
                  multiple
                  accept="image/png,image/jpeg,image/webp"
                  onChange={(e) => {
                    const files = Array.from(e.target.files ?? []);
                    e.target.value = "";
                    void importFiles(files, kind);
                  }}
                />
              </label>
            ))}
          </div>
        </div>
        <small>
          以文件名去掉扩展名为编号，忽略大小写。PNG、JPEG、WebP 单张 ≤ 6
          MiB，每批 ≤ 100 张、28 MiB。概念图隔离保存。
        </small>
        <div className="photoStatus" role="status">
          {progress || info}
        </div>
        {error && (
          <small className="ftFlag" role="alert">
            {error}
          </small>
        )}
        {rows.length > 0 ? (
          <div className="photoGrid">
            <div className="photoList" role="group" aria-label={group}>
              <small>
                {group} · {rows.length} 个编号
              </small>
              {rows.map((item) => {
                const [label, Icon] = states[item.state];
                return (
                  <button
                    type="button"
                    key={item.id}
                    aria-pressed={selected === item}
                    data-state={item.state}
                    onClick={() =>
                      work("正在核对…", async () => {
                        await inspect(item);
                        if (
                          current.current &&
                          detail.current &&
                          detail.current.getBoundingClientRect().top >
                            window.innerHeight * 0.7
                        )
                          detail.current.focus();
                      })
                    }
                  >
                    <Icon />
                    <bdi>{item.id}</bdi>
                    <span>{label}</span>
                  </button>
                );
              })}
            </div>
            <div className="photoDetail" ref={detail} tabIndex={-1}>
              {!selected ? (
                <small>
                  <FolderOpen />
                  选择编号，核对原件与别名。
                </small>
              ) : (
                <>
                  <div className="photoName">
                    <bdi>{selected.id}</bdi>
                    <span>{states[selected.state][0]}</span>
                  </div>
                  {selected.state === "missing" && (
                    <small>未找到该编号，请核对文件名或导入原件。</small>
                  )}
                  {selected.state === "conflict" && (
                    <small className="ftFlag">
                      此编号有 {selected.choices.length}{" "}
                      张不同原件。请逐张查看，核实后以唯一编号导入。当前编号无法用作参考图。
                    </small>
                  )}
                  {selected.aliases.length > 0 && (
                    <small>同图别名 · {selected.aliases.join("、")}</small>
                  )}
                  {selected.quarantined > 0 && (
                    <small>
                      隔离 {selected.quarantined}{" "}
                      张概念图，仅供查看，不可作为现场原件。
                    </small>
                  )}
                  {(
                    [
                      [
                        "原件",
                        selected.state === "conflict" || selected.quarantined
                          ? selected.choices
                          : [],
                      ],
                      ["概念图", selected.concepts ?? []],
                    ] as const
                  ).map(
                    ([label, hashes]) =>
                      hashes.length > 0 && (
                        <div className="photoChoices" key={label}>
                          {hashes.map((sha) => (
                            <button
                              type="button"
                              key={sha}
                              title={sha}
                              aria-pressed={image?.sha256 === sha}
                              onClick={() =>
                                work("正在读取预览…", () =>
                                  preview(selected, sha),
                                )
                              }
                            >
                              {label} · {sha.slice(0, 10)}
                            </button>
                          ))}
                        </div>
                      ),
                  )}
                  {image && (
                    <>
                      <img
                        className="photoPreview"
                        alt={
                          (image.kind === "original" ? "原件" : "概念图") +
                          " · " +
                          selected.id
                        }
                        src={image.preview}
                      />
                      <small>
                        {image.kind === "original" ? "原件" : "概念图"} ·{" "}
                        {image.width} × {image.height} px
                      </small>
                      <code>SHA-256 {image.sha256}</code>
                      {available && (
                        <button
                          type="button"
                          className="photoUse"
                          onClick={() => usePhoto(selected, image)}
                        >
                          <ArrowDownToLine />
                          用作参考图
                        </button>
                      )}
                    </>
                  )}
                </>
              )}
            </div>
          </div>
        ) : (
          !progress &&
          !error && (
            <small className="photoEmpty">
              <Images />
              导入原件后可按编号核对。只有唯一原件能填入参考图，不会自动发送给模型。
            </small>
          )
        )}
      </fieldset>
    </details>
  );
}
