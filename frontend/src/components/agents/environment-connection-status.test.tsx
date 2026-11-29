import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { EnvironmentConnectionStatus } from "./environment-connection-status";
import { unboundBinding } from "@/lib/agent-spec";
import type { SandboxConnectionRecord, SandboxPolicy } from "@/lib/sandbox-connections-api";
import type { CapabilityCatalogEntry } from "@/types/agents";

const state = vi.hoisted(() => ({
  allowed: true,
  loading: false,
  checking: false,
  error: null as string | null,
  connections: [] as SandboxConnectionRecord[],
  policy: null as SandboxPolicy | null,
  policyError: null as string | null,
  connectionsHook: vi.fn(),
  policyHook: vi.fn(),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => state.allowed }),
}));
vi.mock("@/hooks/use-sandbox-connections", () => ({
  useSandboxConnections: (enabled: boolean) => {
    state.connectionsHook(enabled);
    return { connections: state.connections, isLoading: state.loading, error: state.error };
  },
  useSandboxPolicy: (id: string | null) => {
    state.policyHook(id);
    return { policy: state.policy, isLoading: state.checking, error: state.policyError };
  },
}));
const definition: CapabilityCatalogEntry = {
  id: "browser_use",
  name: "Browser",
  category: "interaction",
  description: "Browser",
  side_effecting: true,
  voice: "live",
  scopes: [],
  tools: [],
  contracts: [],
  requires_secret: null,
  recommended: null,
  config_schema: { type: "object", properties: { cdp_url: { "x-managed-browser": true } } },
};
const browser = { ...unboundBinding("browser_use"), enabled: true };
const sandbox = {
  ...unboundBinding("sandbox"),
  enabled: true,
  config: { backend: "service", connection_id: "remote", runtime: "desktop" },
};
function host(id: string, is_default: boolean): SandboxConnectionRecord {
  return {
    id,
    name: id,
    kind: "docker",
    base_url: `https://${id}.example`,
    secret_id: "vault-id",
    default_runtime: "desktop",
    is_active: true,
    is_default,
    created_at: "2026-11-28",
    updated_at: null,
  };
}
function policy(runtimes: string[]): SandboxPolicy {
  return {
    kind: "docker",
    interactive_environments: true,
    persist_browser_profiles: true,
    persist_desktop_home: true,
    runtimes: runtimes.map((alias) => ({
      alias,
      image: "fixture",
      description: "",
      builds: false,
      cpus: 1,
      mem_limit: "1g",
      network_mode: "none",
    })),
    default_runtime: "desktop",
    max_sessions: 2,
    max_open_sessions: 4,
    max_sessions_per_tenant: 2,
    idle_timeout: 900,
    workspace_root: null,
    persist_containers: true,
  };
}
beforeEach(() => {
  state.allowed = true;
  state.loading = false;
  state.checking = false;
  state.error = null;
  state.connections = [host("local", true), host("remote", false)];
  state.policy = policy(["browser", "desktop"]);
  state.policyError = null;
  state.connectionsHook.mockClear();
  state.policyHook.mockClear();
});
it("checks the selected remote host and distinguishes allowed runtime from a running GUI", () => {
  render(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(state.policyHook).toHaveBeenLastCalledWith("remote");
  expect(screen.getByRole("status")).toHaveTextContent("Host remote allows browser");
  expect(screen.getByRole("status")).toHaveTextContent("this check starts no container");
  expect(screen.getByRole("status")).toHaveTextContent("No DevTools URL");
});
it("uses the organization default only without a selected service host", () => {
  render(<EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[]} />);
  expect(state.policyHook).toHaveBeenLastCalledWith("local");
});
it("never substitutes the default for a removed selected host", () => {
  state.connections = [host("local", true)];
  render(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(state.policyHook).toHaveBeenLastCalledWith(null);
  expect(screen.getByRole("status")).toHaveTextContent("No selected host is registered");
});
it("distinguishes an unreachable host from an unsupported runtime", () => {
  state.policy = null;
  state.policyError = "connection refused";
  const view = render(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("could not be verified: connection refused");
  state.policyError = null;
  state.policy = policy(["desktop"]);
  view.rerender(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("does not allow the browser runtime");
});
it("does not read hosts or policy without connection permission", () => {
  state.allowed = false;
  render(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(state.connectionsHook).toHaveBeenLastCalledWith(false);
  expect(state.policyHook).toHaveBeenLastCalledWith(null);
  expect(screen.getByRole("status")).toHaveTextContent("An administrator can verify");
});
it("keeps explicit legacy CDP configuration out of managed host checks", () => {
  render(
    <EnvironmentConnectionStatus
      binding={{ ...browser, config: { cdp_url: "https://approved.example" } }}
      definition={definition}
      bindings={[sandbox]}
    />,
  );
  expect(screen.queryByRole("status")).toBeNull();
  expect(state.connectionsHook).toHaveBeenLastCalledWith(false);
  expect(state.policyHook).toHaveBeenLastCalledWith(null);
});
it("requires the selected desktop runtime without silently replacing the workspace", () => {
  const desktop = { ...unboundBinding("computer_use"), enabled: true };
  render(
    <EnvironmentConnectionStatus
      binding={desktop}
      definition={definition}
      bindings={[
        {
          ...sandbox,
          config: { backend: "service", connection_id: "remote", runtime: "workbench" },
        },
      ]}
    />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Select the desktop runtime");
});

it("does not confuse a legacy host policy with managed Browser support", () => {
  state.policy = { ...policy(["browser"]), interactive_environments: false };
  render(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("does not enable managed Browser");
});

it("does not demand durable profiles for a run-scoped ephemeral browser", () => {
  state.policy = { ...policy(["browser"]), persist_browser_profiles: false };
  render(
    <EnvironmentConnectionStatus
      binding={{ ...browser, config: { cdp_url: "   " } }}
      definition={definition}
      bindings={[{ ...sandbox, config: { ...sandbox.config, session_scope: "run" } }]}
    />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Host remote allows browser");
});

it("shows connection loading and read failures before checking a host", () => {
  state.loading = true;
  const view = render(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Reading configured hosts");
  state.loading = false;
  state.error = "permission changed";
  view.rerender(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent(
    "Cannot read connections: permission changed",
  );
});
it("distinguishes a disabled host from an external provider", () => {
  state.connections = [{ ...host("remote", false), is_active: false }];
  const view = render(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Host remote is disabled");
  expect(state.policyHook).toHaveBeenLastCalledWith(null);
  state.connections = [{ ...host("remote", false), kind: "daytona" }];
  view.rerender(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("must be a sandboxd connection");
  view.rerender(
    <EnvironmentConnectionStatus
      binding={{ ...unboundBinding("computer_use"), enabled: true }}
      definition={definition}
      bindings={[sandbox]}
    />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("provider uses its own runtime");
});
it("keeps readiness pending until the host policy arrives and refuses retained Browser without encryption", () => {
  state.policy = null;
  state.checking = true;
  const view = render(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Checking host remote");
  state.checking = false;
  view.rerender(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Checking host remote");
  state.policy = { ...policy(["browser"]), persist_browser_profiles: false };
  view.rerender(
    <EnvironmentConnectionStatus binding={browser} definition={definition} bindings={[sandbox]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent(
    "Enable encrypted browser profile persistence",
  );
});
it("requires a service for native sandbox Desktop and discloses nonpersistent HOME", () => {
  const desktop = {
    ...unboundBinding("computer_use"),
    enabled: true,
    config: { desktop: "sandbox" },
  };
  const view = render(
    <EnvironmentConnectionStatus binding={desktop} definition={definition} bindings={[]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Choose a service connection");
  state.policy = { ...policy(["desktop"]), persist_desktop_home: false };
  view.rerender(
    <EnvironmentConnectionStatus binding={desktop} definition={definition} bindings={[sandbox]} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Host remote allows desktop");
  expect(screen.getByRole("status")).toHaveTextContent("application settings may be lost");
});
