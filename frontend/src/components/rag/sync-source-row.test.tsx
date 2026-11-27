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
