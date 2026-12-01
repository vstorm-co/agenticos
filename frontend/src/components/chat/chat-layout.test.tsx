import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { SubscriptionAccount } from "@/lib/subscription-accounts-api";
import { ChatComposerControls } from "./chat-layout";

const state = vi.hoisted(() => ({
  override: "chosen" as string | null,
  hasDefault: true,
  provider: "openai",
  model: "gpt-test",
  accounts: [] as SubscriptionAccount[],
  subscriptions: vi.fn(),
  update: vi.fn(),
}));
vi.mock("@/hooks/use-saved-chat-controls", () => ({
  useSavedChatControls: () => ({ modelProfileId: state.override, update: state.update }),
}));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: () => true, isLoading: false }),
  useModelProviders: () => ({
    profiles: [{ id: "chosen", provider: state.provider, model: state.model }],
    catalog: [{ id: "openai", name: "OpenAI" }],
  }),
  useProviderModels: () => ({ models: [] }),
}));
vi.mock("@/hooks/use-subscription-accounts", () => ({
  useSubscriptionAccounts: (options: { enabled: boolean }) => {
    state.subscriptions(options);
    return { accounts: { data: { items: state.accounts } } };
  },
}));
vi.mock("@/hooks/use-agents", () => ({
  useAgents: () => ({
    agents: [
      {
        id: "agent",
        published_model: state.hasDefault ? { provider: "anthropic", model: "claude-test" } : null,
      },
    ],
  }),
}));
vi.mock("@/stores", () => ({
  useAgentSelectionStore: (select: (value: { selectedAgentId: string }) => unknown) =>
    select({ selectedAgentId: "agent" }),
}));
vi.mock("./chat-approval-selector", () => ({
  ChatApprovalSelector: ({ disabled }: { disabled: boolean }) => (
    <button disabled={disabled}>Fixture approval settings</button>
  ),
}));
vi.mock("./chat-model-picker", () => ({
  ChatModelPicker: () => (
    <>
      <p>Model catalog</p>
      <div data-model-search>
        <input aria-label="Fixture model search" />
      </div>
    </>
  ),
}));
vi.mock("@/components/icons/model-icon", () => ({ ModelIcon: () => null }));
vi.mock("./work-on", () => ({
  WorkOn: () => <p>Project workspace summary</p>,
  ConversationNotifications: () => null,
}));
vi.mock("./your-connections", () => ({ YourConnections: () => null }));
vi.mock("./remembered-approvals", () => ({ RememberedApprovals: () => null }));
vi.mock("@/components/settings/coding-accounts", () => ({
  PersonalCodingAccount: ({ harness }: { harness: string }) => <p>{harness}</p>,
}));
beforeEach(() => {
  state.override = "chosen";
  state.hasDefault = true;
  state.provider = "openai";
  state.model = "gpt-test";
  state.accounts = [];
  vi.clearAllMocks();
});
it("restores the agent model, persists the cleared override and closes the picker", async () => {
  const onChange = vi.fn();
  render(<ChatComposerControls desktop={false} harnesses={[]} onModelProfileChange={onChange} />);
  await userEvent.click(screen.getByRole("button", { name: "Model" }));
  const restore = screen.getByRole("button", { name: "Back to the agent's own model" });
  expect(
    restore.compareDocumentPosition(screen.getByText("Model catalog")) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  await userEvent.click(restore);
  expect(state.update).toHaveBeenCalledWith({ modelProfileId: null });
  expect(onChange).toHaveBeenCalledWith(null);
  expect(screen.queryByText("Model catalog")).not.toBeInTheDocument();
});
it("lets inline model search handle Escape before the parent picker closes", async () => {
  render(<ChatComposerControls desktop={false} harnesses={[]} />);
  await userEvent.click(screen.getByRole("button", { name: "Model" }));
  await userEvent.click(screen.getByRole("textbox", { name: "Fixture model search" }));
  await userEvent.keyboard("{Escape}");
  expect(screen.getByText("Model catalog")).toBeVisible();
  screen.getByRole("button", { name: "Close" }).focus();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByText("Model catalog")).not.toBeInTheDocument();
});
it.each(["no override", "no agent model"])(
  "does not offer an ineffective restore: %s",
  async (reason) => {
    if (reason === "no override") state.override = null;
    else state.hasDefault = false;
    render(<ChatComposerControls desktop={false} harnesses={[]} />);
    await userEvent.click(screen.getByRole("button", { name: "Model" }));
    expect(
      screen.queryByRole("button", { name: "Back to the agent's own model" }),
    ).not.toBeInTheDocument();
  },
);

