import { describe, expect, it } from "vitest";

import { jsonProblem } from "./json-problem";

describe("jsonProblem", () => {
  it("finds the single quote the issue reports at line 1, column 2", () => {
    expect(jsonProblem("{'title': 'Weekly menu', servings: 4,}")).toEqual({
      line: 1,
      column: 2,
      kind: "singleQuote",
    });
  });

  it.each([
    ["{\"a\": 'x'}", 1, 7, "singleQuote"],
    ["{a: 1}", 1, 2, "unquotedKey"],
    ['{"a": nope}', 1, 7, "unquotedValue"],
    ["[undefined]", 1, 2, "unquotedValue"],
    ['{"a": 1,}', 1, 8, "trailingComma"],
    ["[1, 2,]", 1, 6, "trailingComma"],
    ['{"a": 1 "b": 2}', 1, 9, "missingComma"],
    ["[1 2]", 1, 4, "missingComma"],
    ['{"a": 1', 1, 8, "unexpectedEnd"],
    ["[", 1, 2, "unexpectedEnd"],
    ['{"a": "open', 1, 12, "unexpectedEnd"],
    ["", 1, 1, "unexpectedEnd"],
    ['{"a" 1}', 1, 6, "unexpectedCharacter"],
    ['{"a": 1]', 1, 8, "unexpectedCharacter"],
    ['{"a": 01}', 1, 8, "unexpectedCharacter"],
    ['{"a": 1.}', 1, 9, "unexpectedCharacter"],
    ['{"a": "x\\q"}', 1, 10, "unexpectedCharacter"],
    ['{"a": "x\\', 1, 10, "unexpectedEnd"],
    ['{"a": "\\uZZZZ"}', 1, 9, "unexpectedCharacter"],
    ['{"a\\q": 1}', 1, 5, "unexpectedCharacter"],
    ['{"a": 1} x', 1, 10, "unexpectedCharacter"],
    ["{,}", 1, 2, "unexpectedCharacter"],
    ['{"a": ,}', 1, 7, "unexpectedCharacter"],
    [" {}", 1, 1, "unexpectedCharacter"],
  ] as const)("reports %j at %i:%i as %s", (text, line, column, kind) => {
    expect(jsonProblem(text)).toEqual({ line, column, kind });
  });

  it("counts lines and columns from 1 across several lines", () => {
    expect(jsonProblem('{\n  "a": 1,\n  b: 2\n}')).toEqual({
      line: 3,
      column: 3,
      kind: "unquotedKey",
    });
  });

  it("counts a CRLF line end as one line break", () => {
    expect(jsonProblem('{\r\n  "a": 1,\r\n  b: 2\r\n}')).toEqual({
      line: 3,
      column: 3,
      kind: "unquotedKey",
    });
  });

  it("counts columns in UTF-16 units, an astral character being two", () => {
    expect(jsonProblem('{"a": "😀", b: 1}')).toEqual({ line: 1, column: 13, kind: "unquotedKey" });
  });

  it("does not report a control character inside a string as valid", () => {
    expect(jsonProblem('{"a": "x\ny"}')?.kind).toBe("unexpectedCharacter");
  });

  it.each([
    "{}",
    "[]",
    '{"a": [1, 2.5e-3, -0, true, false, null, "x\\u00e9\\n"], "b": {"c": {}}}',
    '  \n\t{"a": 1}\r\n',
    "42",
    '"text"',
    "null",
  ])("returns null for valid JSON %j", (text) => {
    expect(jsonProblem(text)).toBeNull();
  });

  it("agrees with JSON.parse about what is valid", () => {
    const samples = [
      "{",
      "{}",
      "[1,]",
      '{"a":1,"b":[1,{"c":null}]}',
      "{'a':1}",
      "nul",
      "true",
      "-",
      "-1e",
      "1e5",
      "[[[[]]]]",
      "[[[[]]]",
      '"\\ud83d\\ude00"',
      '{"a":}',
      '{"a":1}}',
    ];
    for (const sample of samples) {
      let valid = true;
      try {
        JSON.parse(sample);
      } catch {
        valid = false;
      }
      expect(jsonProblem(sample) === null, sample).toBe(valid);
    }
  });

  it("does not overflow the stack on deep nesting", () => {
    expect(jsonProblem("[".repeat(100000))?.kind).toBe("unexpectedEnd");
  });
});
