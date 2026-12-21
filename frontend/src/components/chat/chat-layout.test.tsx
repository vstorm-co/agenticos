import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { SubscriptionAccount } from "@/lib/subscription-accounts-api";
import { useThemeStore } from "@/stores/theme-store";
import { ChatComposerControls, ChatLayout, ComposerModel } from "./chat-layout";
import { ChatComposerMenu } from "./chat-composer-menu";

const state = vi.hoisted(() => ({
  override: "chosen" as string | null,
  hasDefault: true,
  provider: "openai",
  model: "gpt-test",
  accounts: [] as SubscriptionAccount[],
  project: "p1" as string | null,
  phone: false,
  subscriptions: vi.fn(),
  update: vi.fn(),
}));
vi.mock("@/hooks/use-saved-chat-controls", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-saved-chat-controls")>()),
  useSavedChatControls: () => ({ modelProfileId: state.override, update: state.update }),
}));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizationList: () => ({ data: [] }),
  serverFallbackOrg: () => null,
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
  useConversationStore: (
    select: (value: { currentConversationId: string; pendingProjectId: null }) => unknown,
  ) => select({ currentConversationId: "c1", pendingProjectId: null }),
}));
vi.mock("@/hooks/use-projects", () => ({
  useProjectOfConversation: () => ({ data: state.project }),
}));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => state.phone }));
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
  state.project = "p1";
  state.phone = false;
  vi.clearAllMocks();
});

const openModel = () => userEvent.click(screen.getByRole("button", { name: "Model" }));

it("updates the font of an open conversation without replacing its content", () => {
  useThemeStore.setState({ chatFont: "sans" });
  const { container } = render(
    <ChatLayout>
      <p>Reply</p>
    </ChatLayout>,
  );
  const reply = screen.getByText("Reply");
  const root = container.querySelector<HTMLElement>("[data-chat-layout]");
  expect(root?.style.getPropertyValue("--chat-answer-font")).toBe("var(--font-body)");
  act(() => useThemeStore.getState().setChatFont("serif"));
  expect(root?.style.getPropertyValue("--chat-answer-font")).toBe("var(--font-reading)");
  act(() => useThemeStore.getState().setChatFont("mono"));
  expect(root?.style.getPropertyValue("--chat-answer-font")).toBe("var(--font-mono)");
  expect(screen.getByText("Reply")).toBe(reply);
  act(() => useThemeStore.getState().setChatFont("sans"));
});

it("names the model and its provider on the button that opens the library", async () => {
  render(<ComposerModel />);
  const button = screen.getByRole("button", { name: "Model" });
  expect(button).toHaveAccessibleDescription("gpt-test OpenAI");
  expect(button).toHaveAttribute("title", "gpt-test · OpenAI");
  await openModel();
  expect(screen.getByRole("dialog", { name: "Model" })).toHaveTextContent("Model catalog");
  expect(button).not.toHaveAttribute("title");
  expect(state.subscriptions).toHaveBeenCalledWith({ enabled: false });
});

