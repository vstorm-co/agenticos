import { render } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { Perm } from "@/types/permissions";
import McpServersPage from "./page";

const state = vi.hoisted(() => ({ can: vi.fn(), list: vi.fn(), oauth: vi.fn() }));

vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: state.can }),
  useMcpOAuthOutcome: state.oauth,
}));

vi.mock("@/components/mcp/mcp-server-list", () => ({
  McpServerList: (props: object) => {
    state.list(props);
    return null;
  },
}));

beforeEach(() => {
  vi.clearAllMocks();
});

it("lets members manage built-in accounts without access to the MCP catalog", () => {
  state.can.mockReturnValue(false);
  render(<McpServersPage />);

  expect(state.list).toHaveBeenCalledWith(
    expect.objectContaining({
      includeBuiltIn: true,
      allowMcpServers: false,
      canManageOrganization: false,
    }),
  );
  expect(state.oauth).toHaveBeenCalled();
});

it("keeps MCP discovery under its existing permission", () => {
  state.can.mockImplementation((permission: string) => permission === Perm.agentsView);
  const { rerender } = render(<McpServersPage />);

  expect(state.list).toHaveBeenLastCalledWith(
    expect.objectContaining({
      includeBuiltIn: true,
      allowMcpServers: true,
      canManageOrganization: false,
    }),
  );
  state.can.mockReturnValue(true);
  rerender(<McpServersPage />);
  expect(state.list).toHaveBeenLastCalledWith(
    expect.objectContaining({
      includeBuiltIn: true,
      allowMcpServers: true,
      canManageOrganization: true,
    }),
  );
});
