import { lazy, Suspense, type ComponentProps } from "react";
const Model = lazy(() => import("./Viewport"));
export default function Viewer(props: ComponentProps<typeof Model>) {
  return (
    <Suspense fallback={<div role="status">正在载入三维视图…</div>}>
      <Model {...props} />
    </Suspense>
  );
}
