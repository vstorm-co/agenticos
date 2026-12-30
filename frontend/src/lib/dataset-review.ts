import type { PendingDataset } from "@/types/scoring";

/** How many scores wait for a person in one dataset, whatever the scorers concluded. */
export function waitingIn(dataset: PendingDataset): number {
  return dataset.failed + dataset.unscored + dataset.passed;
}

/**
 * The dataset holding the most of the queue - by name between equals, so it does
 * not change with the order the queue answered in. None while the queue is empty.
 */
export function busiestDataset(datasets: readonly PendingDataset[]): PendingDataset | undefined {
  return datasets.reduce<PendingDataset | undefined>((best, dataset) => {
    if (best === undefined) return dataset;
    const [mine, theirs] = [waitingIn(dataset), waitingIn(best)];
    return mine > theirs || (mine === theirs && dataset.name < best.name) ? dataset : best;
  }, undefined);
}
