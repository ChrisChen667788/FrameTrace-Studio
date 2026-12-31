import type { Report } from "./Specialist";

export type Marker = {
  id: string;
  frame: number;
  ms: number;
  step: string;
  source: string;
  description: string;
  session: string;
};
export type ReviewSet = {
  markers: Marker[];
  index: number;
  numerator: number;
  denominator: number;
  target: "rough" | "master" | "mix";
  example: boolean;
  input: string;
  receipt: Report;
  scale: number;
  shortcuts: "arrow" | "jk";
};
export function toFrame(
  frame: number,
  numerator: number,
  denominator: number,
  fps: number,
  frames: number,
  offset = 0,
) {
  if (
    ![frame, numerator, denominator, fps, frames, offset].every(
      Number.isSafeInteger,
    ) ||
    frame < 0 ||
    numerator < 1 ||
    denominator < 1 ||
    fps < 1 ||
    frames < 1 ||
    offset < 0
  )
    return;
  // Use exact rational time, not rounded milliseconds. Never clamp an out-of-
  // range annotation to a different scene or the last frame of the timeline.
  const n =
    (BigInt(frame) * BigInt(denominator) * BigInt(fps)) / BigInt(numerator) -
    BigInt(offset);
  if (n >= 0n && n < BigInt(frames)) return Number(n);
}

// The master and its shot files share a clock. Rough cuts and composed
// previews have independent offsets, transitions and revision identities.
export type Place = { frame: number; index: number };
export type Trail = { last: Place; back: Place[]; ahead?: Place[] };
export function visit(trail: Trail | undefined, from: Place, to: Place): Trail {
  const back = trail?.back ?? [];
  // Re-selecting a pin must not fill the history. Different evidence at
  // the same video frame, however, still represents a meaningful visit.
  if (from.frame === to.frame && from.index === to.index)
    return { ...trail, last: to, back };
  return { last: to, back: [...back.slice(-19), from] };
}

export function travel(
  trail: Trail | undefined,
  from: Place,
  direction: "back" | "ahead",
): Trail | undefined {
  const stack = trail?.[direction];
  const last = stack?.at(-1);
  if (!trail || !stack || !last) return;
  const reverse = direction === "back" ? "ahead" : "back";
  return {
    ...trail,
    last,
    [direction]: stack.slice(0, -1),
    [reverse]: [...(trail[reverse] ?? []).slice(-19), from],
  };
}

// Keep original offsets in every filtered list. An offset into the displayed
// page is NOT an index into the original report, even for sorted markers.
export const markerPageSize = 32;
const normalize = (text: string) => text.normalize("NFKC").toLowerCase();
export function markerSearch(markers: Marker[]) {
  const index = markers.map((m) => ({
    frame: m.frame,
    id: normalize(m.id),
    text: normalize(
      [m.session, m.step, m.source, m.id, m.description].join("\n"),
    ),
  }));
  return (query: string) => {
    const tokens = normalize(query).trim().split(/\s+/);
    const tests = tokens.map((token) => {
      const range = /^f(\d+)(?:[-–~至]f?(\d+))?$/.exec(token);
      if (range) {
        const min = Number(range[1]),
          max = Number(range[2] ?? range[1]);
        const valid = Number.isSafeInteger(min) && Number.isSafeInteger(max);
        return (row: (typeof index)[number]) =>
          valid && min <= row.frame && row.frame <= max;
      }
      if (token.startsWith("#"))
        return (row: (typeof index)[number]) => row.id === token.slice(1);
      return (row: (typeof index)[number]) => row.text.includes(token);
    });
    const hits: number[] = [];
    index.forEach((row, i) => {
      if (tests.every((test) => test(row))) hits.push(i);
    });
    return hits;
  };
}

export function markerPage(indices: number[], selected: number) {
  const position = Math.max(0, indices.indexOf(selected));
  const start = position - (position % markerPageSize);
  return {
    start,
    rows: indices.slice(start, start + markerPageSize),
    previous: indices[start - markerPageSize],
    next: indices[start + markerPageSize],
  };
}

export function moveMarker(
  indices: number[],
  focused: number,
  key: string,
  shortcuts: ReviewSet["shortcuts"],
) {
  const i = indices.indexOf(focused);
  if (i === -1) return;
  const size = indices.length;
  switch (key.length === 1 ? key.toLowerCase() : key) {
    case "Home":
      return indices[0];
    case "End":
      return indices[size - 1];
    case "PageUp":
      return indices[Math.max(0, i - markerPageSize)];
    case "PageDown":
      return indices[Math.min(size - 1, i + markerPageSize)];
    case shortcuts === "arrow" ? "ArrowLeft" : "j":
      return indices[(i + size - 1) % size];
    case shortcuts === "arrow" ? "ArrowRight" : "k":
      return indices[(i + 1) % size];
  }
}

export function mediaFrame(time: number, fps: number, frames: number) {
  if (!Number.isFinite(time) || time < 0 || !(fps > 0 && frames > 0)) return;
  // The browser can report duration, one frame beyond the final valid index.
  return Math.min(frames - 1, Math.floor(time * fps + 0.0001));
}

export function durationMatches(duration: number, fps: number, frames: number) {
  return (
    Number.isFinite(duration) &&
    duration > 0 &&
    Math.abs(duration * fps - frames) < 0.5
  );
}
