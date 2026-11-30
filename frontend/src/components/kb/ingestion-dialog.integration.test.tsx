import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { IngestionDialog } from "./ingestion-dialog";
import { apiClient } from "@/lib/api-client";
import { DEFAULT_INGESTION_CONFIG } from "@/lib/ingestion-config";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));

beforeEach(() => vi.clearAllMocks());

it.each([
  ["liteparse", "ocr", "liteparse", "OCR server"],
  ["docling", "document_parser", "docling", "Docling connection"],
] as const)(
  "edits app collection %s settings using only deployment connections",
  async (pdf_parser, kind, provider, label) => {
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path === "/me/permissions")
        return { organization_id: "org-1", role: "admin", is_app_admin: true, permissions: [] };
      if (path === "/service-connections")
        return {
          items: [
            {
              id: "org",
              organization_id: "org-1",
              kind,
              provider,
              name: "Organization server",
              is_active: true,
            },
            {
              id: "app",
              organization_id: null,
              kind,
              provider,
              name: "Shared server",
              is_active: true,
            },
          ],
          total: 2,
        };
      return { items: [], total: 0 };
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <IngestionDialog
          open
          onOpenChange={vi.fn()}
          config={{ ...DEFAULT_INGESTION_CONFIG, pdf_parser, ocr: true }}
          knowledgeBaseName="Shared collection"
          deploymentOnly
          onSave={vi.fn()}
        />
      </QueryClientProvider>,
    );
    await userEvent.click(screen.getByLabelText(label));
    expect(await screen.findByRole("option", { name: /Shared server/ })).toBeVisible();
    expect(screen.queryByRole("option", { name: /Organization server/ })).toBeNull();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByLabelText("PDF parser"));
    expect(screen.queryByRole("option", { name: /LlamaParse/ })).toBeNull();
    expect(screen.getByRole("option", { name: /Docling/ })).toBeVisible();
  },
);
