/** How deep a run's data is offered inside a value with no declared shape. */
const OBSERVED_DEPTH = 3;
function typeOfSeen(value: unknown): string {
  if (Array.isArray(value)) return "array";
  if (value === null) return "null";
  return typeof value;
}

/** Every path a run's value has inside it, a few levels deep, with what it held. */
export function seenPaths(value: unknown): { path: string[]; type: string }[] {
  const paths: { path: string[]; type: string }[] = [];
  function visit(sample: unknown, path: string[], depth: number) {
    if (typeof sample !== "object" || sample === null || path.length >= 6) return;
    const array = Array.isArray(sample);
    if (!array && depth >= OBSERVED_DEPTH) return;
    for (const [key, inner] of Object.entries(array ? sample.slice(0, 1) : sample)) {
      if (paths.length >= 300) return;
      const next = [...path, key];
      paths.push({ path: next, type: typeOfSeen(inner) });
      visit(inner, next, depth + (array ? 0 : 1));
    }
  }
  visit(value, [], 0);
  return paths;
}
