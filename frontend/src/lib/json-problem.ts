/** What is wrong with a piece of JSON text, in a form a message can be chosen from. */
export type JsonProblemKind =
  | "singleQuote"
  | "unquotedKey"
  | "unquotedValue"
  | "trailingComma"
  | "missingComma"
  | "unexpectedEnd"
  | "unexpectedCharacter";

export interface JsonProblem {
  /** 1-based, as an editor shows it. CRLF, LF and CR each end one line. */
  line: number;
  /** 1-based, in UTF-16 code units from the start of the line. */
  column: number;
  kind: JsonProblemKind;
}

type State = "value" | "valueOrEnd" | "key" | "keyOrEnd" | "colon" | "afterValue";

const NUMBER = /-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/y;
const WORD = /[A-Za-z_$][\w$]*/y;
const ESCAPES = new Set(['"', "\\", "/", "b", "f", "n", "r", "t"]);
const HEX = /^[0-9a-fA-F]{4}$/;

function isSpace(char: string): boolean {
  return char === " " || char === "\t" || char === "\n" || char === "\r";
}

function startsValue(char: string): boolean {
  return /["'{[\-\d A-Za-z_$]/.test(char) && char !== " ";
}

function lineAndColumn(text: string, index: number): { line: number; column: number } {
  let line = 1;
  let lineStart = 0;
  for (let i = 0; i < index; i++) {
    const char = text[i];
    if (char === "\n" || (char === "\r" && text[i + 1] !== "\n")) {
      line += 1;
      lineStart = i + 1;
    }
  }
  return { line, column: index - lineStart + 1 };
}

/** Where a string opened at `start` ends, or the index of what breaks it. */
function scanString(
  text: string,
  start: number,
): { end: number } | { fault: number; kind: JsonProblemKind } {
  let i = start + 1;
  while (i < text.length) {
    const char = text.charAt(i);
    if (char === '"') return { end: i + 1 };
    if (char < " ") return { fault: i, kind: "unexpectedCharacter" };
    if (char === "\\") {
      const next = text[i + 1];
      if (next === undefined) return { fault: text.length, kind: "unexpectedEnd" };
      if (next === "u") {
        if (!HEX.test(text.slice(i + 2, i + 6)))
          return { fault: i + 1, kind: "unexpectedCharacter" };
        i += 6;
        continue;
      }
      if (!ESCAPES.has(next)) return { fault: i + 1, kind: "unexpectedCharacter" };
      i += 2;
      continue;
    }
    i += 1;
  }
  return { fault: text.length, kind: "unexpectedEnd" };
}

/**
 * The first thing wrong with `text` as JSON, or `null` when it is valid.
 *
 * It reads the text itself rather than the message `JSON.parse` throws: that
 * message differs between engines and is English only, so a position and a kind
 * are what the console can translate and point at. It is as strict as
 * `JSON.parse`, so `null` means the same.
 */
export function jsonProblem(text: string): JsonProblem | null {
  const stack: ("{" | "[")[] = [];
  let state: State = "value";
  let i = 0;
  // Where a comma just read sits, until the next token: a closer after it is a trailing comma.
  let comma: number | null = null;

  const fail = (index: number, kind: JsonProblemKind): JsonProblem => ({
    ...lineAndColumn(text, index),
    kind,
  });

  for (;;) {
    while (i < text.length && isSpace(text.charAt(i))) i += 1;
    const char = text[i];
    if (char === undefined) {
      return state === "afterValue" && stack.length === 0
        ? null
        : fail(text.length, "unexpectedEnd");
    }
    const top = stack[stack.length - 1];

    if (state === "afterValue") {
      if (top === undefined) return fail(i, "unexpectedCharacter");
      if (char === ",") {
        comma = i;
        i += 1;
        state = top === "{" ? "key" : "value";
      } else if (char === (top === "{" ? "}" : "]")) {
        stack.pop();
        i += 1;
      } else if (startsValue(char)) {
        return fail(i, "missingComma");
      } else {
        return fail(i, "unexpectedCharacter");
      }
      continue;
    }

    if (state === "colon") {
      if (char !== ":") return fail(i, "unexpectedCharacter");
      i += 1;
      state = "value";
      continue;
    }

    if (state === "key" || state === "keyOrEnd") {
      if (char === "}" && state === "keyOrEnd") {
        stack.pop();
        i += 1;
        state = "afterValue";
      } else if (char === "}" && comma !== null) {
        return fail(comma, "trailingComma");
      } else if (char === '"') {
        const string = scanString(text, i);
        if ("fault" in string) return fail(string.fault, string.kind);
        i = string.end;
        comma = null;
        state = "colon";
      } else if (char === "'") {
        return fail(i, "singleQuote");
      } else if (/[A-Za-z_$\d]/.test(char)) {
        return fail(i, "unquotedKey");
      } else {
        return fail(i, "unexpectedCharacter");
      }
      continue;
    }

    // state is "value" or "valueOrEnd"
    if (char === "]" && state === "valueOrEnd") {
      stack.pop();
      i += 1;
      state = "afterValue";
    } else if (char === "]" && comma !== null && top === "[") {
      return fail(comma, "trailingComma");
    } else if (char === "{" || char === "[") {
      stack.push(char);
      i += 1;
      comma = null;
      state = char === "{" ? "keyOrEnd" : "valueOrEnd";
    } else if (char === '"') {
      const string = scanString(text, i);
      if ("fault" in string) return fail(string.fault, string.kind);
      i = string.end;
      comma = null;
      state = "afterValue";
    } else if (char === "'") {
      return fail(i, "singleQuote");
    } else if (char === "-" || (char >= "0" && char <= "9")) {
      NUMBER.lastIndex = i;
      const match = NUMBER.exec(text);
      if (match === null) return fail(i + (char === "-" ? 1 : 0), "unexpectedCharacter");
      i += match[0].length;
      // A leading zero or a bare dot: the number is broken, not followed by a missing comma.
      const after = text.charAt(i);
      if (after === "." || (after >= "0" && after <= "9"))
        return fail(i + (after === "." ? 1 : 0), "unexpectedCharacter");
      comma = null;
      state = "afterValue";
    } else if (/[A-Za-z_$]/.test(char)) {
      WORD.lastIndex = i;
      const word = (WORD.exec(text) as RegExpExecArray)[0];
      if (word !== "true" && word !== "false" && word !== "null") return fail(i, "unquotedValue");
      i += word.length;
      comma = null;
      state = "afterValue";
    } else {
      return fail(i, "unexpectedCharacter");
    }
  }
}
