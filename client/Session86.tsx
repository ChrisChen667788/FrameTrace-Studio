import { flushSync } from "react-dom";
import { interrupt, holdKey } from "./CaptureGuard";
import { useState, useRef, useEffect } from "react";
import {
  Users,
  Mic,
  Square,
  X,
  RefreshCw,
  Check,
  AudioLines,
  History,
  ListChecks,
  MessageSquarePlus,
  Layers3,
  Radio,
} from "lucide-react";
import { api, labels as fieldNames, type Project } from "./model";
import "./session86.css";

export function Session({
  p,
  blocked,
  refresh,
}: {
  p: Project;
  blocked: boolean;
  refresh: () => void;
}) {
  const [panel, open] = useState(""),
    dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (panel) dialog.current?.showModal();
  }, [panel]);
  return (
    <>
      <button
        title="团队与渲染"
        aria-label="团队与渲染"
        onClick={() => open("团队与渲染")}
      >
        <Users />
      </button>
      {p.data.kind === "cad" && (
        <button
          title="口述尺寸"
          aria-label="口述尺寸"
          onClick={() => open("口述尺寸")}
        >
          <AudioLines />
        </button>
      )}
      <dialog
        ref={dialog}
        aria-label={panel}
        className="session86"
        onClose={() => open("")}
      >
        <header>
          {panel === "团队与渲染" ? <Users /> : <AudioLines />}
          <div>
            <strong>{panel}</strong>
            <small>
              R{p.v} · {p.data.title}
            </small>
          </div>
          <button aria-label="关闭面板" onClick={() => dialog.current?.close()}>
            <X />
          </button>
        </header>
        {panel === "团队与渲染" ? (
          <Team p={p} blocked={blocked} />
        ) : panel ? (
          <Voice
            key={p.pid + "/" + p.v}
            p={p}
            blocked={blocked}
            refresh={refresh}
          />
        ) : null}
      </dialog>
    </>
  );
}
function Team({ p, blocked }: { p: Project; blocked: boolean }) {
  const [tenant, name] = useState(""),
    [credential, key] = useState(""),
    [team, show] = useState<any>(),
    [msg, say] = useState(""),
    [status, feedback] = useState(""),
    [busy, wait] = useState(false),
    [s, note] = useState(""),
    [f, frame] = useState(0);
  const version = useRef(0);
  function reset() {
    version.current++;
    show(null);
    feedback("");
    key("");
    say("");
    wait(false);
    note("");
  }
  const path =
    "/api/team/" + encodeURIComponent(tenant) + "/" + p.pid + "/" + p.v;
  async function sync(body?: any) {
    const v = version.current;
    feedback("");
    wait(true);
    say("");
    let recorded = false;
    try {
      async function call(end: string, data?: any) {
        const r = await fetch(path + end, {
          method: data ? "POST" : "GET",
          headers: {
            "x-frametrace": "local",
            authorization: "Bearer " + credential,
            "Content-Type": "application/json",
          },
          body: JSON.stringify(data),
        });
        const x = await r.json();
        if (!r.ok) throw Error(x.detail || "访问受限");
        return x;
      }
      if (body) {
        await call("/command", body);
        recorded = true;
        if (v === version.current && body.action === "note") note("");
      }
      const state = await call("/state");
      if (v === version.current) {
        show(state);
        if (body?.action === "note") note("");
        feedback(
          body?.action === "note"
            ? "批注已添加"
            : body?.action === "queue"
              ? "任务已提交"
              : "团队任务已同步",
        );
      }
    } catch (e: any) {
      if (v === version.current) {
        if (recorded) {
          show(null);
          say("提交已受理，但刷新失败。请重新读取任务，避免重复提交。");
        } else say(e.message);
      }
    } finally {
      if (v === version.current) wait(false);
    }
  }
  return (
    <section>
      <p>
        选择管理员离线签发的成员凭证和对应的团队代号。关闭面板会清除本次会话。
      </p>
      <label>
        团队代号
        <input
          disabled={busy}
          autoComplete="off"
          placeholder="输入管理员提供的代号"
          value={tenant}
          onChange={(e) => {
            reset();
            name(e.target.value);
          }}
        />
      </label>
      <label>
        成员凭证
        <input
          key={tenant}
          disabled={busy}
          type="file"
          accept=".ftpass"
          onChange={async (e) => {
            reset();
            const file = e.currentTarget.files?.[0];
            if (!file) return;
            if (file.size !== 48) {
              e.target.value = "";
              return say("凭证格式不符，请重新选择管理员签发的 .ftpass 文件");
            }
            const v = version.current;
            try {
              const b = await file.arrayBuffer();
              if (v === version.current) {
                key(btoa(String.fromCharCode(...new Uint8Array(b))));
                feedback("凭证文件已选择，读取任务时验证");
              }
            } catch {
              if (v === version.current)
                say("文件无法读取，请重新选择成员凭证");
            }
          }}
        />
      </label>
      <div className="ssConnect">
        <small>成员凭证 · .ftpass</small>
        <button
          className="primary"
          disabled={!tenant.trim() || !credential || busy}
          onClick={() => sync()}
        >
          <RefreshCw className={busy ? "spin" : ""} />
          {busy ? "同步中" : team ? "刷新团队" : "读取任务"}
        </button>
      </div>
      {busy && <output role="status">正在同步团队记录…</output>}
      {status && (
        <output className="ssSuccess" role="status">
          <Check />
          {status}
        </output>
      )}
      {msg && <output role="alert">{msg}</output>}
      {team && (
        <>
          {blocked && (
            <p>
              当前可查看团队记录。请先保存草稿并确认修订可编辑，再提交任务或批注。
            </p>
          )}
          <p className="ssInfo">
            {team.member} · {team.role}　 {team.jobs.length} 项任务　
            {team.notes.length} 条批注
          </p>
          <div>
            <button
              disabled={busy || blocked}
              onClick={() =>
                sync({
                  action: "queue",
                  job: "J" + crypto.randomUUID().slice(0, 8),
                })
              }
            >
              <Layers3 />
              提交本版到工作节点
            </button>
          </div>
          <div className="ssRecords" aria-label="渲染任务">
            {team.jobs.map((j: any) => (
              <article key={j.job}>
                {j.job} · {j.kind} <b>{j.state}</b>　{j.actor} / v{j.version}
              </article>
            ))}
          </div>
          <label>
            帧号
            <input
              min="0"
              disabled={busy}
              type="number"
              value={f}
              onChange={(e) => frame(+e.target.value)}
            />
          </label>
          <label>
            批注
            <input
              value={s}
              disabled={busy}
              placeholder="描述修改意见"
              maxLength={1000}
              onChange={(e) => note(e.target.value)}
            />
          </label>
          <div>
            <small>{s.length} / 1000</small>
            <button
              disabled={
                blocked ||
                busy ||
                !s.trim() ||
                !Number.isSafeInteger(f) ||
                f < 0
              }
              onClick={() =>
                sync({
                  action: "note",
                  frame: f,
                  text: s,
                  request: crypto.randomUUID(),
                })
              }
            >
              <MessageSquarePlus />
              添加批注
            </button>
          </div>
          <div className="ssRecords" aria-label="帧批注">
            {team.notes.map((n: any) => (
              <article key={n.seq}>
                <b>
                  {n.actor} · F{n.frame}
                </b>
                　{n.text}
              </article>
            ))}
          </div>
        </>
      )}
    </section>
  );
}

