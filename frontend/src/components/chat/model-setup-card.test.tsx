import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ModelSetupCard } from "./model-setup-card";
import { ArchitectChatContext } from "./main-chat-context";
import { Perm } from "@/types/permissions";
const env = vi.hoisted(() => ({
  interactive: true,
  manage: true,
  loaded: true,
  email: "owner@example.com" as string | null,
  assistant: null as { can_configure: boolean } | null,
  assistantAsked: [] as boolean[],
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    isLoaded: env.loaded,
    can: (permission: string) =>
      env.manage && (permission === Perm.connectionsManage || permission === Perm.agentsEdit),
  }),
}));
vi.mock("@/hooks/use-start", () => ({
  useStart: () => ({ data: { support_email: env.email, organization_name: "Acme" } }),
}));
vi.mock("@/hooks/use-assistant", () => ({
  useAssistant: ({ enabled }: { enabled: boolean }) => {
    env.assistantAsked.push(enabled);
    return { assistant: enabled ? env.assistant : null };
  },
}));
vi.mock("@/components/onboarding/start-companions", () => ({ StartCompanions: () => null }));
beforeEach(() => {
  env.interactive = true;
  env.manage = true;
  env.loaded = true;
  env.email = "owner@example.com";
  env.assistant = null;
  env.assistantAsked = [];
});
it("offers a builder a subscription, a key or a local model", () => {
  render(<ModelSetupCard agentId="starter" interactive={env.interactive} />);
  expect(screen.getByRole("heading", { name: "Give me a model to work with" })).toBeVisible();
  expect(screen.getByRole("link", { name: /Use my subscription/ })).toHaveAttribute(
    "href",
    "/settings/subscriptions",
  );
  for (const name of [/Add an API key/, /Run a local model/])
    expect(screen.getByRole("link", { name })).toHaveAttribute(
      "href",
      "/agents/starter?highlight=agent-model-picker",
    );
  expect(screen.getByText(/No AI model was called/)).toBeVisible();
  expect(env.assistantAsked.every((asked) => !asked)).toBe(true);
});
it("offers members their administrator, with a subject, and nothing they cannot finish", () => {
  env.manage = false;
  render(<ModelSetupCard agentId="starter" interactive={env.interactive} />);
  expect(screen.getByRole("heading", { name: "Waiting for an AI model" })).toBeVisible();
  expect(screen.queryByText(/Connect the AI you want to use/)).not.toBeInTheDocument();
  for (const name of [/Add an API key/, /Run a local model/, /Use my subscription/])
    expect(screen.queryByRole("link", { name })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Contact your administrator" })).toHaveAttribute(
    "href",
    `mailto:owner@example.com?subject=${encodeURIComponent("Please connect an AI model in Acme")}`,
  );
});
it("renders a shared transcript without private setup actions or owner details", () => {
  env.interactive = false;
  render(<ModelSetupCard agentId="starter" interactive={env.interactive} />);
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});
it("keeps the member explanation when no support address is available", () => {
  env.manage = false;
  env.email = null;
  render(<ModelSetupCard agentId="starter" interactive={env.interactive} />);
  expect(screen.getByText(/Your workspace administrator can connect AI/)).toBeVisible();
  expect(screen.queryByRole("link", { name: "Contact your administrator" })).toBeNull();
});
it("says nothing about a model call before anything was sent", () => {
  render(<ModelSetupCard agentId="starter" interactive reply={false} />);
  expect(screen.queryByText(/No AI model was called/)).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Add an API key/ })).toBeVisible();
});
it("tells nobody to connect anything until their permissions are known", () => {
  env.loaded = false;
  render(<ModelSetupCard agentId="starter" interactive />);
  expect(screen.getByRole("heading", { name: "Waiting for an AI model" })).toBeVisible();
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});
it("in the Architect's window, asks for the organization's settings as well", () => {
  const architect = (canConfigure?: boolean) => (
    <ArchitectChatContext.Provider value>
      <ModelSetupCard agentId="architect" interactive canConfigure={canConfigure} />
    </ArchitectChatContext.Provider>
  );
  const { rerender } = render(architect());
  expect(screen.queryByRole("link")).not.toBeInTheDocument();

  env.assistant = { can_configure: false };
  rerender(architect());
  expect(screen.getByRole("heading", { name: "Waiting for an AI model" })).toBeVisible();
  expect(screen.queryByRole("link", { name: /Add an API key/ })).not.toBeInTheDocument();

  env.assistant = { can_configure: true };
  rerender(architect());
  expect(screen.getByRole("link", { name: /Add an API key/ })).toBeVisible();

  env.assistantAsked = [];
  rerender(architect(false));
  expect(screen.getByRole("link", { name: "Contact your administrator" })).toBeVisible();
  expect(env.assistantAsked.every((asked) => !asked)).toBe(true);
});
