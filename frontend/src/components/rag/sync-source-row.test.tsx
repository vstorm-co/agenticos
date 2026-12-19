import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SyncSourceRow } from "./sync-source-row";
import type { SyncSourceRead } from "@/lib/rag-api";

vi.mock("@/components/rag/sync-source-logs", () => ({ SyncSourceLogs: () => null }));

const SOURCE: SyncSourceRead = {
  id: "src-1",
  organization_id: "org-1",
  name: "Handbook",
  connector_type: "sharepoint",
  collection_name: "docs",
  knowledge_base_id: "kb-1",
  config: {},
  secret_id: "secret-1",
  secret_hint: "a1b2",
  organizational_unit: null,
  sync_mode: "new_only",
  schedule_minutes: null,
  is_active: true,
  last_sync_at: null,
  last_sync_status: "error",
  last_error: "x",
  credential_refused_at: null,
  created_at: null,
};

describe("SyncSourceRow credential refusal", () => {
  it("says nothing while the credential works", () => {
    render(<SyncSourceRow source={SOURCE} kbId="kb-1" />);

    expect(screen.queryByText(/was refused on/)).toBeNull();
  });

  it("names the credential and links to the Vault once it was refused", () => {
    render(
      <SyncSourceRow
        source={{ ...SOURCE, credential_refused_at: "2026-11-20T10:00:00Z" }}
        kbId="kb-1"
      />,
    );

    expect(screen.getByText(/The credential ··a1b2 was refused on/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /Open the Vault/ })).toBeTruthy();
  });

  it("still reports the refusal when the vault hint is unknown", () => {
    render(
      <SyncSourceRow
        source={{ ...SOURCE, secret_hint: null, credential_refused_at: "2026-11-20T10:00:00Z" }}
        kbId="kb-1"
      />,
    );

    expect(screen.getByText(/The credential was refused on/)).toBeTruthy();
  });
});

/**
 * The badge is the newest run's. `last_sync_status` is written when a run ends,
 * so the row read "Done" through the whole of the next run.
 */
describe("SyncSourceRow run status", () => {
  const done = { ...SOURCE, last_sync_status: "done", last_error: null };

  it("shows a run under way as running, over the previous result", () => {
    render(<SyncSourceRow source={{ ...done, last_run_status: "running" }} kbId="kb-1" />);

    expect(screen.getByText("Running")).toBeTruthy();
    expect(screen.queryByText("Done")).toBeNull();
  });

  it("shows a failed newest run as failed, with its reason", () => {
    render(
      <SyncSourceRow
        source={{
          ...done,
          last_run_status: "error",
          last_run_error: "why",
          last_sync_status: "error",
          last_error: "why",
        }}
        kbId="kb-1"
      />,
    );

    expect(screen.getByText("Failed").closest("[title]")?.getAttribute("title")).toBe("why");
  });

  it("shows a finished newest run as done", () => {
    render(<SyncSourceRow source={{ ...done, last_run_status: "done" }} kbId="kb-1" />);

    expect(screen.getByText("Done")).toBeTruthy();
  });

  it("shows a cancelled run without the last failure's reason", () => {
    render(
      <SyncSourceRow
        source={{ ...SOURCE, last_run_status: "cancelled", last_error: "old" }}
        kbId="kb-1"
      />,
    );

    expect(screen.getByText("Cancelled").closest("[title]")).toBeNull();
  });

  it("falls back to the last result with no run recorded, and draws nothing with neither", () => {
    const { rerender } = render(<SyncSourceRow source={done} kbId="kb-1" />);
    expect(screen.getByText("Done")).toBeTruthy();

    rerender(<SyncSourceRow source={{ ...done, last_sync_status: null }} kbId="kb-1" />);
    expect(screen.queryByText("Done")).toBeNull();
  });

  it("gives a newest run its own reason, not an older run's", () => {
    // A run refused before it started writes its log, not `last_error`.
    render(
      <SyncSourceRow
        source={{
          ...SOURCE,
          last_sync_status: "done",
          last_error: "older",
          last_run_status: "error",
          last_run_error: "Another sync is running",
        }}
        kbId="kb-1"
      />,
    );

    expect(screen.getByText("Failed").closest("[title]")?.getAttribute("title")).toBe(
      "Another sync is running",
    );
  });
});