function Voice({
  p,
  blocked,
  refresh,
}: {
  p: Project;
  blocked: boolean;
  refresh: () => void;
}) {
  const path = "assistant/" + p.pid + "/" + p.v + "/",
    win = useRef(crypto.randomUUID());
  const [field, select] = useState(() =>
      typeof p.data.params.thickness === "number"
        ? "thickness"
        : Object.keys(p.data.params).find(
            (k) =>
              typeof p.data.params[k] === "number" &&
              (/diameter/.test(k) ||
                ["width", "height", "length", "hole_count"].includes(k)),
          ) || "",
    ),
    [phrase, write] = useState(""),
    [msg, say] = useState(""),
    [preview, set] = useState<any>(),
    [live, mic] = useState(false),
    [busy, wait] = useState(false);
  const [history, read] = useState<any[]>([]);
  const [loaded, fetched] = useState(false);
  const recording = useRef<any>(null),
    seq = useRef(0),
    editor = useRef<HTMLInputElement>(null);
  const dismiss = () => {
    seq.current++;
    preparing.current = false;
    set(undefined);
    wait(false);
    void api(path + "dismiss", "POST", { window: win.current }).catch(() => {});
  };
  const holding = useRef(false),
    preparing = useRef(false);
  function stop() {
    holding.current = false;
    preparing.current = false;
    const previous = recording.current;
    recording.current = null;
    previous?.abort();
    mic(false);
    window.speechSynthesis?.cancel();
  }
  useEffect(() => {
    const close = () => {
      stop();
      dismiss();
    };
    window.addEventListener("blur", close);
    return () => {
      close();
      window.removeEventListener("blur", close);
    };
  }, []);
  function release() {
    if (!holding.current) return;
    holding.current = false;
    if (!recording.current) {
      stop();
      dismiss();
      say("已松开，未开始收音");
      return;
    }
    recording.current.stop();
    say("已松开，等候本机转写");
  }
  async function start(multi: boolean, hold = false) {
    if (recording.current || preparing.current || busy) return;
    dismiss();
    preparing.current = true;
    holding.current = hold;
    say("");
    const epoch = seq.current;
    try {
      const ASR =
        (window as any).SpeechRecognition ||
        (window as any).webkitSpeechRecognition;
      if (
        !ASR?.available ||
        (await ASR.available({ langs: ["zh-CN"], processLocally: true })) !==
          "available"
      )
        throw Error("此浏览器没有本机中文识别包，请直接键入。未上传声音。");
      if (seq.current !== epoch) return;
      const r = new ASR();
      r.lang = "zh-CN";
      r.processLocally = true;
      r.continuous = multi;
      r.interimResults = false;
      r.onspeechstart = () => {
        if (recording.current !== r) return;
        window.speechSynthesis?.cancel();
        document
          .querySelectorAll("video,audio")
          .forEach((v) => (v as HTMLMediaElement).pause());
      };
      r.onresult = (e: any) => {
        if (recording.current !== r) return;
        const t = e.results[e.results.length - 1][0].transcript.trim();
        if (interrupt(t)) {
          stop();
          dismiss();
          say("已停止，未保存");
          return;
        }
        // Do not leave a queued ASR write competing with subsequent typing.
        flushSync(() => {
          say("");
          write(t);
          set(undefined);
        });
      };
      r.onerror = () => {
        if (recording.current === r) {
          stop();
          say("未能识别，可直接输入含单位的数值");
        }
      };
      r.onend = () => {
        if (recording.current === r) {
          holding.current = false;
          recording.current = null;
          mic(false);
        }
      };
      recording.current = r;
      r.start();
      mic(true);
    } catch (e: any) {
      if (seq.current !== epoch) return;
      stop();
      say(e.message);
    } finally {
      if (seq.current === epoch) preparing.current = false;
    }
  }
  const params = p.data.params;
  async function act(op: string, id?: number) {
    stop();
    const i = ++seq.current;
    wait(true);
    say("");
    try {
      const payload = {
        window: win.current,
        cursor: "c" + (editor.current?.selectionStart ?? 0),
        focus: params.kind,
        param: field,
        phrase,
        id,
      };
      const x = await api(
        path + op,
        "POST",
        op === "apply" ? preview.body : payload,
      );
      if (i !== seq.current) {
        if (op === "apply") refresh();
        return;
      }
      if (op === "history") {
        read(x);
        fetched(true);
      } else if (op === "apply") {
        set(undefined);
        refresh();
      } else
        set({
          proposal: x.proposal,
          body: {
            ...payload,
            phrase: x.phrase,
            nonce: x.nonce,
            digest: x.digest,
          },
        });
    } catch (e: any) {
      if (i === seq.current) {
        say(e.message);
        set(undefined);
      }
    } finally {
      if (i === seq.current) wait(false);
    }
  }
  const labels: Record<string, string> = {
    hole_count: "孔数",
    thickness: "厚度",
    width: "宽度",
    length: "长度",
    height: "高度",
    diameter: "外径",
    hole_diameter: "孔径",
  };
  return (
    <section>
      <p>
        仅在本机识别。每次操作都先核对原值和改口，切换窗口即撤销待确认建议。
      </p>
      <label>
        零件参数
        <select
          value={field}
          onChange={(e) => {
            dismiss();
            stop();
            select(e.target.value);
            write("");
          }}
        >
          {Object.keys(params)
            .filter(
              (k) =>
                typeof params[k] === "number" &&
                (/diameter/.test(k) || labels[k]),
            )
            .map((k) => (
              <option key={k} value={k}>
                {labels[k] || fieldNames[k] || k} · {params[k]}
              </option>
            ))}
        </select>
      </label>
      <label>
        口述或键入
        <input
          ref={editor}
          value={phrase}
          placeholder="16 毫米改为 18 毫米"
          onChange={(e) => {
            const value = e.currentTarget.value;
            stop();
            dismiss();
            write(value);
          }}
          onSelect={() => {
            if (preview) dismiss();
          }}
        />
      </label>
      <div className="voice-controls">
        <button
          type="button"
          disabled={busy}
          onPointerDown={(e) => {
            if (e.isPrimary && e.button === 0) {
              e.currentTarget.setPointerCapture(e.pointerId);
              void start(false, true);
            }
          }}
          onPointerUp={release}
          onLostPointerCapture={release}
          onPointerCancel={() => {
            if (holding.current) {
              stop();
              dismiss();
            }
          }}
          onKeyDown={(e) => {
            if (holdKey(e.key) && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (!e.repeat) void start(false, true);
            }
          }}
          onBlur={release}
          onKeyUp={(e) => {
            if (holdKey(e.key)) release();
          }}
        >
          按住说话
        </button>
        <button disabled={live || busy} onClick={() => start(false)}>
          <Mic />
          单句
        </button>
        <button disabled={live || busy} onClick={() => start(true)}>
          <Radio />
          连续聆听
        </button>
        <button
          className={live ? "ssStop" : ""}
          onClick={() => {
            stop();
            dismiss();
            say("已停止");
          }}
        >
          <Square />
          {live ? "立即停止" : "停止"}
        </button>
      </div>
      <div>
        <button
          className="primary"
          disabled={busy || live || !phrase.trim() || !field}
          onClick={() => act("preview")}
        >
          <ListChecks />
          核对改动
        </button>
        <button onClick={() => act("history")} disabled={busy}>
          <History />
          只读历史
        </button>
      </div>
      {live && (
        <output role="status">
          <Mic />
          正在本机聆听，可随时停止
        </output>
      )}
      {busy && <output role="status">正在读取本机数据…</output>}
      {preview && (
        <article aria-live="polite" className="ssPreview">
          <b>
            {labels[field] || fieldNames[field] || field}　
            {preview.proposal.before} → {preview.proposal.after}{" "}
            {preview.proposal.unit}
          </b>
          <p>舍弃的数值　{preview.proposal.discarded.join("、") || "无"}</p>
          <button
            className="primary"
            disabled={busy || blocked}
            onClick={() => act("apply")}
          >
            <Check />
            确认并另存修订
          </button>
        </article>
      )}
      {blocked && <p>当前只读、生成中或存在草稿，暂不可提交。</p>}
      {msg && <output aria-live="polite">{msg}</output>}
      {loaded && (
        <small role="status">
          {history.length
            ? "只读历史 · " + history.length + " 条"
            : "暂无口述记录"}
        </small>
      )}
      {history.map((h) => (
        <article key={h.id}>
          R{h.rev} ·{" "}
          {labels[h.proposal.field] ||
            fieldNames[h.proposal.field] ||
            h.proposal.field}
          　{h.proposal.after} {h.proposal.unit}　{h.status}{" "}
          <button
            disabled={busy || field !== h.proposal.field}
            onClick={() => act("replay", h.id)}
          >
            重新预演
          </button>
        </article>
      ))}
    </section>
  );
}
