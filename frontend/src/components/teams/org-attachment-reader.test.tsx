import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { OrgAttachmentReader } from "./org-attachment-reader";
import type { ServiceConnectionRecord } from "@/lib/service-connections-api";
import type { Organization } from "@/types";

const { can, save, connections } = vi.hoisted(() => ({
  can: vi.fn(),
  save: vi.fn(),
  connections: { list: [] as ServiceConnectionRecord[] },
}));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can }),
  useOrganizations: () => ({ setAttachmentReader: save }),
  useServiceConnections: () => ({ connections: connections.list }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function parser(overrides: Partial<ServiceConnectionRecord>): ServiceConnectionRecord {
  return {
    id: "v-1",
    organization_id: "org-1",
    kind: "document_parser",
    provider: "openai_vision",
    name: "dots.ocr box",
    base_url: "http://vllm:8000/v1",
    is_active: true,
    secret_id: null,
    requires_key: false,
    model: "rednote-hilab/dots.ocr",
    price_per_million_tokens: null,
    created_at: "",
    updated_at: null,
    ...overrides,
  };
}

const org = {
  id: "org-1",
  name: "Acme",
  attachment_reader: "builtin",
  attachment_reader_connection_id: null,
} as Organization;

beforeEach(() => {
  vi.clearAllMocks();
  can.mockReturnValue(true);
  save.mockResolvedValue(org);
  connections.list = [
    parser({}),
    parser({ id: "e-1", kind: "embedding", provider: "ollama", name: "Embedder" }),
    parser({ id: "p-1", provider: "docling", name: "Paused Docling", is_active: false }),
  ];
});

describe("the chat attachments reader", () => {
  it("is hidden from whoever may not change the organization's settings", () => {
    can.mockReturnValue(false);
    render(<OrgAttachmentReader org={org} />);
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("offers the active parser servers and saves the one picked", async () => {
    render(<OrgAttachmentReader org={org} />);
    const select = screen.getByRole("combobox", { name: "Reading chat attachments" });
    expect(select).toHaveTextContent("Built-in reader");

    await userEvent.click(select);
    expect(screen.queryByRole("option", { name: /Embedder/ })).toBeNull();
    expect(screen.queryByRole("option", { name: /Paused Docling/ })).toBeNull();
    await userEvent.click(
      screen.getByRole("option", { name: "dots.ocr box · Vision model (OpenAI-compatible)" }),
    );

    await waitFor(() => expect(save).toHaveBeenCalledWith("org-1", "connection", "v-1"));
    expect(toast.success).toHaveBeenCalledWith("Chat attachments reader saved.");
  });

  it("can stop reading attachments altogether", async () => {
    render(<OrgAttachmentReader org={org} />);

    await userEvent.click(screen.getByRole("combobox", { name: "Reading chat attachments" }));
    await userEvent.click(
      screen.getByRole("option", { name: "Don't read: the agent gets the file only" }),
    );

    await waitFor(() => expect(save).toHaveBeenCalledWith("org-1", "none", null));
  });

  it("names a chosen server that is gone rather than showing nothing", () => {
    render(
      <OrgAttachmentReader
        org={{ ...org, attachment_reader: "connection", attachment_reader_connection_id: "gone" }}
      />,
    );

    expect(screen.getByRole("combobox", { name: "Reading chat attachments" })).toHaveTextContent(
      "A parser server that is no longer available",
    );
  });

  it("says the save failed", async () => {
    save.mockRejectedValueOnce(new Error("boom"));
    render(<OrgAttachmentReader org={org} />);

    await userEvent.click(screen.getByRole("combobox", { name: "Reading chat attachments" }));
    await userEvent.click(
      screen.getByRole("option", { name: "Don't read: the agent gets the file only" }),
    );

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });
});
