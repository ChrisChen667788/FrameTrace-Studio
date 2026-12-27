import type { Cut } from "./Timeline8";
import IssueContext from "./IssueContext";
import { useEffect, useState } from "react";
import { ScanEye, Bookmark, Download } from "lucide-react";
import { api } from "./model";

type Mark = {
  frame: number;
  reason: string;
  note?: string;
  severity?: string;
  owner?: string;
};
type Props = {
  cuts: Cut[];
  source?: string;
  path: string;
  job: any;
  off: boolean;
  position: () => number;
  seek: (frame: number) => void;
};
export default function ReviewDeck({
  path,
  job,
  off,
  position,
  seek,
  cuts,
  source,
}: Props) {
  const [issue, jump] = useState<number>();
  const [qa, setQA] = useState<any>(),
    [issues, setIssues] = useState<any>(),
    [busy, setBusy] = useState<"scan" | "mark" | "proxy" | "">(""),
    [error, fail] = useState("");
  const [note, setNote] = useState(""),
    [severity, setSeverity] = useState("需修"),
    [owner, setOwner] = useState("导演"),
    [proxy, setProxy] = useState("");
  const [marks, add] = useState<Mark[]>([]);
  const hash = job.result.data.sha256;
  const load = (id: string) => api(path + "runs/" + id);
  const latest = (op: string) =>
    api(path + "history?op=" + op).then((xs) => xs[0] && load(xs[0].rid));
  const submit = async (op: string, d: object) =>
    load((await api(path + "run/" + op, "POST", d)).rid);
  useEffect(() => {
    let ok = true;
    Promise.all([latest("n065"), latest("n066")])
      .then(([a, b]) => {
        if (
          ok &&
          a?.result.data.sha256 === hash &&
          a?.result.data.mode === "曲线合成"
        ) {
          setQA(a);
          if (b?.result.data.master === hash) {
            setIssues(b);
            add(b.inputs.marks || []);
          }
        }
      })
      .catch((e) => {
        if (ok) fail(e.message);
      });
    return () => {
      ok = false;
    };
  }, [path, hash]);
  const run = async (mode: "scan" | "mark" | "proxy") => {
    setBusy(mode);
    fail("");
    try {
      if (mode === "scan") {
        const q = await submit("n065", { mode: "曲线合成", expected: hash });
        setQA(q);
        setIssues(undefined);
      } else if (mode === "mark") {
        const next = [
          ...marks,
          {
            frame: position(),
            reason: "人工复核",
            severity,
            owner,
            note: note.trim(),
          },
        ];
        const r = await submit("n066", { marks: next, expected: hash });
        setIssues(r);
        setNote("");
        add(next);
      } else {
        const r = await submit("x405", { mode: "曲线合成", expected: hash });
        setProxy("/api/" + path + "runs/" + r.rid + "/proxy.mp4");
      }
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setBusy("");
    }
  };
  const rows: Mark[] =
    issues?.result?.data?.issues || qa?.result.data.issues || [];
  return (
    <section className="tl8-review">
      <div className="tl8-row">
        <b>审片 · {hash.slice(0, 8)}</b>
        <button
          type="button"
          disabled={off || !!busy}
          onClick={() => run("scan")}
        >
          <ScanEye />
          {busy === "scan" ? "质检中…" : "解码质检"}
        </button>
        <button
          type="button"
          disabled={off || !!busy}
          onClick={() => run("proxy")}
        >
          {busy === "proxy" ? "生成中…" : "生成代理"}
        </button>
      </div>
      {proxy && (
        <a download href={proxy}>
          <Download />
          下载分章代理 · 360p
        </a>
      )}
      {error && <small role="alert">{error}</small>}
      {qa && (
        <>
          <small role="status">{qa.result.summary}</small>
          {!rows.length && <small>未检出问题。仍需人工检查画面和术语。</small>}
          <div className="tl8-list">
            {rows.map((r, i) => (
              <button
                key={i}
                type="button"
                onClick={() => {
                  seek(r.frame);
                  jump(r.frame);
                }}
                aria-pressed={issue === r.frame}
                title="定位对应原片帧与成片帧"
              >
                <code>F{r.frame}</code>
                <span>
                  {r.severity || "检测"} · {r.owner || r.reason} {r.note || ""}
                </span>
              </button>
            ))}
          </div>
          {issue !== undefined && (
            <IssueContext
              key={issue}
              frame={issue}
              {...{ job, cuts, source }}
              url={"/api/" + path + "runs/" + job.rid + "/program.mp4"}
              seek={(f) => {
                seek(f);
                jump(f);
              }}
            />
          )}
          <div className="tl8-row">
            <input
              className="tl8-memo"
              aria-label="本帧问题"
              disabled={off || !!busy}
              maxLength={180}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="暂停成片，记录本帧问题"
            />
          </div>
          <div className="tl8-row">
            <select
              value={severity}
              aria-label="严重程度"
              disabled={off || !!busy}
              onChange={(e) => setSeverity(e.target.value)}
            >
              {["阻断", "需修", "建议"].map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
            <select
              value={owner}
              aria-label="复核角色"
              disabled={off || !!busy}
              onChange={(e) => setOwner(e.target.value)}
            >
              {["导演", "工程师", "配音", "审校"].map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
            <button
              type="button"
              disabled={off || !!busy || !note.trim()}
              onClick={() => run("mark")}
            >
              <Bookmark />
              {busy === "mark" ? "写入中…" : "写入问题"}
            </button>
          </div>
          {issues && (
            <a
              download
              href={"/api/" + path + "runs/" + issues.rid + "/issues.json"}
            >
              问题清单 · {rows.length} 项
            </a>
          )}
          <small>
            点击问题同步原片和合成画面。方向、术语、遮挡及因果仍需人工复核。
          </small>
        </>
      )}
    </section>
  );
}
