// Keep aligned with frametrace.projects.extract. Count Unicode code points,
// not UTF-16 units. Stop as soon as the server's 24-shot limit is exceeded.
export function estimateShots(text: string): number {
  let count = 0;
  for (const line of text.split(/[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]/u)) {
    for (const chunk of line
      .trim()
      .replace(/^#+/u, "")
      .split(/(?<=[。！？!?])/u)) {
      const chars = Array.from(chunk.trim());
      let pos = 0;
      while (pos < chars.length) {
        if (++count > 24) return count;
        let end = pos + 70;
        if (end < chars.length) {
          for (let i = end - 1; i >= pos + 30; i--) {
            if ("，；,、 ".includes(chars[i])) {
              end = i + 1;
              break;
            }
          }
        }
        pos = end;
        while (pos < chars.length && !chars[pos].trim()) pos++;
      }
    }
  }
  return count;
}
