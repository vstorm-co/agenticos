import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { SubscriptionAccount } from "@/lib/subscription-accounts-api";
import { ChatComposerControls, ComposerAnswerer } from "./chat-layout";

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
// The picker's own list and popover are covered in agent-picker.test.tsx; here
// it only has to show what the composer hands it.
vi.mock("./agent-picker", () => ({
  AgentPicker: ({
    detail,
    footer,
    view,
    open,
    onOpenChange,
  }: {
    detail?: string;
    footer?: ReactNode;
    view?: ReactNode;
    open?: boolean;
    onOpenChange?: (open: boolean) => void;
  }) => (
    <>
      <button type="button" onClick={() => onOpenChange?.(!open)}>
        Fixture answerer{detail ? ` · ${detail}` : ""}
      </button>
      {open && (
        <div role="dialog" aria-label="Answerer">
          {view ?? (
            <>
              <p>Fixture agents</p>
              {footer}
            </>
          )}
        </div>
      )}
    </>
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

const openModelStep = async () => {
  await userEvent.click(screen.getByRole("button", { name: /Fixture answerer/ }));
  await userEvent.click(screen.getByRole("button", { name: "Model: gpt-test" }));
};

it("names the model beside the agent, and its provider under it in the panel", async () => {
  render(<ComposerAnswerer />);
  expect(screen.getByRole("button", { name: "Fixture answerer · gpt-test" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: /Fixture answerer/ }));
  expect(screen.getByText("Fixture agents")).toBeVisible();
  expect(screen.getByRole("button", { name: "Model: gpt-test" })).toHaveAccessibleDescription(
    "OpenAI",
  );
  expect(state.subscriptions).toHaveBeenCalledWith({ enabled: false });
});

it("restores the agent model, persists the cleared override and closes the panel", async () => {
  const onChange = vi.fn();
  render(<ComposerAnswerer onModelProfileChange={onChange} />);
  await openModelStep();
  const restore = screen.getByRole("button", { name: "Back to the agent's own model" });
  expect(
    restore.compareDocumentPosition(screen.getByText("Model catalog")) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(restore).toHaveAttribute("title", "Back to the agent's own model");
  await userEvent.click(restore);
  expect(state.update).toHaveBeenCalledWith({ modelProfileId: null });
  expect(onChange).toHaveBeenCalledWith(null);
  expect(screen.queryByRole("dialog", { name: "Answerer" })).not.toBeInTheDocument();
});

it("steps back to the agents, and opens on them again after closing from the model", async () => {
  render(<ComposerAnswerer />);
  await openModelStep();
  await userEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(screen.getByText("Fixture agents")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Model: gpt-test" }));
  await userEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByText("Model catalog")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /Fixture answerer/ }));
  expect(screen.getByText("Fixture agents")).toBeVisible();
  expect(state.update).not.toHaveBeenCalled();
});

it.each(["no override", "no agent model"])(
  "does not offer an ineffective restore: %s",
  async (reason) => {
    if (reason === "no override") state.override = null;
    else state.hasDefault = false;
    render(<ComposerAnswerer />);
    await userEvent.click(screen.getByRole("button", { name: /Fixture answerer/ }));
    await userEvent.click(screen.getByRole("button", { name: /^Model/ }));
    expect(
      screen.queryByRole("button", { name: "Back to the agent's own model" }),
    ).not.toBeInTheDocument();
  },
);

it("identifies the selected subscription account without exposing its routing id", async () => {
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
  render(<ComposerAnswerer />);
  const chip = screen.getByRole("button", { name: "Fixture answerer · claude-sonnet-test" });
  expect(chip).not.toHaveTextContent("account-");
  await userEvent.click(chip);
  const row = screen.getByRole("button", { name: "Model: claude-sonnet-test" });
  expect(row).toHaveAccessibleDescription("selected@example.com");
  expect(row).not.toHaveTextContent("other@example.com");
  expect(state.update).not.toHaveBeenCalled();
});

it("uses a readable subscription description while account details are unavailable", async () => {
  state.provider = "subscription_accounts";
  state.model = "account-0123456789abcdef01234567/gpt-test";
  render(<ComposerAnswerer />);
  await userEvent.click(screen.getByRole("button", { name: /Fixture answerer/ }));
  expect(screen.getByRole("button", { name: "Model: gpt-test" })).toHaveAccessibleDescription(
    "Your subscriptions",
  );
});

it("separates optional coding accounts from the open tools and files section", async () => {
  render(
    <ChatComposerControls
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

it("puts the conversation's actions first and what it used last", async () => {
  render(
    <ChatComposerControls
      desktop={false}
      harnesses={[]}
      agentCapabilities={["sandbox"]}
      conversationSlot={<p>Fixture conversation actions</p>}
      usageSlot={<p>Fixture readings</p>}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Chat controls" }));
  const panel = screen.getByRole("dialog", { name: "Chat controls" });
  const actions = within(panel).getByText("Fixture conversation actions");
  const usage = within(panel).getByRole("region", { name: "Usage of this conversation" });
  expect(usage).toHaveTextContent("Fixture readings");
  const workspace = within(panel).getByText("Project workspace summary");
  expect(
    actions.compareDocumentPosition(workspace) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(workspace.compareDocumentPosition(usage) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(within(panel).queryByText("Changes are saved automatically")).not.toBeInTheDocument();
});

it("marks the menu while a reading is near its limit, and leaves out readings it does not have", async () => {
  const { rerender } = render(<ChatComposerControls desktop={false} harnesses={[]} />);
  expect(screen.queryByTestId("usage-attention")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Chat controls" }));
  expect(screen.queryByRole("region", { name: "Usage of this conversation" })).toBeNull();
  rerender(<ChatComposerControls attention desktop={false} harnesses={[]} />);
  expect(screen.getByTestId("usage-attention")).toBeInTheDocument();
});

it("restores the menu's entry point after closing without changing saved preferences", async () => {
  render(
    <ChatComposerControls
      floating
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
  expect(within(panel).getByText("Context used: fixture")).toBeVisible();
  expect(within(panel).getByText("Project workspace summary")).toBeVisible();
  await userEvent.click(within(panel).getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog", { name: "Chat controls" })).not.toBeInTheDocument();
  expect(trigger).toHaveFocus();
  expect(trigger).toHaveAttribute("title", "Chat controls");
  expect(state.update).not.toHaveBeenCalled();
});
