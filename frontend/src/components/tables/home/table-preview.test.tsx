import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it } from "vitest";

import { colorByPlace, OPTION_TONES } from "@/lib/table-option-colors";
import type { TablePreview } from "@/types/tables";

import messages from "../../../../messages/en.json";
import { TableCorner } from "./table-preview";

function mount(preview: TablePreview | null) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TableCorner preview={preview} />
    </NextIntlClientProvider>,
  );
}

const cell = (text: string | null, more: { color?: "green"; choice?: number } = {}) => ({
  text,
  color: more.color ?? null,
  choice: more.choice ?? null,
});

describe("TableCorner", () => {
  it("reads each value as its column does, with a choice in its own colour or its place's", () => {
    mount({
      columns: [
        { label: "Price", type: "number" },
        { label: "Paid", type: "boolean" },
        { label: "Status", type: "single_select" },
      ],
      rows: [
        [cell("1234.5"), cell("true"), cell("Won", { color: "green", choice: 2 })],
        [cell(null), cell("false"), cell("Open", { choice: 2 })],
      ],
    });
    expect(screen.getByText("Price")).toBeInTheDocument();
    expect(screen.getByText("1,234.5")).toBeInTheDocument();
    expect(screen.getByText(messages.tables.cells.true)).toBeInTheDocument();
    expect(screen.getByText(messages.tables.cells.false)).toBeInTheDocument();
    expect(screen.getByText("Won")).toHaveClass(...OPTION_TONES.green.split(" "));
    expect(screen.getByText("Open")).toHaveClass(...OPTION_TONES[colorByPlace(2)].split(" "));
  });

  it("still draws a table that has nothing to show", () => {
    const { container } = mount(null);
    expect(container).toHaveTextContent("");
    expect(container.querySelectorAll(".grid")).toHaveLength(4);
  });
});
