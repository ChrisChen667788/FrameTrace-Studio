function normalize(text: string) {
  return text.normalize("NFKC").trim().toLowerCase().replace(/\s+/gu, " ");
}

/** Search across fields, preserving catalogue order for equally relevant rows.
 * Put identifiers and titles first. Never concatenate fields into fake phrases. */
export function rankedMatches<T>(
  items: readonly T[],
  query: string,
  fields: (item: T) => readonly (string | number | undefined | null)[],
): T[] {
  const phrase = normalize(query);
  if (!phrase) return [...items];
  const terms = [...new Set(phrase.split(" "))];
  const matches: { item: T; score: number }[] = [];
  for (const item of items) {
    const values = fields(item).map((value) => normalize(String(value ?? "")));
    if (!terms.every((term) => values.some((value) => value.includes(term))))
      continue;
    const score = values.reduce((best, value, i) => {
      const rank =
        value === phrase
          ? 0
          : value.startsWith(phrase)
            ? 1
            : value.includes(phrase)
              ? 2
              : 3;
      return Math.min(best, rank * 3 + Math.min(i, 2));
    }, 9);
    matches.push({ item, score });
  }
  return matches.sort((a, b) => a.score - b.score).map(({ item }) => item);
}
