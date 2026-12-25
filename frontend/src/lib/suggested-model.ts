/** The maker whose own models an account or key is mostly for. */
export type ModelMaker = "claude" | "gpt" | "gemini";

/**
 * The everyday model of each maker: capable enough for an agent with tools, and
 * neither their dearest nor their smallest. Matched by family, so a new version is
 * preferred the day the provider lists it.
 */
const EVERYDAY: readonly (readonly [ModelMaker, RegExp])[] = [
  ["claude", /^claude-sonnet-(\d+)(?:[-.](\d{1,2}))?(?:-\d{8})?$/],
  ["gpt", /^gpt-(\d+)(?:\.(\d+))?(?:-sol)?$/],
  ["gemini", /^gemini-(\d+)(?:\.(\d+))?-flash$/],
];

const MAKER: Readonly<Record<string, ModelMaker>> = {
  anthropic: "claude",
  claude: "claude",
  openai: "gpt",
  codex: "gpt",
  google: "gemini",
  antigravity: "gemini",
};

/**
 * Which of these models to start on when nobody has picked one, so connecting an
 * account is enough to begin. The newest everyday model of the provider's own
 * maker, then of another maker, then whatever is listed first. Changing it is the
 * model picker's job.
 */
export function suggestedModel(provider: string, ids: readonly string[]): string | undefined {
  const own = MAKER[provider];
  const families = [...EVERYDAY].sort(([a], [b]) => Number(b === own) - Number(a === own));
  for (const [, pattern] of families) {
    const newest = ids
      .flatMap((id) => {
        const match = pattern.exec(id.split("/").at(-1) ?? id);
        return match ? [{ id, version: Number(match[1]) * 100 + Number(match[2] ?? 0) }] : [];
      })
      .sort((a, b) => b.version - a.version)[0];
    if (newest) return newest.id;
  }
  return ids[0];
}
