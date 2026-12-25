import type { ReactNode } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { Onboarding } from "@/lib/onboarding-api";
import { useAuthStore, useChatStore, useConversationStore } from "@/stores";
import type { User } from "@/types";
import type { ChatMessage } from "@/types/chat";
import { FirstRun } from "./first-run";
import { hasAnswered } from "./first-run-result";

const env = vi.hoisted(() => ({
  personal: false,
  search: "",
  gateway: true,
  profiles: [] as object[],
  createOrg: vi.fn(),
  switchOrg: vi.fn(),
  finish: vi.fn(),
  push: vi.fn(),
  upload: vi.fn(),
  mayInvite: true,
  prompt: null as { text: string; files?: unknown[] } | null,
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(env.search),
}));
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push: env.push }) }));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizations: () => ({
    activeOrg: { id: "org", name: "Northwind", is_personal: env.personal },
    createOrg: env.createOrg,
    switchOrg: env.switchOrg,
  }),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => env.mayInvite }),
}));
vi.mock("@/hooks/use-finish-setup", () => ({
  useFinishSetup: () => ({ ready: true, pending: false, finish: env.finish }),
}));
vi.mock("@/hooks/use-model-providers", () => ({
  useModelProfiles: () => ({ profiles: env.profiles, loaded: true }),
}));
vi.mock("@/hooks/use-subscription-accounts", () => ({
  useSubscriptionAccounts: () => ({ accounts: { data: { enabled: env.gateway } } }),
}));
vi.mock("@/lib/file-api", () => ({ uploadFile: env.upload }));
vi.mock("@/components/branding/branding-provider", () => ({
  useBranding: () => ({ appName: "AgenticOS" }),
}));
vi.mock("@/components/branding/brand-mark", () => ({ BrandMark: () => null }));
vi.mock("./start-language", () => ({ StartLanguage: () => null }));
// The answer is read from the page-wide store the tests fill.
vi.mock("@/stores/chat-scope", () => ({
  ChatScope: ({ children }: { children: ReactNode }) => children,
}));
vi.mock("@/components/icons/custom-icons", () => ({
  CustomIconsProvider: ({ children }: { children: ReactNode }) => children,
}));
vi.mock("@/components/providers/currency-provider", () => ({
  CurrencyProvider: ({ children }: { children: ReactNode }) => children,
}));
vi.mock("@/components/model-source/model-source", () => ({
  ModelSource: ({
    first,
    onReady,
  }: {
    first: string;
    onReady: (profile: object, name: string) => void;
  }) => <button onClick={() => onReady({ id: "p1" }, "ChatGPT")}>{`connect ${first}`}</button>,
}));
vi.mock("@/components/chat/chat-container", () => ({
  ChatContainer: ({
    prompt,
    aboveComposer,
  }: {
    prompt: { text: string };
    aboveComposer: ReactNode;
  }) => {
    env.prompt = prompt;
    return <div data-testid="chat">{aboveComposer}</div>;
  },
}));

const data = { organization_id: "org", agents: [], scopes: [] } as unknown as Onboarding;
const answer = (extra: Partial<ChatMessage> = {}) =>
  ({ id: "m", role: "assistant", content: "Lumen is cheaper.", ...extra }) as ChatMessage;

beforeEach(() => {
  vi.clearAllMocks();
  Object.assign(env, {
    personal: false,
    search: "",
    gateway: true,
    profiles: [],
    mayInvite: true,
    prompt: null,
  });
  env.finish.mockResolvedValue({ agentId: "agenticos", closedSignup: true });
  env.upload.mockImplementation(async (file: File) => ({ id: file.name }));
  env.createOrg.mockResolvedValue({ id: "created" });
  useAuthStore.setState({ user: { id: "owner", is_app_admin: true } as User });
  useChatStore.setState({ messages: [] });
  useConversationStore.setState({ currentConversationId: null });
});

it("goes from a source to a connected model and a real task", async () => {
  const user = userEvent.setup();
  render(<FirstRun data={data} />);
  const [subscription, key] = screen.getAllByRole("radio");
  expect(subscription).toBeChecked();
  await user.click(key!);
  await user.click(screen.getByRole("button", { name: "Next" }));
  await user.click(screen.getByRole("button", { name: "connect key" }));

  expect(screen.getByRole("status")).toHaveTextContent("ChatGPT is connected");
  await user.click(screen.getByRole("button", { name: "Use examples" }));
  expect(await screen.findByTestId("chat")).toBeInTheDocument();
  expect(env.finish).toHaveBeenCalledWith({ id: "p1" });
  expect(env.upload).toHaveBeenCalledTimes(2);
  expect(env.prompt?.files).toHaveLength(2);
  // Nothing is claimed before the agent has answered.
  expect(screen.queryByText("It works. What next?")).toBeNull();
});

