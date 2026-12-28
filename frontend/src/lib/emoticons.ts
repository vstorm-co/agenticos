import { codeBlocks } from "@/components/chat/composer-markdown";

/** What people type for a face, and the face. Only ones that mean nothing else after a space. */
const FACES: Record<string, string> = {
  ":)": "🙂",
  ":-)": "🙂",
  ":(": "🙁",
  ":-(": "🙁",
  ";)": "😉",
  ";-)": "😉",
  ":D": "😄",
  ":-D": "😄",
  ":P": "😛",
  ":p": "😛",
  ":-P": "😛",
  ":O": "😮",
  ":o": "😮",
  ":/": "😕",
  ":-/": "😕",
  ":|": "😐",
  ":*": "😘",
  ":'(": "😢",
  "<3": "❤️",
  "</3": "💔",
};
const LONGEST = Math.max(...Object.keys(FACES).map((face) => face.length));

export interface Draft {
  text: string;
  caret: number;
}

function inCode(text: string, at: number): boolean {
  for (const block of codeBlocks(text)) if (at > block.start && at <= block.end) return true;
  const line = text.slice(text.lastIndexOf("\n", at - 1) + 1, at);
  return (line.split("`").length - 1) % 2 === 1;
}

/**
 * The draft with the face just typed as its emoji, or null where none was.
 *
 * Only a typed character completes one: pasted text stays as it was copied. A face
 * stands on its own, after a space or at the start, so `http:/` and `f(a:)` are left.
 */
export function withEmoji(before: string, { text, caret }: Draft): Draft | null {
  if (
    text.length !== before.length + 1 ||
    text !== before.slice(0, caret - 1) + text[caret - 1] + before.slice(caret - 1)
  )
    return null;
  for (let length = Math.min(LONGEST, caret); length > 1; length -= 1) {
    const start = caret - length;
    const emoji = FACES[text.slice(start, caret)];
    if (!emoji || (start > 0 && !/\s/.test(text[start - 1]!))) continue;
    if (inCode(text, start + 1)) return null;
    return {
      text: text.slice(0, start) + emoji + text.slice(caret),
      caret: start + emoji.length,
    };
  }
  return null;
}
