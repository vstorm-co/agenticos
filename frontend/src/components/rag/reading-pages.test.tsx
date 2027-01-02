import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { KBDocument } from "@/types";

import { PAGES_LEAVE_MS, PAGES_SHOWN, ReadingPages } from "./reading-pages";
import { UploadingRows } from "./uploading-rows";

afterEach(() => vi.useRealTimers());

const reading = (
  completed: number,
  total: number,
): NonNullable<KBDocument["ingestion_progress"]> => ({
  stage: "reading_pages",
  completed,
  total,
  milestone_at: "2026-12-29T10:00:00Z",
  may_be_stuck: false,
});
const pages = () =>
  [...document.querySelectorAll("[data-page]")].map((page) => page.getAttribute("data-page"));

it("ticks over the pages read, draws the one being read, and puts them away", () => {
  vi.useFakeTimers();
  const { rerender } = render(<ReadingPages progress={reading(2, 4)} />);
  expect(pages()).toEqual(["read", "read", "reading", "waiting"]);
  rerender(<ReadingPages progress={{ ...reading(0, 1), stage: "indexing" }} />);
  expect(pages()).toEqual(["read", "read", "read", "read"]);
  act(() => void vi.advanceTimersByTime(PAGES_LEAVE_MS));
  expect(pages()).toEqual([]);
});

it("draws the pages around the one being read in a long document", () => {
  render(<ReadingPages progress={reading(200, 400)} />);
  expect(pages()).toHaveLength(PAGES_SHOWN);
  expect(pages()).toContain("reading");
});

it("draws nothing for a document nobody counts the pages of", () => {
  render(<ReadingPages progress={null} />);
  expect(pages()).toEqual([]);
});

it("has a row for each file on its way, with how far it got", () => {
  const { rerender } = render(<UploadingRows uploads={[]} />);
  expect(screen.queryByRole("status")).toBeNull();
  rerender(
    <UploadingRows
      uploads={[
        { uploadId: "1", filename: "a.pdf", percent: 40 },
        { uploadId: "2", filename: "b.pdf", percent: null },
        { uploadId: "3", filename: "c.pdf", percent: 100 },
      ]}
    />,
  );
  const rows = screen.getAllByRole("listitem");
  expect(rows.map((row) => row.textContent)).toEqual([
    "a.pdfUploading… 40%",
    "b.pdfUploading…",
    "c.pdfProcessing…",
  ]);
});
