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
  return search(items, query, (item) => normalized(fields(item)));
}

const normalized = (fields: readonly (string | number | undefined | null)[]) =>
  fields.map((value) => normalize(String(value ?? "")));

// Keep one index per immutable catalogue, never cache visibility or rights.
export function catalogueSearch<T>(
  items: readonly T[],
  fields: (item: T) => readonly (string | number | undefined | null)[],
) {
  const index = new Map(items.map((item) => [item, normalized(fields(item))]));
  return (visible: readonly T[], query: string) =>
    search(
      visible.filter((item) => index.has(item)),
      query,
      (item) => index.get(item)!,
    );
}

function search<T>(
  items: readonly T[],
  query: string,
  fields: (item: T) => string[],
): T[] {
  const phrase = normalize(query);
  if (!phrase) return [...items];
  const terms = [...new Set(phrase.split(" "))];
  const matches: { item: T; score: number }[] = [];
  for (const item of items) {
    const values = fields(item);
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
