import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { publishPersonalServer, withdrawPersonalServer } from "@/lib/mcp-connections-api";
import type { McpCatalogEntry } from "@/types/mcp";
import { McpTemplateDialog } from "./mcp-template-dialog";

vi.mock("@/lib/mcp-connections-api", () => ({
  publishPersonalServer: vi.fn(),
  withdrawPersonalServer: vi.fn(),
}));

function open(servers: McpCatalogEntry[] = []) {
  const close = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <McpTemplateDialog servers={servers} close={close} />
    </QueryClientProvider>,
  );
  return close;
}

describe("Organization personal servers", () => {
  it("publishes the metadata without collecting account data", async () => {
    const close = open();
    const user = userEvent.setup();
    const [name, label] = screen.getAllByLabelText("Name");
    if (!name || !label) throw new Error("Missing field labels");
    await user.type(name, "Helpdesk");
    await user.type(screen.getByLabelText("Tool prefix"), "helpdesk");
    await user.type(screen.getByLabelText("Server URL"), "https://helpdesk.example.com/mcp");
    await user.type(screen.getByLabelText("Variable"), "key");
    await user.type(screen.getByLabelText("HTTP header"), "Key");
    await user.type(label, "API key");
    await user.type(screen.getByLabelText("Help text"), "Use your personal Helpdesk key.");
    await user.click(screen.getByRole("button", { name: "Add field" }));
    expect(screen.getAllByLabelText("Variable")).toHaveLength(2);
    await user.click(screen.getAllByRole("button", { name: "Delete" })[1]!);
    await user.click(screen.getByRole("button", { name: "Publish" }));
    await waitFor(() => expect(close).toHaveBeenCalled());
    expect(publishPersonalServer).toHaveBeenCalledWith("helpdesk", null, {
      name: "Helpdesk",
      url: "https://helpdesk.example.com/mcp",
      description: "",
      personal_fields: [
        {
          name: "KEY",
          label: "API key",
          type: "password",
          sensitive: true,
          required: true,
          header: "X-Service-Key",
          description: "Use your personal Helpdesk key.",
        },
      ],
    });
  });
  it("requires confirmation to withdraw an existing revision", async () => {
    const revision = "a".repeat(64);
    const close = open([
      {
        key: "org-help-" + "a".repeat(32),
        name: "Helpdesk",
        description: "",
        category: "custom",
        auth: "token",
        url: "https://helpdesk.example.com/mcp",
        icon: null,
        token_hint: null,
        docs_url: null,
        field_revision: revision,
      },
    ]);
    const user = userEvent.setup();
    await user.click(screen.getByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: "Helpdesk" }));
    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect(withdrawPersonalServer).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(close).toHaveBeenCalled());
    expect(withdrawPersonalServer).toHaveBeenCalledWith("help", revision);
  });
});
