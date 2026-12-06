import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { Perm } from "@/types/permissions";
import McpServersPage from "./page";

const state = vi.hoisted(() => ({ can: vi.fn(), useMcpServers: vi.fn(), oauth: vi.fn() }));

vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: state.can }),
  useMcpServers: state.useMcpServers,
  useMcpOAuthOutcome: state.oauth,
}));

vi.mock("@/components/mcp/built-in-integrations", () => ({
  BuiltInIntegrations: () => <div>Built-in integration catalog</div>,
}));
vi.mock("@/components/mcp/mcp-server-list", () => ({
  McpServerList: ({ canManageOrganization }: { canManageOrganization: boolean }) => (
    <div>{canManageOrganization ? "Organization MCP accounts" : "Personal MCP accounts"}</div>
  ),
}));

beforeEach(() => {
  vi.clearAllMocks();
  state.useMcpServers.mockReturnValue({ rows: [{}], isLoading: false, error: null });
});

it("lets members manage built-in accounts without access to the MCP catalog", () => {
  state.can.mockReturnValue(false);
  render(<McpServersPage />);

  expect(screen.getByText("Built-in integration catalog")).toBeVisible();
  expect(screen.queryByRole("region", { name: "MCP servers" })).not.toBeInTheDocument();
  expect(state.useMcpServers).not.toHaveBeenCalled();
  expect(state.oauth).toHaveBeenCalled();
});

it("keeps MCP discovery separate and preserves organization management permissions", () => {
  state.can.mockImplementation((permission: string) => permission === Perm.agentsView);
  const { rerender } = render(<McpServersPage />);

  expect(screen.getByText("Built-in integration catalog")).toBeVisible();
  expect(screen.getByRole("region", { name: "MCP servers" })).toBeVisible();
  expect(screen.getByText("Personal MCP accounts")).toBeVisible();

  state.can.mockReturnValue(true);
  rerender(<McpServersPage />);
  expect(screen.getByText("Organization MCP accounts")).toBeVisible();
});
