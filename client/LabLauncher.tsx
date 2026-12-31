import { lazy, Suspense, useState } from "react";
import { PanelsTopLeft } from "lucide-react";
import type { Project } from "./model";

const Lab = lazy(() => import("./ProductionLab"));

export default function LabLauncher({
  p,
  disabled,
}: {
  p: Project;
  disabled: boolean;
}) {
  const [active, open] = useState(false);
  return (
    <>
      <button
        type="button"
        onClick={() => open(true)}
        disabled={disabled}
        title={
          disabled ? "请先保存工程或退出审阅" : "图纸、运镜、混音与交付核查"
        }
        aria-haspopup="dialog"
      >
        <PanelsTopLeft aria-hidden />
        制作实验室
      </button>
      {active && (
        <Suspense fallback={<span role="status">载入工具…</span>}>
          <Lab p={p} disabled={disabled} close={() => open(false)} />
        </Suspense>
      )}
    </>
  );
}
