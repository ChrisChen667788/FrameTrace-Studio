import { useState, useRef } from "react";
import {
  Archive,
  Box,
  FileBox,
  Film,
  FileText,
  TableProperties,
  FileImage,
  FileAudio,
  FileJson,
  FileCheck2,
  ArrowDownToLine,
  RefreshCw,
  Check,
  CircleAlert,
  type LucideIcon,
} from "lucide-react";
import { downloadChecked } from "./Revision";

const fileIcons: Record<string, LucideIcon> = {
  zip: Archive,
  step: FileBox,
  glb: Box,
  svg: FileImage,
  mp4: Film,
  md: FileText,
  csv: TableProperties,
  jpg: FileImage,
  wav: FileAudio,
  json: FileJson,
};
export function OutputLink({
  url,
  filename,
  name,
  label,
  warn,
}: {
  url: string;
  filename: string;
  name: string;
  label: string;
  warn: (message: string) => void;
}) {
  const [state, set] = useState<"ready" | "pending" | "sent" | "error">(
    "ready",
  );
  const inFlight = useRef(false);
  const type = name.split(".").pop() || "";
  const Icon = /^(inspection|quality)\./.test(name)
    ? FileCheck2
    : fileIcons[type] || FileText;
  const End = {
    ready: ArrowDownToLine,
    pending: RefreshCw,
    sent: Check,
    error: CircleAlert,
  }[state];
  const hint = {
    ready: "",
    pending: "正在准备",
    sent: "已请求下载",
    error: "重试下载",
  }[state];
  return (
    <a
      className="outputLink"
      href={url}
      download={filename}
      aria-label={label}
      aria-busy={state === "pending"}
      aria-disabled={state === "pending"}
      data-status={state}
      title={filename}
      onClick={async (e) => {
        e.preventDefault();
        if (inFlight.current) return;
        inFlight.current = true;
        set("pending");
        try {
          set((await downloadChecked(e, warn)) ? "sent" : "error");
        } finally {
          inFlight.current = false;
        }
      }}
    >
      <Icon />
      <span>
        {label}
        <small role="status">{hint || name}</small>
      </span>
      <End />
    </a>
  );
}
