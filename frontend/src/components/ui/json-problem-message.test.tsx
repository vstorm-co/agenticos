import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { JsonFormatButton, JsonProblemMessage } from "./json-problem-message";

describe("JsonProblemMessage", () => {
  it("says where the text is wrong, in words", () => {
    render(<JsonProblemMessage text={"{'title': 'x'}"} />);
    expect(
      screen.getByText("Line 1, column 2: use double quotes, not single quotes."),
    ).toBeTruthy();
  });

  it("shows nothing for valid text", () => {
    const { container } = render(<JsonProblemMessage text='{"a": 1}' />);
    expect(container).toBeEmptyDOMElement();
  });

  it("carries the id a field points at with aria-describedby", () => {
    render(<JsonProblemMessage text="{" id="why" />);
    expect(document.getElementById("why")?.textContent).toContain("Line 1, column 2");
  });
});

describe("JsonFormatButton", () => {
  it("is disabled while the text is not valid JSON", () => {
    render(<JsonFormatButton text="{a:" onFormat={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Format JSON" })).toBeDisabled();
  });

  it("is disabled for blank text and when told to be", () => {
    const { rerender } = render(<JsonFormatButton text="" onFormat={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Format JSON" })).toBeDisabled();
    rerender(<JsonFormatButton text='{"a":1}' disabled onFormat={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Format JSON" })).toBeDisabled();
  });

  it("hands on the text pretty-printed when it is valid", async () => {
    const onFormat = vi.fn();
    render(<JsonFormatButton text='{"a":[1,2]}' onFormat={onFormat} />);
    await userEvent.click(screen.getByRole("button", { name: "Format JSON" }));
    expect(onFormat).toHaveBeenCalledWith('{\n  "a": [\n    1,\n    2\n  ]\n}');
  });
});
