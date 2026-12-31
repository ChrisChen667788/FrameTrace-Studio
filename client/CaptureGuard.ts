// Keep the browser permission separate from which surfaces can be shown.
export function allowedWindow(s: MediaStream) {
  const [v] = s.getVideoTracks();
  return (
    s.getTracks().length === 1 &&
    v?.readyState === "live" &&
    !v.muted &&
    v.getSettings().displaySurface === "window"
  );
}
export function loudFrames(
  previous: number,
  signal: Float32Array,
  elapsed: number,
) {
  const power = signal.reduce((sum, x) => sum + x * x, 0);
  return elapsed > 250 && signal.length && power > signal.length * 0.08 ** 2
    ? previous + 1
    : 0;
}
export function interrupt(text: string) {
  return /停止|取消|别改|不要|停下|暂停|别说了|\b(?:cancel|stop|pause)\b/iu.test(
    text,
  );
}
export function holdKey(key: string) {
  return key === " " || key === "Enter";
}
export function maskClip(top: number, bottom: number) {
  if (
    ![top, bottom].every((v) => Number.isInteger(v) && v >= 0 && v <= 100) ||
    top + bottom >= 100
  )
    return "inset(100%)";
  return `inset(${top}% 0 ${bottom}% 0)`;
}
