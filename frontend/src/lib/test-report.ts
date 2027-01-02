/** What a test run in the sandbox came to. */
export interface TestReport {
  passed: number;
  failed: number;
  /** The tests that failed, as the runner names them. */
  failures: string[];
}

const ANSI = /\u001b\[[0-9;]*m/g;

function count(line: string, word: string): number {
  return Number(new RegExp(`(\\d+) ${word}`).exec(line)?.[1] ?? 0);
}

/**
 * The totals of a pytest, vitest or jest run, read from its own summary line.
 *
 * Null for any other output, and for a run that stopped before its tests did:
 * half a report would be drawn as a whole one.
 */
export function testReport(output: string): TestReport | null {
  const lines = output.replace(ANSI, "").split("\n");
  // pytest: "1 failed, 27 passed in 2.31s"; vitest: "Tests  1 failed | 27 passed (28)";
  // jest: "Tests:       1 failed, 27 passed, 28 total".
  const total = lines.findLast(
    (line) =>
      /^\s*Tests:?\s.*\d+ (passed|failed)/.test(line) ||
      /^[=\s]*\d+ (passed|failed)\b.* in [\d.]+/.test(line),
  );
  if (total === undefined || /\d+ errors?\b/.test(total)) return null;
  const failures = lines.flatMap((line) => {
    const name = /^\s*(?:FAILED|FAIL|●)\s+(.+?)(?:\s+-\s.*)?$/.exec(line)?.[1];
    return name && /::|>|›/.test(name) ? [name.trim()] : [];
  });
  return {
    passed: count(total, "passed"),
    failed: count(total, "failed"),
    failures: [...new Set(failures)],
  };
}
