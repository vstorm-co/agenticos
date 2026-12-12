import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BackgroundJobsSection as BackgroundJobsPage } from "./background-jobs-section";

const refetch = vi.fn();
const resumeMutate = vi.fn();
let overview: Record<string, unknown> = {};
let resumeState: Record<string, unknown> = {};

vi.mock("@/hooks/use-background-jobs", () => ({
  useBackgroundJobsOverview: () => overview,
  useBackgroundJobActions: () => ({ resume: resumeState }),
  useBackgroundJobs: () => ({ data: undefined, isPending: false, error: null }),
  // The charts have their own tests (`job-activity.test.tsx`); here they are loading.
  useBackgroundJobsActivity: () => ({ data: undefined, error: null }),
}));

const DATA = {
  counts: { queued: 1, running: 0, dead: 0, succeeded: 0, cancelled: 0 },
  kinds: [
    {
      kind: "ingest-document",
      organization_id: null,
      organization_name: null,
      consecutive_deaths: 5,
      lease_lost: 0,
      paused_at: "2026-10-19T10:00:00Z",
      paused_reason: "five deaths",
    },
  ],
  workers: [],
  schedules: [],
};

beforeEach(() => {
  vi.clearAllMocks();
  resumeState = { mutate: resumeMutate, isPending: false, variables: undefined };
});

describe("the Background jobs page", () => {
  it("keeps the queue sections and five counters in place while the overview loads", () => {
    overview = { isPending: true };
    const { container, rerender } = render(<BackgroundJobsPage />);
    const jobs = within(screen.getByRole("tabpanel", { name: "Jobs" }));
    for (const title of ["Jobs", "Activity", "By kind"]) {
      expect(jobs.getByText(title)).toBeInTheDocument();
    }
    expect(screen.getByRole("tab", { name: "Workers & schedules" })).toBeVisible();
    expect(screen.getByRole("tab", { name: "Paused job types" })).toBeVisible();
    const counts = screen.getByRole("button", { name: "Queued" }).parentElement;
    expect(counts?.children).toHaveLength(5);
    expect(screen.getByRole("button", { name: "Queued" })).toBeDisabled();
    const cards = Array.from(container.querySelectorAll(".shadow-card"));
    overview = { isPending: false, error: null, data: { ...DATA, kinds: [] } };
    rerender(<BackgroundJobsPage />);
    expect(Array.from(container.querySelectorAll(".shadow-card"))).toEqual(cards);
    expect(screen.getByRole("button", { name: /Queued/ })).toBeEnabled();
  });

  it("offers a retry when the queue cannot be read", () => {
    overview = { isPending: false, error: new Error("down"), refetch };
    render(<BackgroundJobsPage />);

    expect(screen.getByText("Couldn't read the queue")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("resumes paused work from the Paused job types tab", async () => {
    overview = { isPending: false, error: null, data: DATA };
    render(<BackgroundJobsPage />);

    expect(screen.getByRole("tab", { name: "Jobs", selected: true })).toBeVisible();
    await userEvent.click(screen.getByRole("tab", { name: "Paused job types" }));
    expect(screen.getByText("A kind of job is paused")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(resumeMutate).toHaveBeenCalledWith(
      expect.objectContaining({ kind: "ingest-document", organization_id: null }),
    );
  });

  it("holds the button of the kind that is resuming", async () => {
    overview = { isPending: false, error: null, data: DATA };
    resumeState = {
      mutate: resumeMutate,
      isPending: true,
      variables: { kind: "ingest-document", organization_id: null },
    };
    render(<BackgroundJobsPage />);

    await userEvent.click(screen.getByRole("tab", { name: "Paused job types" }));
    expect(screen.getByRole("button", { name: "Resume" })).toBeDisabled();
  });

  it("opens the workers and schedules in their shared view", async () => {
    overview = { isPending: false, error: null, data: DATA };
    render(<BackgroundJobsPage />);

    const tab = screen.getByRole("tab", { name: "Workers & schedules" });
    await userEvent.click(tab);
    expect(tab).toHaveAttribute("aria-selected", "true");
    const workers = within(screen.getByRole("tabpanel", { name: "Workers & schedules" }));
    expect(workers.getByText("Workers", { exact: true })).toBeVisible();
    expect(workers.getByText("Schedules", { exact: true })).toBeVisible();
  });

  it("filters the table by the state chosen in the counts", () => {
    overview = { isPending: false, error: null, data: DATA };
    render(<BackgroundJobsPage />);

    const queued = screen.getByRole("button", { name: /Queued/ });
    fireEvent.click(queued);
    expect(queued).toHaveAttribute("aria-pressed", "true");
  });
});
