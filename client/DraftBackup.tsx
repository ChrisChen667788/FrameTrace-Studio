import { useState, useRef } from "react";
import { ChevronDown, Download, Upload, Undo2 } from "lucide-react";
import {
  type DraftPayload,
  draftSizeLimit,
  packDraft,
  unpackDraft,
} from "./DraftCopy";
import "./draftBackup.css";

type Props = {
  pid: string;
  v: number;
  payload: DraftPayload;
  apply: (data: DraftPayload) => void;
  sessionOk: boolean;
};
export function DraftBackup({ pid, v, payload, apply, sessionOk }: Props) {
  const [warning, fail] = useState(""),
    [message, notify] = useState(""),
    [active, busy] = useState(false);
  const [copy, stage] = useState<DraftPayload>(),
    [undo, keep] = useState<{
      original: DraftPayload;
      restored: DraftPayload;
    }>();
  const input = useRef<HTMLInputElement>(null);
  const matches =
    !!undo &&
    (["brief", "scene"] as const).every((part) =>
      Object.entries(undo.restored[part]).every(
        ([key, value]) => Reflect.get(payload[part], key) === value,
      ),
    );
  function reset() {
    fail("");
    notify("");
    stage(undefined);
  }
  function save() {
    reset();
    try {
      const raw = packDraft(pid, v, payload);
      const url = URL.createObjectURL(
        new Blob([raw], { type: "application/json" }),
      );
      const a = document.createElement("a");
      a.href = url;
      a.download = "FrameTrace-draft-R" + v + ".json";
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      notify("已请求下载，请确认草稿文件已保存。");
    } catch (e) {
      fail(e instanceof Error ? e.message : "无法保存，请复制文字后重试。");
    }
  }
  async function load(file?: File) {
    if (!file) return;
    busy(true);
    reset();
    try {
      if (file.size > draftSizeLimit)
        throw Error("文件超过 512 KiB，请选择镜证文字草稿。");
      stage(unpackDraft(pid, v, await file.text()));
    } catch (e) {
      fail(e instanceof Error ? e.message : "文件无法读取。当前草稿已保留。");
    } finally {
      busy(false);
    }
  }
  function restore() {
    if (!copy) return;
    keep({ original: payload, restored: copy });
    apply(copy);
    reset();
    notify("已恢复两个输入区。请重新选择本地文件并核对内容。");
  }
  return (
    <>
      {!sessionOk && (
        <p className="ftFlag" role="alert">
          当前浏览器无法暂存文字。关闭前请先保存草稿文件。
        </p>
      )}
      <details className="draftBackup">
        <summary>
          <ChevronDown />
          跨会话草稿 · R{v}
        </summary>
        <small>
          仅保存委托、对照稿和场景文字参数。文件为明文，请保存在受控位置。仅能在同一项目、同一修订下恢复。
        </small>
        <input
          className="draftSource"
          type="file"
          accept=".json"
          ref={input}
          hidden
          aria-label="选择草稿副本"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            void load(file);
          }}
        />
        <div className="draftButtons">
          <button onClick={save} disabled={active}>
            <Download />
            保存草稿文件
          </button>
          <button onClick={() => input.current?.click()} disabled={active}>
            <Upload />
            打开草稿文件
          </button>
        </div>
        {copy && (
          <div className="draftReview">
            <b>替换当前两份草稿？</b>
            <small>
              {copy.brief.task.slice(0, 62) || "未填制作要求"} · 原文{" "}
              {copy.brief.source.length} 字 · 场景 {copy.scene.prompt.length} 字
            </small>
            <small>
              会清空已选附件、报价和授权勾选。已保存的工程与批次保持不变。
            </small>
            <div className="draftButtons">
              <button onClick={reset}>取消</button>
              <button className="primary" onClick={restore}>
                确认恢复
              </button>
            </div>
          </div>
        )}
        <small role="status">{active ? "正在本机读取…" : message}</small>
        {warning && (
          <small role="alert" className="ftFlag">
            {warning}
          </small>
        )}
        {matches && undo && !copy && (
          <button
            onClick={() => {
              apply(undo.original);
              keep(undefined);
              reset();
              notify("已还原恢复前的文字。");
            }}
          >
            <Undo2 />
            撤销恢复
          </button>
        )}
      </details>
    </>
  );
}
