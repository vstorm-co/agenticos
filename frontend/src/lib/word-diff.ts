import { diffLines } from "./diff";

export interface WordPart {
  text: string;
  changed: boolean;
}

/** Both texts cut where they differ, word by word, so only the difference is marked. */
export function diffWords(
  before: string,
  after: string,
): { before: WordPart[]; after: WordPart[] } {
  const words = (text: string) => text.trim().split(/\s+/).join("\n");
  const lines = diffLines(words(before), words(after));
  const side = (own: "added" | "removed") =>
    lines
      .filter(({ kind }) => kind === "same" || kind === own)
      .reduce<WordPart[]>((parts, { kind, text }) => {
        const changed = kind === own;
        const last = parts.at(-1);
        if (last?.changed === changed) last.text += ` ${text}`;
        else parts.push({ text, changed });
        return parts;
      }, []);
  return { before: side("removed"), after: side("added") };
}
