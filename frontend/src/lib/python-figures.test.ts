import { describe, expect, it } from "vitest";

import { pythonFigures } from "./python-figures";

describe("pythonFigures", () => {
  it("reads labelled numbers and the number the script ended on", () => {
    expect(pythonFigures("stdout:\nLumena: 41200\nPapirus: 48300.5\n\nresult: 7100.5")).toEqual({
      result: 7100.5,
      rows: [
        { label: "Lumena", value: 41200 },
        { label: "Papirus", value: 48300.5 },
      ],
    });
  });

  it("keeps the rows when the script ended on something that is not a number", () => {
    expect(pythonFigures("stdout:\na: 1\nb: 2\n\nresult: None")?.result).toBeNull();
  });

  it.each([
    ["one unlabelled line", "stdout:\nLumena: 1\nall done\nPapirus: 2"],
    ["a single row", "stdout:\nLumena: 1"],
    ["a negative value a bar cannot show", "stdout:\na: -1\nb: 2"],
    ["more rows than a card holds", `stdout:\n${"a: 1\n".repeat(13)}`],
    ["no printed output", "result: 12"],
    ["a failure", "Execution failed: NameError"],
  ])("leaves %s to the step's own output", (_, output) => {
    expect(pythonFigures(output)).toBeNull();
  });
});
