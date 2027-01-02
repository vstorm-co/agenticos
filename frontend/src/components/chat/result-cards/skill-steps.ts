const STEPS = 4;

/** Markdown emphasis, code marks and links read as their own words. */
function plain(text: string): string {
  return text
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/\*\*|__|`/g, "")
    .trim();
}

/** The first top-level numbered steps a skill's instructions give, as plain text. */
export function skillSteps(content: string): string[] {
  const steps: string[] = [];
  let fenced = false;
  for (const line of content.split("\n")) {
    if (/^\s*(```|~~~)/.test(line)) fenced = !fenced;
    const step = fenced ? undefined : /^\d+[.)]\s+(.+)$/.exec(line)?.[1];
    if (step) steps.push(plain(step));
    if (steps.length === STEPS) break;
  }
  return steps;
}
