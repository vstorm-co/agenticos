/** The labelled numbers a script printed, and the one number it ended on. */
export interface PythonFigures {
  result: number | null;
  rows: { label: string; value: number }[];
}

const MIN_ROWS = 2;
const MAX_ROWS = 12;
const NUMBER = String.raw`-?\d+(?:\.\d+)?`;
const LINE = new RegExp(String.raw`^([^:\n]{1,60}):\s*(${NUMBER})$`);

/**
 * Read a `run_python` answer as a small chart, or null when it is not one.
 *
 * Strict on purpose: every printed line has to be `label: number`. A script that
 * prints anything else keeps its output as text in the step, where nothing is
 * left out of it.
 */
export function pythonFigures(output: string): PythonFigures | null {
  // i18n-exempt: the tool's own output framing, matched literally
  const [printed = "", ending] = output.startsWith("stdout:\n")
    ? output.slice("stdout:\n".length).split("\n\nresult: ")
    : [];
  const rows: PythonFigures["rows"] = [];
  for (const line of printed.trim().split("\n")) {
    const match = LINE.exec(line.trim());
    if (!match) return null;
    rows.push({ label: match[1]!.trim(), value: Number(match[2]) });
  }
  if (rows.length < MIN_ROWS || rows.length > MAX_ROWS || rows.some((row) => row.value < 0)) {
    return null;
  }
  const last = ending?.trim() ?? "";
  return { result: new RegExp(`^${NUMBER}$`).test(last) ? Number(last) : null, rows };
}