it("shows the provider alongside the model without loading personal accounts for an API model", () => {
  render(<ChatComposerControls desktop={false} harnesses={[]} />);
  expect(screen.getByRole("button", { name: "Model" })).toHaveAccessibleDescription(
    "gpt-test OpenAI",
  );
  expect(state.subscriptions).toHaveBeenCalledWith({ enabled: false });
});
it("identifies the selected subscription account without exposing its routing id", () => {
  state.provider = "subscription_accounts";
  state.model = "account-0123456789abcdef01234567/claude-sonnet-test";
  state.accounts = [
    {
      name: "other",
      model_prefix: "account-other",
      provider: "claude",
      email: "other@example.com",
      label: null,
      status: null,
      disabled: false,
      unavailable: false,
    },
    {
      name: "internal-account-name",
      model_prefix: "account-0123456789abcdef01234567",
      provider: "claude",
      email: "selected@example.com",
      label: null,
      status: null,
      disabled: false,
      unavailable: false,
    },
  ];
  render(<ChatComposerControls desktop={false} harnesses={[]} />);
  const trigger = screen.getByRole("button", { name: "Model" });
  expect(trigger).toHaveAccessibleDescription("claude-sonnet-test selected@example.com");
  expect(trigger).not.toHaveTextContent("account-");
  expect(trigger).not.toHaveTextContent("other@example.com");
  expect(state.update).not.toHaveBeenCalled();
});
it("uses a readable subscription description while account details are unavailable", () => {
  state.provider = "subscription_accounts";
  state.model = "account-0123456789abcdef01234567/gpt-test";
  render(<ChatComposerControls desktop={false} harnesses={[]} />);
  expect(screen.getByRole("button", { name: "Model" })).toHaveAccessibleDescription(
    "gpt-test Your subscriptions",
  );
});

it("separates optional coding accounts from the open tools and files section", async () => {
  render(
    <ChatComposerControls
      settingsOnly
      desktop={false}
      harnesses={["claude_code", "codex"]}
      agentCapabilities={["sandbox", "projects"]}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Chat controls" }));
  const files = screen.getByText("Project workspace summary").closest("details");
  const accounts = screen.getByText("claude_code").closest("details");
  expect(files).toHaveAttribute("open");
  expect(accounts).not.toHaveAttribute("open");
  expect(accounts).not.toBe(files);
  const summary = accounts?.querySelector("summary");
  expect(summary).toBeTruthy();
  if (summary) await userEvent.click(summary);
  expect(accounts).toHaveAttribute("open");
});

it("keeps model, approval and context controls behind the floating entry point", async () => {
  render(
    <ChatComposerControls
      floating
      settingsOnly
      approvalDisabled
      desktop={false}
      harnesses={[]}
      usageSlot={<p>Context used: fixture</p>}
    />,
  );
  expect(screen.queryByRole("button", { name: "Model" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Chat controls" }));
  expect(screen.getByRole("button", { name: "Model" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Fixture approval settings" })).toBeDisabled();
  expect(screen.getByText("Context used: fixture")).toBeVisible();
  expect(state.update).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Model" }));
  expect(screen.getByText("Model catalog")).toBeVisible();
  const reset = screen.getByRole("button", { name: "Back to the agent's own model" });
  expect(reset).toHaveAttribute("title", "Back to the agent's own model");
  expect(reset.querySelector("span")).toHaveClass("hidden", "sm:inline");
});

it("restores the settings entry point after closing without changing saved preferences", async () => {
  render(
    <ChatComposerControls
      floating
      settingsOnly
      desktop={false}
      harnesses={["codex"]}
      agentCapabilities={["sandbox"]}
      usageSlot={<div>Context used: fixture</div>}
    />,
  );
  const trigger = screen.getByRole("button", { name: "Chat controls" });
  expect(trigger).toHaveAttribute("title", "Chat controls");
  await userEvent.click(trigger);
  expect(trigger).not.toHaveAttribute("title");
  const panel = screen.getByRole("dialog", { name: "Chat controls" });
  expect(within(panel).getByRole("button", { name: "Model" })).toBeVisible();
  expect(within(panel).getByText("Context used: fixture")).toBeVisible();
  expect(within(panel).getByText("Project workspace summary")).toBeVisible();
  await userEvent.click(within(panel).getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog", { name: "Chat controls" })).not.toBeInTheDocument();
  expect(trigger).toHaveFocus();
  expect(trigger).toHaveAttribute("title", "Chat controls");
  expect(state.update).not.toHaveBeenCalled();
});

it("suppresses a model trigger's native tooltip while its picker is open", async () => {
  render(<ChatComposerControls desktop={false} harnesses={[]} />);
  const trigger = screen.getByRole("button", { name: "Model" });
  expect(trigger).toHaveAttribute("title", "gpt-test · OpenAI");
  await userEvent.click(trigger);
  expect(trigger).not.toHaveAttribute("title");
  screen.getByRole("button", { name: "Close" }).focus();
  await userEvent.keyboard("{Escape}");
  expect(trigger).toHaveAttribute("title", "gpt-test · OpenAI");
  expect(trigger).toHaveFocus();
});
