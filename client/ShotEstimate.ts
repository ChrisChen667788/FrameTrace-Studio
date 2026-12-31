// Mirror frametrace.projects.extract. Source offsets use UTF-16 for the DOM,
// but the 70-character boundary counts Unicode code points, as in Python.
export type ShotRange = {
  quote: string;
  line: number;
  start: number;
  end: number;
};

export function previewShots(text: string): ShotRange[] {
  const shots: ShotRange[] = [];
  let line = 1;
  const lines =
    /\r\n|[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]|[^\r\n\v\f\x1c-\x1e\x85\u2028\u2029]+/gu;
  for (const part of text.matchAll(lines)) {
    if (/^[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]/u.test(part[0])) {
      line++;
      continue;
    }
    const content = part[0].trimStart().replace(/^#+/u, "").trimStart();
    const raw = content.trimEnd();
    const base = part.index + part[0].length - content.length;
    let pos = 0;
    while (pos < raw.length) {
      // Read only one possible shot and a lookahead. Stop before parsing
      // a whole pasted chapter once its 25th shot proves it exceeds the limit.
      let end = pos,
        count = 0,
        pivot = 0;
      for (const ch of raw.slice(pos)) {
        if (count === 70) {
          if (pivot) end = pivot;
          break;
        }
        end += ch.length;
        if (count >= 30 && "，；,、 ".includes(ch)) pivot = end;
        count++;
        if ("。！？!?".includes(ch)) break;
      }
      const quote = raw.slice(pos, end).trimEnd();
      const start = base + pos;
      shots.push({ quote, line, start, end: start + quote.length });
      if (shots.length > 24) return shots;
      pos = raw.length - raw.slice(end).trimStart().length;
    }
  }
  return shots;
}

export function estimateShots(text: string): number {
  return previewShots(text).length;
}