it("offers what comes next once the agent has answered, inviting only to who may", async () => {
  env.search = "start-step=first.task";
  useChatStore.setState({ messages: [answer()] });
  const user = userEvent.setup();
  const own = () => screen.getByRole("textbox", { name: "Or write your own task" });
  const { unmount } = render(<FirstRun data={data} />);
  await user.type(own(), "Plan it{Enter}");
  expect(await screen.findByText("It works. What next?")).toBeInTheDocument();
  expect(env.prompt?.text).toBe("Plan it");
  expect(screen.getByRole("link", { name: "Invite the team" })).toBeInTheDocument();
  expect(screen.getByText(/New accounts join by invitation/)).toBeInTheDocument();
  unmount();

  env.mayInvite = false;
  render(<FirstRun data={data} />);
  await user.type(own(), "Again{Enter}");
  await screen.findByText("It works. What next?");
  expect(screen.queryByRole("link", { name: "Invite the team" })).toBeNull();
});

it("keeps the task on screen and says why when setup cannot be finished", async () => {
  env.search = "start-step=first.task";
  env.finish.mockRejectedValue(new Error("Network down"));
  render(<FirstRun data={data} />);
  await userEvent.click(screen.getByRole("button", { name: /Try it: Break down/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Network down");
  expect(screen.queryByTestId("chat")).toBeNull();
});

it("offers no sign-in where the deployment has none, and a model it already has", async () => {
  env.gateway = false;
  env.profiles = [
    { id: "p2", label: "Qwen", model: "qwen3", provider: "ollama", chat_capable: true },
  ];
  render(<FirstRun data={data} />);
  expect(screen.getAllByRole("radio")).toHaveLength(2);
  expect(screen.queryByRole("button", { name: "Skip for now" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /^Use / }));
  expect(screen.getByRole("heading", { name: "Let's try it on a real task" })).toBeInTheDocument();
});

it("leaves for the chat when the model is skipped, with setup recorded", async () => {
  render(<FirstRun data={data} />);
  await userEvent.click(screen.getByRole("button", { name: "Skip for now" }));
  expect(env.finish).toHaveBeenCalledWith(null);
  expect(env.push).toHaveBeenCalledWith(expect.stringMatching(/^\/chat/));
});

it("names the company first for an owner without one", async () => {
  env.personal = true;
  const user = userEvent.setup();
  render(<FirstRun data={data} />);
  const name = screen.getByRole("textbox", { name: "Company name" });
  await user.type(name, "ada@northwind.com{Enter}");
  expect(screen.getByRole("alert")).toHaveTextContent(/email address/);
  expect(env.createOrg).not.toHaveBeenCalled();
  await user.clear(name);
  await user.type(name, " Northwind   Labs{Enter}");
  expect(env.createOrg).toHaveBeenCalledWith({ name: "Northwind Labs" }, { announce: false });
  expect(env.switchOrg).toHaveBeenCalledWith("created");
});

it("carries on without a company, and asks an organization's administrator for none", async () => {
  env.personal = true;
  const { unmount } = render(<FirstRun data={data} />);
  await userEvent.click(screen.getByRole("button", { name: "It's just me" }));
  expect(screen.getByRole("radiogroup")).toBeInTheDocument();
  unmount();

  useAuthStore.setState({ user: { id: "admin", is_app_admin: false } as User });
  render(<FirstRun data={data} />);
  expect(screen.queryByRole("textbox", { name: "Company name" })).toBeNull();
  expect(screen.getByRole("radiogroup")).toBeInTheDocument();
});

it.each([
  ["nothing yet", []],
  ["an answer still being written", [answer({ isStreaming: true })]],
  ["a failed run", [answer({ runFailed: true })]],
  ["an empty answer", [answer({ content: " " })]],
  ["the question alone", [answer({ role: "user" })]],
])("takes %s for no answer", (_, messages) => {
  expect(hasAnswered(messages)).toBe(false);
});
