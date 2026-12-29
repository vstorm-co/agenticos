import { expect, it } from "vitest";

import type { KBDocument } from "@/types";

import { documentFill, uploadFill } from "./document-fill";

type Progress = NonNullable<KBDocument["ingestion_progress"]>;
const at = (stage: Progress["stage"], completed: number | null, total: number | null) =>
  documentFill({
    status: "processing",
    ingestion_progress: {
      stage,
      completed,
      total,
      milestone_at: "2026-12-29T10:00:00Z",
      may_be_stuck: false,
    },
  });

it("goes on from where the upload ended, and never back", () => {
  const steps = [
    uploadFill(null),
    uploadFill(50),
    uploadFill(100),
    at("waiting", null, null)!,
    at("reading_pages", 0, 8)!,
    at("reading_pages", 4, 8)!,
    at("reading_pages", 9, 8)!,
    at("describing_pictures", 1, 2)!,
    at("indexing", 2, 2)!,
  ];
  expect(steps).toEqual([...steps].sort((a, b) => a - b));
  expect(steps[0]).toBe(0);
  expect(steps.at(-1)).toBe(1);
});

it("fills only a document that is being taken in", () => {
  expect(documentFill({ status: "done", ingestion_progress: null })).toBeNull();
  expect(documentFill({ status: "processing", ingestion_progress: null })).toBe(uploadFill(100));
});
