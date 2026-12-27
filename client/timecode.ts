// Timelines use sequence frames. The shot monitor uses local frames starting at zero.
export const frameStamp = (f: number, fps = 24) =>
  [Math.floor(f / (fps * 60)), Math.floor(f / fps) % 60, f % fps]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
