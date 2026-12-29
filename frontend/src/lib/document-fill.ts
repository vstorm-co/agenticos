import type { KBDocument } from "@/types";

type Stage = NonNullable<KBDocument["ingestion_progress"]>["stage"];

/** Where in the row's fill each step starts and ends; the upload is what comes before them. */
const UPLOADED = 0.4;
const STEPS: Record<Stage, readonly [number, number]> = {
  waiting: [UPLOADED, UPLOADED],
  parsing: [UPLOADED, 0.45],
  reading_pages: [0.45, 0.75],
  describing_pictures: [0.75, 0.85],
  indexing: [0.85, 1],
};

/** How full the row of a file on its way is; nothing while its size is not known. */
export function uploadFill(percent: number | null): number {
  return ((percent ?? 0) / 100) * UPLOADED;
}

/** How full a document's row is while it is being taken in, or null when it is not. */
export function documentFill(
  doc: Pick<KBDocument, "status" | "ingestion_progress">,
): number | null {
  if (doc.status !== "processing") return null;
  const progress = doc.ingestion_progress;
  if (!progress) return UPLOADED;
  const [from, to] = STEPS[progress.stage];
  const share =
    progress.completed !== null && progress.total ? progress.completed / progress.total : 0;
  return from + (to - from) * Math.min(1, share);
}
