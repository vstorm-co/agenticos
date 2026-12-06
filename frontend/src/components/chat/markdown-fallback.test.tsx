import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { MarkdownFallbackText } from "./markdown-fallback";

it("shows an answer's words without its markdown while the renderer loads", () => {
  const { container } = render(
    <MarkdownFallbackText
      content={[
        "## Orbit 2.0",
        "Moves to a **streaming** engine, see [the notes](https://example.com).",
        "",
        "1. Run `orbit migrate`.",
        "- Live sync",
        "",
        "| Feature | Before |",
        "| --- | --- |",
        "| Sync | polling |",
        "",
        "```python",
        "print('hi')",
        "```",
        "> Old files keep working.",
      ].join("\n")}
    />,
  );
  const text = container.textContent ?? "";
  for (const syntax of ["##", "**", "](", "https://example.com", "`", "---", "```", "> "])
    expect(text).not.toContain(syntax);
  expect(screen.getByText("Orbit 2.0").closest("p")).toHaveClass("font-semibold");
  expect(screen.getByText("streaming").tagName).toBe("STRONG");
  expect(text).toContain("see the notes.");
  expect(screen.getByText("orbit migrate").tagName).toBe("CODE");
  expect(text).toContain("1. Run");
  expect(text).toContain("• Live sync");
  expect(screen.getByText("print('hi')").tagName).toBe("PRE");
  expect(text).toContain("Old files keep working.");
});
