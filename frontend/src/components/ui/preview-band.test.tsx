import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { FilePreview, PreviewBand, PreviewChip } from "./preview-band";

describe("PreviewBand", () => {
  it("hides its drawing from assistive technology and keeps its state in words", () => {
    render(
      <PreviewBand tint="#abc" chip={<PreviewChip tone="live">published</PreviewChip>}>
        <FilePreview types={["pdf", "docx"]} />
      </PreviewBand>,
    );
    expect(screen.getByText("pdf").closest("[aria-hidden]")).not.toBeNull();
    expect(screen.getByText("docx")).toBeInTheDocument();
    expect(screen.getByText("published").closest("[aria-hidden]")).toBeNull();
    expect(document.querySelector('[data-preview-status="live"]')).toHaveTextContent("published");
  });

  it("shows a count without a state's dot", () => {
    render(<PreviewChip>12 documents</PreviewChip>);
    expect(document.querySelector("[data-preview-status]")).toBeNull();
    expect(screen.getByText("12 documents").parentElement!.childElementCount).toBe(1);
  });
});