it("restores the agent model, persists the cleared override and closes the panel", async () => {
  const onChange = vi.fn();
  render(<ComposerModel onModelProfileChange={onChange} />);
  await openModel();
  const restore = screen.getByRole("button", { name: "Back to the agent's own model" });
  expect(
    restore.compareDocumentPosition(screen.getByText("Model catalog")) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(restore).toHaveAttribute("title", "Back to the agent's own model");
  await userEvent.click(restore);
  expect(state.update).toHaveBeenCalledWith({ modelProfileId: null });
  expect(onChange).toHaveBeenCalledWith(null);
  expect(screen.queryByRole("dialog", { name: "Model" })).not.toBeInTheDocument();
});

it("closes without changing the model, and keeps the search's Escape to itself", async () => {
  render(<ComposerModel />);
  await openModel();
  screen.getByRole("textbox", { name: "Fixture model search" }).focus();
  await userEvent.keyboard("{Escape}");
  expect(screen.getByText("Model catalog")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByText("Model catalog")).not.toBeInTheDocument();
  expect(state.update).not.toHaveBeenCalled();
});

it("focuses the panel on open, so its close button shows no focus ring", async () => {
  render(<ComposerModel />);
  await openModel();
  expect(screen.getByRole("dialog", { name: "Model" })).toHaveFocus();
  expect(screen.getByRole("button", { name: "Close" })).not.toHaveFocus();
});

it.each(["no override", "no agent model"])(
  "does not offer an ineffective restore: %s",
  async (reason) => {
    if (reason === "no override") state.override = null;
    else state.hasDefault = false;
    render(<ComposerModel />);
    await openModel();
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
  render(<ComposerModel />);
  const button = screen.getByRole("button", { name: "Model" });
  expect(button).toHaveAccessibleDescription("claude-sonnet-test selected@example.com");
  expect(button).not.toHaveTextContent("account-");
  expect(button).not.toHaveTextContent("other@example.com");
  expect(state.update).not.toHaveBeenCalled();
});

it("uses a readable subscription description while account details are unavailable", () => {
  state.provider = "subscription_accounts";
  state.model = "account-0123456789abcdef01234567/gpt-test";
  render(<ComposerModel />);
  expect(screen.getByRole("button", { name: "Model" })).toHaveAccessibleDescription(
    "gpt-test Your subscriptions",
  );
});

it("separates optional coding accounts from the tools and files section, both folded", async () => {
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
  // Folded until asked for: an open section came back open every time the panel did.
  expect(files).not.toHaveAttribute("open");
  expect(accounts).not.toHaveAttribute("open");
  expect(accounts).not.toBe(files);
  const summary = accounts?.querySelector("summary");
  expect(summary).toBeTruthy();
  if (summary) await userEvent.click(summary);
  expect(accounts).toHaveAttribute("open");
});

const quarterly = {
  title: "Quarterly plan",
  status: "in_progress" as const,
  actions: (close: () => void, phone: boolean) => (
    <button type="button" onClick={close}>
      {phone ? "Fixture sheet action" : "Fixture action"}
    </button>
  ),
};

it("heads the panel with the chat, its actions first and what it used last", async () => {
  render(
    <ChatComposerControls
      desktop={false}
      harnesses={[]}
      agentCapabilities={["sandbox"]}
      conversation={quarterly}
      usageSlot={<p>Fixture readings</p>}
      usageSummary="1.8% · $0.0046"
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Chat controls" }));
  const panel = screen.getByRole("dialog", { name: "Chat controls" });
  expect(within(panel).getByRole("heading", { name: "Quarterly plan" })).toBeVisible();
  const actions = within(panel).getByRole("button", { name: "Fixture action" });
  // A closed row like the others, saying the two figures that matter.
  const row = within(panel).getByText("Usage").closest("summary")!;
  expect(row).toHaveTextContent("1.8% · $0.0046");
  expect(row.closest("details")).not.toHaveAttribute("open");
  await userEvent.click(row);
  const usage = within(panel).getByRole("region", { name: "Usage" });
  expect(usage).toHaveTextContent("Fixture readings");
  const workspace = within(panel).getByText("Project workspace summary");
  expect(
    actions.compareDocumentPosition(workspace) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(workspace.compareDocumentPosition(usage) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(within(panel).queryByText("Changes are saved automatically")).not.toBeInTheDocument();

  // An action that opens a dialog closes the panel first, so nothing covers it.
  await userEvent.click(actions);
  expect(screen.queryByRole("dialog", { name: "Chat controls" })).not.toBeInTheDocument();
});

it("keeps the generic heading without a conversation, and no workspace outside a project", async () => {
  state.project = null;
  render(<ChatComposerControls desktop={false} harnesses={[]} agentCapabilities={["sandbox"]} />);
  await userEvent.click(screen.getByRole("button", { name: "Chat controls" }));
  const panel = screen.getByRole("dialog", { name: "Chat controls" });
  expect(within(panel).getByRole("heading", { name: "Chat controls" })).toBeVisible();
  expect(within(panel).queryByText("Project workspace summary")).not.toBeInTheDocument();
});

it("opens a phone sheet with settings and usage collapsed", async () => {
  state.phone = true;
  render(
    <ChatComposerControls
      floating
      desktop={false}
      harnesses={[]}
      agentCapabilities={["sandbox"]}
      conversation={quarterly}
      usageSlot={<p>Fixture readings</p>}
      attention
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Chat controls" }));
  const sheet = screen.getByRole("dialog", { name: "Quarterly plan" });
  const settings = within(sheet).getByText("Settings");
  const usage = within(sheet).getByText("Usage");
  expect(settings.closest("details")).not.toHaveAttribute("open");
  expect(usage.closest("details")).not.toHaveAttribute("open");
  expect(usage.closest("summary")).toHaveAccessibleName("Usage - near a limit");
  await userEvent.click(settings);
  expect(settings.closest("details")).toHaveAttribute("open");
  await userEvent.click(within(sheet).getByText("Tools & files"));
  expect(within(sheet).getByText("Project workspace summary")).toBeVisible();
  await userEvent.click(usage);
  expect(usage.closest("details")).toHaveAttribute("open");
  expect(within(sheet).getByRole("region", { name: "Usage" })).toHaveTextContent(
    "Fixture readings",
  );
  await userEvent.click(within(sheet).getByRole("button", { name: "Fixture sheet action" }));
  expect(screen.queryByRole("dialog", { name: "Quarterly plan" })).not.toBeInTheDocument();
});

it("labels the phone model control once when the agent has no published model", () => {
  state.override = null;
  state.hasDefault = false;
  render(<ComposerModel inMenu />);
  expect(screen.getByRole("button", { name: "Model" }).textContent).toBe("Model");
});

it("keeps the model library usable inside a phone menu", async () => {
  state.phone = true;
  const onChange = vi.fn();
  render(<ComposerModel inMenu onModelProfileChange={onChange} />);
  const modelButton = screen.getByRole("button", { name: "Model" });
  await userEvent.click(modelButton);
  const library = screen.getByRole("dialog", { name: "Model" });
  expect(await within(library).findByText("Model catalog")).toBeInTheDocument();
  await userEvent.click(
    within(library).getByRole("button", { name: "Back to the agent's own model" }),
  );
  expect(state.update).toHaveBeenCalledWith({ modelProfileId: null });
  expect(onChange).toHaveBeenCalledExactlyOnceWith(null);
  expect(screen.queryByRole("dialog", { name: "Model" })).not.toBeInTheDocument();
  expect(modelButton).toHaveFocus();
});

it("returns from the model sheet to the open attachment menu without changing the model", async () => {
  state.phone = true;
  const user = userEvent.setup();
  render(
    <ChatComposerMenu actions={[]}>
      <ComposerModel inMenu />
    </ChatComposerMenu>,
  );
  const plus = screen.getByRole("button", { name: "Add to message" });
  await user.click(plus);
  const model = screen.getByRole("button", { name: "Model" });
  await user.click(model);
  expect(screen.getByRole("dialog", { name: "Model" })).toHaveAttribute("data-side", "bottom");
  expect(document.getElementsByClassName("bg-black/40")).toHaveLength(1);
  await user.click(await screen.findByRole("textbox", { name: "Fixture model search" }));
  await user.keyboard("{Escape}");
  await user.click(screen.getByRole("button", { name: "Back" }));
  expect(state.update).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog", { name: "Add to message" })).toBeVisible();
  expect(model).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(plus).toHaveFocus();
});

it("offers the workspace as the phone sheet's first row, closing the sheet to open it", async () => {
  state.phone = true;
  const openWorkspace = vi.fn();
  render(
    <ChatComposerControls
      floating
      desktop={false}
      harnesses={[]}
      conversation={quarterly}
      onOpenWorkspace={openWorkspace}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Chat controls" }));
  const sheet = screen.getByRole("dialog", { name: "Quarterly plan" });
  const workspace = within(sheet).getByRole("button", { name: "Workspace" });
  expect(
    workspace.compareDocumentPosition(
      within(sheet).getByRole("button", { name: "Fixture sheet action" }),
    ) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  await userEvent.click(workspace);
  expect(openWorkspace).toHaveBeenCalledOnce();
  expect(screen.queryByRole("dialog", { name: "Quarterly plan" })).not.toBeInTheDocument();
});

it("marks the menu while a reading is near its limit, and leaves out readings it does not have", async () => {
  const { rerender } = render(<ChatComposerControls desktop={false} harnesses={[]} />);
  expect(screen.queryByTestId("usage-attention")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Chat controls" }));
  expect(screen.queryByRole("region", { name: "Usage" })).toBeNull();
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
  await userEvent.click(within(panel).getByText("Usage"));
  expect(within(panel).getByText("Context used: fixture")).toBeVisible();
  await userEvent.click(within(panel).getByText("Tools & files"));
  expect(within(panel).getByText("Project workspace summary")).toBeVisible();
  await userEvent.click(within(panel).getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog", { name: "Chat controls" })).not.toBeInTheDocument();
  expect(trigger).toHaveFocus();
  expect(trigger).toHaveAttribute("title", "Chat controls");
  expect(state.update).not.toHaveBeenCalled();
});
