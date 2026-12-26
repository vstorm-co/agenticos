import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { Onboarding } from "@/lib/onboarding-api";
import { useAuthStore } from "@/stores";
import type { User } from "@/types";
import { StartQuickSetup } from "./start-quick-setup";
import { StartQuickReview } from "./start-quick-summary";

const env = vi.hoisted(() => ({
  personal: true,
  search: "",
  createOrg: vi.fn(),
  switchOrg: vi.fn(),
  saveExperience: vi.fn(),
  navigation: null as string[] | null,
  profiles: [] as {
    id: string;
    label: string;
    chat_capable?: boolean;
    signs_in?: boolean;
    fallback_profile_ids?: string[];
  }[],
  accounts: [] as { name: string; provider: string; disabled: boolean; unavailable: boolean }[],
  push: vi.fn(),
  saveStart: vi.fn(),
  prepare: vi.fn(),
  saveControls: vi.fn(),
  savedModel: null as string | null,
  localAgents: [] as { name: string; signed_in: boolean | null }[],
  settings: {} as Record<string, unknown>,
  patchSettings: vi.fn(),
  saveScope: vi.fn(),
  canManageOrg: true,
  invitations: [] as { status: string; email: string | null }[],
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(env.search),
  usePathname: () => "/start",
  useParams: () => ({}),
  redirect: vi.fn(),
  permanentRedirect: vi.fn(),
}));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizations: () => ({
    activeOrg: env.personal
      ? { id: "personal", name: "Personal", is_personal: true }
      : { id: "company", name: "Northwind Labs", is_personal: false },
    createOrg: env.createOrg,
    switchOrg: env.switchOrg,
  }),
}));
vi.mock("@/components/branding/branding-provider", () => ({
  useBranding: () => ({ appName: "AgenticOS" }),
}));
vi.mock("@/components/branding/brand-mark", () => ({ BrandMark: () => null }));
vi.mock("@/components/chat/you-face", () => ({ YouFace: () => null }));
vi.mock("@/components/ui/avatar-face", () => ({ AvatarFace: () => null }));
vi.mock("./start-typed-message", () => ({
  StartTypedMessage: ({ message }: { message: string }) => <>{message}</>,
}));
vi.mock("@/hooks/use-console-experience", () => ({
  useConsoleExperience: () => ({
    data: {
      presentation: {
        preferences: { navigation: env.navigation },
        organization_navigation: ["dashboard", "chat", "agents", "workflows", "inbox"],
      },
    },
    save: { mutateAsync: env.saveExperience },
  }),
}));
vi.mock("@/hooks/use-choose-locale", () => ({ useChooseLocale: () => vi.fn() }));
const warmed = vi.hoisted(() => ({ providers: vi.fn(), tools: vi.fn() }));
vi.mock("@/hooks/use-model-providers", () => ({
  useModelProfiles: () => ({ profiles: env.profiles, loaded: true }),
  useProviderCatalog: warmed.providers,
}));
vi.mock("@/hooks/use-mcp-servers", () => ({ useMcpServers: warmed.tools }));
vi.mock("@/hooks/use-org-mcp-connections", () => ({
  useOrgMcpConnections: () => ({ connections: [], isLoading: false }),
}));
vi.mock("@/components/mcp/mcp-server-list", () => ({ McpServerList: () => null }));
vi.mock("./start-models", () => ({
  StartModels: ({ kind }: { kind: string }) => <p>{`${kind} model form`}</p>,
}));
vi.mock("./start-subscriptions", () => ({ StartSubscriptions: () => null }));
vi.mock("@/lib/locale-navigation", () => ({
  useRouter: () => ({ push: env.push, replace: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/start",
}));
vi.mock("@/hooks/use-start", () => ({
  useStart: () => ({
    save: { mutateAsync: env.saveStart },
    saveScope: { mutateAsync: vi.fn(), mutate: env.saveScope },
    prepare: { mutateAsync: env.prepare },
  }),
}));
vi.mock("@/hooks/use-saved-chat-controls", () => ({
  useSavedChatControls: () => ({ update: env.saveControls, modelProfileId: env.savedModel }),
}));
vi.mock("@/hooks/use-subscription-accounts", () => ({
  useSubscriptionAccounts: () => ({ accounts: { data: { items: env.accounts } } }),
}));
vi.mock("@/components/agents/subscription-model-form", () => ({
  SubscriptionModelForm: ({
    provider,
    onCreated,
  }: {
    provider: string;
    onCreated: (profile: { id: string }) => void;
  }) => (
    <button type="button" onClick={() => onCreated({ id: "claude-sonnet" })}>
      {`${provider} model form`}
    </button>
  ),
}));
vi.mock("@/hooks/use-deployment-settings", () => ({
  useDeploymentSettings: () => ({ settings: env.settings, isLoading: false }),
}));
vi.mock("@/lib/local-server", () => ({ isLoopbackAddress: () => false }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    can: (permission: string) => env.canManageOrg || !permission.startsWith("org:"),
  }),
}));
vi.mock("@/hooks/use-invitations", () => ({
  useInvitations: () => ({ invitations: env.invitations, isLoading: false }),
}));
vi.mock("@/components/teams", () => ({
  InviteMemberDialog: () => null,
  InviteLinkDialog: () => null,
}));
vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiClient: {
    get: vi.fn(async () => env.settings),
    patch: env.patchSettings,
  },
}));
vi.mock("@/hooks/use-desktop", () => ({
  useLocalAgents: () => ({ state: { data: env.localAgents } }),
}));

const data: Onboarding = {
  organization_id: "personal",
  organization_name: "Personal",
  goal: null,
  dismissed: false,
  completed: false,
  snoozed_until: null,
  has_activity: false,
  has_result: false,
  agents: [],
  setup_agent: null,
  can_prepare: false,
  can_configure_model: false,
  support_email: null,
  latest_conversation_id: null,
  latest_completed_at: null,
};

beforeEach(() => {
  vi.clearAllMocks();
  env.personal = true;
  env.search = "";
  env.navigation = null;
  env.profiles = [];
  env.accounts = [];
  env.savedModel = null;
  env.localAgents = [];
  env.createOrg.mockResolvedValue({ id: "created" });
  env.settings = {
    signup_mode: "open",
    require_mfa: false,
    default_organization_id: null,
    personal_organizations: true,
  };
  env.patchSettings.mockImplementation(async (_path: string, patch: Record<string, unknown>) => {
    env.settings = { ...env.settings, ...patch };
    return env.settings;
  });
  env.canManageOrg = true;
  env.invitations = [];
  useAuthStore.setState({
    user: { id: "owner", full_name: "Ola", is_app_admin: true, mfa_verified: true } as User,
  });
  // Saving updates the experience the conversation reads its answer back from.
  env.saveExperience.mockImplementation(
    async ({ console }: { console: { navigation: string[] | null } }) => {
      env.navigation = console.navigation;
    },
  );
});

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
const thread = () => screen.getByRole("log", { name: "Setup conversation" });
const box = () => screen.getByRole("textbox", { name: "Company name" });
const send = () => screen.getByRole("button", { name: "Send" });
/** The agent types for a moment before each question after the first. */
const question = (text: string | RegExp) => screen.findByText(text, undefined, { timeout: 3000 });

it("answers a 5,000-character paste by asking again, and sends nothing", async () => {
  env.search = "start-step=quick.company";
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Now your company: what is it called?");
  await user.click(box());
  await user.paste("x".repeat(5000));
  expect(screen.getByText("5000 / 128")).toBeVisible();
  await user.click(send());

  expect(
    within(thread()).getByText(
      "That's 5000 characters, and a company name can have at most 128. What's the short name you'd put on an invoice?",
    ),
  ).toBeVisible();
  expect(within(thread()).getByText(`${"x".repeat(140)}…`)).toBeVisible();
  expect(env.createOrg).not.toHaveBeenCalled();
  expect(box()).toHaveValue("");
});

it("keeps asking until the answer can name a company, then creates it", async () => {
  env.search = "start-step=quick.company";
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Now your company: what is it called?");
  expect(send()).toBeDisabled();
  await user.type(box(), "ada@northwind.com{Enter}");
  expect(within(thread()).getByText("ada@northwind.com")).toBeVisible();
  expect(within(thread()).getByText(/That looks like an email address/)).toBeVisible();
  await user.type(box(), "!!!{Enter}");
  expect(within(thread()).getByText(/there are no letters or digits in it/)).toBeVisible();
  expect(env.createOrg).not.toHaveBeenCalled();

  await user.type(box(), "  Northwind    Labs {Enter}");
  expect(env.createOrg).toHaveBeenCalledOnce();
  expect(env.createOrg).toHaveBeenCalledWith({ name: "Northwind Labs" }, { announce: false });
  expect(env.switchOrg).toHaveBeenCalledWith("created");
  expect(await question("Thanks. Who should be able to create an account here?")).toBeVisible();
});

it("moves the progress on as an accepted answer is sent, and back if the server refuses it", async () => {
  // The bar used to wait for the save while the thread already glided to the
  // answer, so the two moved apart.
  env.search = "start-step=quick.company";
  let refuse: (failure: Error) => void = () => {};
  env.createOrg.mockImplementation(
    () =>
      new Promise((_, reject) => {
        refuse = reject;
      }),
  );
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Now your company: what is it called?");
  const progress = () => screen.getByRole("progressbar", { name: "Setup progress" });
  await user.type(box(), "ada@northwind.com{Enter}");
  expect(progress()).toHaveAttribute("aria-valuenow", "3");

  await user.type(box(), "Northwind{Enter}");
  expect(progress()).toHaveAttribute("aria-valuetext", "Step 4 of 14: Deployment · Sign-up");

  await act(async () => refuse(new Error("An organization with this name already exists")));
  expect(progress()).toHaveAttribute("aria-valuenow", "3");
});

it("passes on the server's refusal as the agent's reply and stays on the question", async () => {
  env.search = "start-step=quick.company";
  env.createOrg.mockRejectedValue(new Error("An organization with this name already exists"));
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Now your company: what is it called?");
  await user.type(box(), "Northwind{Enter}");

  expect(
    await within(thread()).findByText(/I couldn't create the workspace with that name/),
  ).toBeVisible();
  expect(env.switchOrg).not.toHaveBeenCalled();
  expect(box()).toBeEnabled();
});

it("opens on the language, before any question has to be understood", async () => {
  render(<StartQuickSetup data={data} />, { wrapper });
  expect(
    within(thread()).getByText(/I'll set this up with you in a few quick questions/),
  ).toBeVisible();
  expect(await question("First: which language should we use?")).toBeVisible();
  expect(screen.getByRole("progressbar", { name: "Setup progress" })).toHaveAttribute(
    "aria-valuetext",
    "Step 1 of 14: You · Language",
  );
  const user = userEvent.setup();
  await user.keyboard("1");
  expect(
    await question("Who are you setting this up for: a company, or just yourself?"),
  ).toBeVisible();
  await user.click(screen.getByRole("button", { name: /A company/ }));
  expect(await question("Now your company: what is it called?")).toBeVisible();
  expect(within(thread()).getByText("A company")).toBeVisible();
  // A company keeps sign-up as it was until it is asked about.
  expect(env.patchSettings).not.toHaveBeenCalled();
});

it("asks an owner setting it up alone nothing a company needs, and closes sign-up", async () => {
  env.search = "start-step=quick.usage";
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Who are you setting this up for: a company, or just yourself?");
  await user.click(screen.getByRole("button", { name: /Just me/ }));

  expect(
    await question("Next, the important part: how should your agents reach a model?"),
  ).toBeVisible();
  expect(env.patchSettings).toHaveBeenCalledWith("/admin/settings", { signup_mode: "closed" });
  expect(within(thread()).getByText("Just me")).toBeVisible();
  // No company, sign-up rules, newcomers or team: language, whom, AI, tools
  // and the five about the owner.
  expect(screen.getByRole("progressbar", { name: "Setup progress" })).toHaveAttribute(
    "aria-valuetext",
    "Step 3 of 9: Organization · AI",
  );
});

it("carries on alone when the page opens past whom it is for without a company", async () => {
  env.search = "start-step=quick.tools";
  render(<StartQuickSetup data={data} />, { wrapper });
  expect(screen.getByRole("progressbar", { name: "Setup progress" })).toHaveAttribute(
    "aria-valuetext",
    "Step 4 of 9: Organization · Tools",
  );
});

it("goes from the language to sign-up when the owner already works in a company", async () => {
  env.personal = false;
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("First: which language should we use?");
  await userEvent.setup().keyboard("1");
  expect(await question("Thanks. Who should be able to create an account here?")).toBeVisible();
  expect(screen.queryByRole("textbox", { name: "Company name" })).toBeNull();
  expect(within(thread()).getByText("Northwind Labs")).toBeVisible();
  expect(screen.getByRole("progressbar", { name: "Setup progress" })).toHaveAttribute(
    "aria-valuetext",
    "Step 4 of 14: Deployment · Sign-up",
  );
});

it("loads the later questions' providers and tools from the first question", () => {
  render(<StartQuickSetup data={data} />, { wrapper });
  expect(warmed.providers).toHaveBeenCalled();
  expect(warmed.tools).toHaveBeenCalled();
});

it("names each language in its own words and the page's, and takes one by its number", async () => {
  env.personal = false;
  env.search = "start-step=quick.language";
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("First: which language should we use?");
  expect(
    within(screen.getByRole("list", { name: "Languages" })).getByRole("button", {
      name: /English/,
    }),
  ).toHaveAttribute("aria-pressed", "true");
  const languages = screen.getByRole("list", { name: "Languages" });
  const german = within(languages).getByRole("button", { name: /Deutsch/ });
  expect(german).toHaveAttribute("aria-keyshortcuts", "3");
  for (const name of [/简体中文/, /繁體中文/]) {
    expect(within(languages).getByRole("button", { name })).not.toHaveAttribute(
      "aria-keyshortcuts",
    );
  }
  expect(german).toHaveTextContent("German");
  // The page's own language is not named twice.
  expect(within(languages).getByRole("button", { name: /English/ })).not.toHaveTextContent(
    /English.*English/,
  );
  await userEvent.setup().keyboard("1");
  expect(await question("Thanks. Who should be able to create an account here?")).toBeVisible();
});

it("sets the sidebar from the role picked by its number", async () => {
  env.personal = false;
  env.search = "start-step=quick.role";
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Last question: what will you mostly do here?");
  await user.keyboard("1");
  expect(env.saveExperience).toHaveBeenCalledWith({
    console: { navigation: ["dashboard", "chat", "inbox"] },
  });
  expect(
    await question("That's everything, thank you. AgenticOS is waiting for you in the chat."),
  ).toBeVisible();
  expect(within(thread()).getByText("Use agents")).toBeVisible();
});

it("says so when the role cannot be saved, and asks again", async () => {
  env.personal = false;
  env.search = "start-step=quick.role";
  env.saveExperience.mockRejectedValue(new Error("Network down"));
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Last question: what will you mostly do here?");
  await user.click(screen.getByRole("button", { name: /Build agents/ }));
  expect(await within(thread()).findByText(/I couldn't save that/)).toBeVisible();
  expect(screen.getByRole("button", { name: /Build agents/ })).toBeEnabled();
});

it("moves on by itself once the model asked for is connected", async () => {
  env.personal = false;
  env.search = "start-step=quick.ai";
  const user = userEvent.setup();
  const { rerender } = render(<StartQuickSetup data={data} />, { wrapper });
  await question("Next, the important part: how should your agents reach a model?");
  expect(screen.getByRole("button", { name: "Skip for now" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: /Local model/ }));
  expect(within(thread()).getByText("local model form")).toBeVisible();
  expect(screen.queryByRole("list", { name: "Ways to connect AI" })).toBeNull();

  env.profiles = [{ id: "qwen", label: "qwen3:4b", chat_capable: true }];
  rerender(<StartQuickSetup data={data} />);
  expect(within(thread()).getByRole("status")).toHaveTextContent("1 model connected");
  expect(await question(/Should your agents reach any tools/)).toBeVisible();
});

it("asks which model a connected subscription should answer with, and keeps it for the chat", async () => {
  env.personal = false;
  env.search = "start-step=quick.ai";
  const user = userEvent.setup();
  const { rerender } = render(<StartQuickSetup data={data} />, { wrapper });
  await question("Next, the important part: how should your agents reach a model?");
  await user.click(screen.getByRole("button", { name: /My subscription/ }));
  // Before signing in there is no account to take a model from.
  expect(screen.queryByText("Which of its models should answer you?")).toBeNull();

  env.accounts = [{ name: "ada-claude", provider: "claude", disabled: false, unavailable: false }];
  rerender(<StartQuickSetup data={data} />);
  expect(within(thread()).getByText("Which of its models should answer you?")).toBeVisible();
  await user.click(within(thread()).getByRole("button", { name: "claude model form" }));
  expect(env.saveControls).toHaveBeenCalledWith({ modelProfileId: "claude-sonnet" });
});

it("offers every connected subscription service, not only the first", async () => {
  env.personal = false;
  env.search = "start-step=quick.ai";
  env.accounts = [
    { name: "ada-claude", provider: "claude", disabled: false, unavailable: false },
    { name: "ada-codex", provider: "codex", disabled: false, unavailable: false },
  ];
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Next, the important part: how should your agents reach a model?");
  await user.click(screen.getByRole("button", { name: /My subscription/ }));
  expect(within(thread()).getByRole("button", { name: "claude model form" })).toBeVisible();

  await user.click(within(thread()).getByRole("button", { name: "ChatGPT (Codex)" }));
  expect(within(thread()).getByRole("button", { name: "codex model form" })).toBeVisible();
  expect(within(thread()).queryByRole("button", { name: "claude model form" })).toBeNull();
});

it("names the plans already signed in on this computer once the subscription is chosen", async () => {
  env.personal = false;
  env.search = "start-step=quick.ai";
  env.localAgents = [
    { name: "Claude Code", signed_in: true },
    { name: "Codex", signed_in: false },
  ];
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Next, the important part: how should your agents reach a model?");
  // Asking the computer may prompt for the keychain, so nothing is said before the choice.
  expect(screen.queryByText(/signed in on this computer/)).toBeNull();

  await user.click(screen.getByRole("button", { name: /My subscription/ }));
  expect(
    within(thread()).getByText(
      "Claude Code is signed in on this computer. Sign in here with the same account and your agents use that plan.",
    ),
  ).toBeVisible();
});

it("says nothing about this computer when no coding agent is signed in on it", async () => {
  env.personal = false;
  env.search = "start-step=quick.ai";
  env.localAgents = [{ name: "Codex", signed_in: false }];
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Next, the important part: how should your agents reach a model?");
  await user.click(screen.getByRole("button", { name: /My subscription/ }));
  expect(screen.queryByText(/signed in on this computer/)).toBeNull();
});

const taskData: Onboarding = { ...data, organization_id: "company", can_prepare: true };

it("prepares the starter on a shared model, never on one reaching a subscription", async () => {
  env.personal = false;
  env.search = "start-step=quick.task";
  // The subscription comes first, and so does a model falling back to it; the
  // server refuses both for an agent other people use.
  env.profiles = [
    { id: "mine", label: "Claude Sonnet", signs_in: true, fallback_profile_ids: [] },
    { id: "relay", label: "GPT relay", fallback_profile_ids: ["mine"] },
    { id: "shared", label: "GPT-5", fallback_profile_ids: [] },
  ];
  render(<StartQuickSetup data={taskData} />, { wrapper });
  await waitFor(() => expect(env.prepare).toHaveBeenCalledWith("shared"));
  expect(env.prepare).toHaveBeenCalledTimes(1);
});

it("opens the chat on a person's own subscription when it is the only model", async () => {
  env.personal = false;
  env.search = "start-step=quick.task";
  env.profiles = [{ id: "mine", label: "Claude Sonnet", signs_in: true, fallback_profile_ids: [] }];
  const user = userEvent.setup();
  render(<StartQuickSetup data={taskData} />, { wrapper });
  expect(
    await screen.findByText(/Your Claude Sonnet subscription answers your own chats/),
  ).toBeVisible();
  expect(env.prepare).not.toHaveBeenCalled();

  await user.click(screen.getByRole("button", { name: "Go to the chat" }));
  await waitFor(() => expect(env.push).toHaveBeenCalledTimes(1));
  expect(env.saveControls).toHaveBeenCalledWith({ modelProfileId: "mine" });
  // AgenticOS by its slug: a turn bringing this model publishes it for it.
  const [[href]] = env.push.mock.calls as [[string]];
  const opened = new URL(href, "http://console");
  expect(opened.pathname).toBe("/chat");
  expect(opened.searchParams.get("with")).toBeNull();
  expect(opened.searchParams.get("answerer")).toBe("agenticos");
  expect(opened.searchParams.get("new")).toBeTruthy();
});

it("opens the chat on the subscription model the person picked", async () => {
  env.personal = false;
  env.search = "start-step=quick.task";
  // Listed by label, so the picked model is not the first one.
  env.profiles = [
    { id: "haiku", label: "Claude Haiku", signs_in: true, fallback_profile_ids: [] },
    { id: "sonnet", label: "Claude Sonnet", signs_in: true, fallback_profile_ids: [] },
  ];
  env.savedModel = "sonnet";
  const user = userEvent.setup();
  render(<StartQuickSetup data={taskData} />, { wrapper });
  expect(
    await screen.findByText(/Your Claude Sonnet subscription answers your own chats/),
  ).toBeVisible();

  await user.click(screen.getByRole("button", { name: "Go to the chat" }));
  await waitFor(() => expect(env.push).toHaveBeenCalledTimes(1));
  expect(env.saveControls).toHaveBeenCalledWith({ modelProfileId: "sonnet" });
});

it("keeps the chat on an agent that can answer instead of a draft AgenticOS", async () => {
  env.personal = false;
  env.search = "start-step=quick.task";
  env.profiles = [{ id: "shared", label: "GPT-5", fallback_profile_ids: [] }];
  const user = userEvent.setup();
  render(
    <StartQuickSetup data={{ ...taskData, agents: [{ id: "sales-agent", name: "Sales" }] }} />,
    { wrapper },
  );
  await user.click(await within(thread()).findByRole("button", { name: "Go to the chat" }));
  const [[href]] = env.push.mock.calls as [[string]];
  const opened = new URL(href, "http://console");
  expect(opened.searchParams.get("with")).toBe("sales-agent");
  expect(opened.searchParams.get("answerer")).toBeNull();
  expect(env.prepare).not.toHaveBeenCalled();
});

it("ends on one way on, the chat with AgenticOS, even with no model connected", async () => {
  env.personal = false;
  env.search = "start-step=quick.task";
  const user = userEvent.setup();
  render(<StartQuickSetup data={taskData} />, { wrapper });
  expect(await screen.findByText(/no AI model is connected yet/)).toBeVisible();
  expect(screen.queryByRole("list", { name: "First task examples" })).toBeNull();
  expect(screen.queryByRole("button", { name: /Connect AI|dashboard/ })).toBeNull();
  // Under the last message, not off in the dock: nobody looks for the way on.
  await user.click(within(thread()).getByRole("button", { name: "Go to the chat" }));
  const [[href]] = env.push.mock.calls as [[string]];
  expect(new URL(href, "http://console").searchParams.get("answerer")).toBe("agenticos");
  expect(env.saveStart).toHaveBeenCalledWith({ completed: true });
});

it("says invitations only when the last turn closed an open sign-up", async () => {
  env.personal = false;
  env.search = "start-step=quick.task";
  const pending: Onboarding = {
    ...taskData,
    scopes: [{ scope: "deployment", applicable: true, completed: false }] as Onboarding["scopes"],
  };
  render(<StartQuickSetup data={pending} />, { wrapper });
  expect(await screen.findByText(/New accounts join by invitation/)).toBeVisible();
  expect(env.patchSettings).toHaveBeenCalledWith("/admin/settings", { signup_mode: "invite_only" });
});

it("leaves who may join alone once the administrator decided it", async () => {
  env.personal = false;
  env.search = "start-step=quick.task";
  render(<StartQuickSetup data={taskData} />, { wrapper });
  expect(await screen.findByText(/Who can join, two-step verification/)).toBeVisible();
  expect(screen.queryByText(/New accounts join by invitation/)).toBeNull();
  expect(env.patchSettings).not.toHaveBeenCalled();
});

it("names only an organization's own leftovers to its administrator, and none in a personal one", async () => {
  env.personal = false;
  env.search = "start-step=quick.task";
  useAuthStore.setState({ user: { id: "admin", full_name: "Ada", is_app_admin: false } as User });
  const { unmount } = render(<StartQuickSetup data={taskData} />, { wrapper });
  expect(await screen.findByText(/^Two-step verification and the budget/)).toBeVisible();
  expect(screen.queryByText(/Who can join/)).toBeNull();
  unmount();

  env.personal = true;
  render(<StartQuickSetup data={taskData} />, { wrapper });
  await screen.findByRole("button", { name: "Go to the chat" });
  expect(screen.queryByText(/Finish setup/)).toBeNull();
});

it("waits for AgenticOS to be prepared before offering the chat", async () => {
  env.personal = false;
  env.search = "start-step=quick.task";
  env.profiles = [{ id: "shared", label: "GPT-5", fallback_profile_ids: [] }];
  env.prepare.mockReturnValue(new Promise(() => {}));
  render(<StartQuickSetup data={taskData} />, { wrapper });
  expect(await screen.findByRole("button", { name: "Preparing AgenticOS…" })).toBeDisabled();
});

it("asks who the owner is, what they work on and when, before the sidebar", async () => {
  env.personal = false;
  env.search = "start-step=quick.job";
  env.patchSettings.mockImplementation(async (_path: string, changes: Partial<User>) => ({
    ...useAuthStore.getState().user!,
    ...changes,
  }));
  // The question's turn and its answer sit side by side; sharing a key made
  // React warn and could keep the role's text in the work's composer.
  const errors = vi.spyOn(console, "error");
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Tell me a little about yourself. What's your role?");
  expect(screen.getByRole("progressbar")).toHaveAttribute(
    "aria-valuetext",
    "Step 10 of 14: You · Your role",
  );
  await user.type(screen.getByRole("textbox", { name: "Your role" }), "Founder{Enter}");
  expect(env.patchSettings).toHaveBeenCalledWith("/users/me", { job_title: "Founder" });

  await question(/What are you working on these days/);
  const work = screen.getByRole("textbox", { name: "What you work on" });
  await user.type(work, "Agents for logistics{Shift>}{Enter}{/Shift}and their evals{Enter}");
  expect(env.patchSettings).toHaveBeenLastCalledWith("/users/me", {
    about: "Agents for logistics\nand their evals",
  });

  await question("And when do you usually work?");
  await user.click(screen.getByRole("button", { name: /It varies/ }));
  expect(env.patchSettings).toHaveBeenLastCalledWith("/users/me", {
    time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    working_hours: null,
  });
  expect(await question("Last question: what will you mostly do here?")).toBeVisible();
  expect(within(thread()).getByText("Founder")).toBeVisible();
  expect(errors.mock.calls.flat().join(" ")).not.toMatch(/same key/);
  errors.mockRestore();
});

it("asks an account without a name for one, and greets a first question it did not open", async () => {
  env.personal = false;
  useAuthStore.setState({ user: { id: "admin", is_app_admin: false } as User });
  render(<StartQuickSetup data={data} />, { wrapper });
  expect(
    within(thread()).getByText("Hi! I'll set this up with you in a few quick questions."),
  ).toBeVisible();
  expect(screen.getByRole("progressbar", { name: "Setup progress" })).toHaveAttribute(
    "aria-valuetext",
    "Step 1 of 10: You · Language",
  );
});

it("saves who may sign up and moves on to two-step sign-in", async () => {
  env.personal = false;
  env.search = "start-step=quick.access";
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Thanks. Who should be able to create an account here?");
  await user.click(await screen.findByRole("button", { name: /Only people we invite/ }));
  expect(env.patchSettings).toHaveBeenCalledWith("/admin/settings", {
    signup_mode: "invite_only",
  });
  expect(await question(/Should everyone sign in with a second step/)).toBeVisible();
  expect(within(thread()).getByText("Only people we invite")).toBeVisible();
});

it("keeps the second step to each person without writing the policy it already holds", async () => {
  // A session without its own second step may not write the policy at all.
  env.personal = false;
  env.search = "start-step=quick.mfa";
  useAuthStore.setState({ user: { id: "owner", is_app_admin: true, mfa_verified: false } as User });
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question(/Should everyone sign in with a second step/);
  await user.click(await screen.findByRole("button", { name: /Leave it to each person/ }));
  expect(await question("Where should new people start when they join?")).toBeVisible();
  expect(env.patchSettings).not.toHaveBeenCalled();
});

it("sets up the person's own second step before requiring it for everyone", async () => {
  env.personal = false;
  env.search = "start-step=quick.mfa";
  useAuthStore.setState({ user: { id: "owner", is_app_admin: true, mfa_verified: false } as User });
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question(/Should everyone sign in with a second step/);
  await user.click(await screen.findByRole("button", { name: /Require it for everyone/ }));
  expect(within(thread()).getByText(/Set up your own second step first/)).toBeVisible();
  expect(screen.getByRole("button", { name: /Turn it on for everyone/ })).toBeDisabled();
  expect(env.patchSettings).not.toHaveBeenCalled();
});

it("sends newcomers into the company and closes the deployment's chapter", async () => {
  env.personal = false;
  env.search = "start-step=quick.landing";
  const pending: Onboarding = {
    ...data,
    scopes: [
      { scope: "deployment", applicable: true, completed: false },
      { scope: "organization", applicable: true, completed: false },
    ] as Onboarding["scopes"],
  };
  const user = userEvent.setup();
  render(<StartQuickSetup data={pending} />, { wrapper });
  await question("Where should new people start when they join?");
  await user.click(
    await screen.findByRole("button", { name: /company's agents from the first sign-in/ }),
  );
  expect(env.patchSettings).toHaveBeenCalledWith("/admin/settings", {
    default_organization_id: "company",
    personal_organizations: false,
  });
  expect(
    await question("Next, the important part: how should your agents reach a model?"),
  ).toBeVisible();
  expect(env.saveScope).toHaveBeenCalledWith({
    scope: "deployment",
    data: { completed: true },
  });
  expect(env.saveScope).toHaveBeenCalledTimes(1);
});

it("offers the team's invitations and lets the question be passed", async () => {
  env.personal = false;
  env.search = "start-step=quick.team";
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("Want to invite your team now?");
  expect(await screen.findByRole("button", { name: "Invite by email" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Not now" }));
  expect(await question("Tell me a little about yourself. What's your role?")).toBeVisible();
});

it("starts an organization's administrator at the organization, without the deployment", async () => {
  env.personal = false;
  useAuthStore.setState({ user: { id: "admin", full_name: "Ada", is_app_admin: false } as User });
  render(<StartQuickSetup data={data} />, { wrapper });
  await question("First: which language should we use?");
  await userEvent.setup().keyboard("1");
  expect(
    await question("Next, the important part: how should your agents reach a model?"),
  ).toBeVisible();
  expect(screen.getByRole("progressbar", { name: "Setup progress" })).toHaveAttribute(
    "aria-valuetext",
    "Step 2 of 9: Organization · AI",
  );
});

it("changes one answer alone and calls back instead of moving on", async () => {
  env.personal = false;
  const onDone = vi.fn();
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} change={{ step: "access", onDone }} />, { wrapper });
  await question("Thanks. Who should be able to create an account here?");
  expect(within(thread()).queryByText("Northwind Labs")).toBeNull();
  await user.click(await screen.findByRole("button", { name: /Nobody new for now/ }));
  await waitFor(() => expect(onDone).toHaveBeenCalledOnce());
  expect(env.patchSettings).toHaveBeenCalledWith("/admin/settings", { signup_mode: "closed" });
});

it("opens a changed week on the saved hours and keeps an edit across Back", async () => {
  env.personal = false;
  useAuthStore.setState({
    user: {
      ...(useAuthStore.getState().user as User),
      time_zone: "Europe/Warsaw",
      working_hours: { days: [2, 4], start: "10:00", end: "16:00" },
    },
  });
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} change={{ step: "hours", onDone: vi.fn() }} />, {
    wrapper,
  });
  await user.click(await screen.findByRole("button", { name: /Set my own days and hours/ }));
  expect(screen.getByRole("button", { name: "Tue" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", { name: "Mon" })).toHaveAttribute("aria-pressed", "false");
  expect(screen.getByLabelText("Starts at")).toHaveValue("10:00");

  await user.click(screen.getByRole("button", { name: "Fri" }));
  await user.click(screen.getByRole("button", { name: "Back" }));
  await user.click(screen.getByRole("button", { name: /Set my own days and hours/ }));
  expect(screen.getByRole("button", { name: "Fri" })).toHaveAttribute("aria-pressed", "true");
});

it("sums a finished setup up by chapter and changes one answer in the conversation", async () => {
  env.personal = false;
  env.profiles = [{ id: "claude", label: "Claude Sonnet", chat_capable: true }];
  const user = userEvent.setup();
  render(<StartQuickReview data={data} />, { wrapper });
  for (const chapter of ["Deployment", "Organization", "You"])
    expect(screen.getByRole("heading", { name: chapter })).toBeVisible();
  // The first task is something to try, not a setting.
  expect(screen.queryByText("First task")).not.toBeInTheDocument();
  expect(await screen.findByText("Anyone who can reach this address")).toBeVisible();
  expect(
    screen.getByText("Everything is set. This is what we chose; change anything you like."),
  ).toBeVisible();

  await user.click(screen.getByRole("button", { name: "Change: Sign-up" }));
  await question("Thanks. Who should be able to create an account here?");
  await user.click(await screen.findByRole("button", { name: /Only people we invite/ }));
  expect(env.patchSettings).toHaveBeenCalledWith("/admin/settings", { signup_mode: "invite_only" });
  expect(await screen.findByText("Only people we invite")).toBeVisible();
  expect(screen.getByRole("button", { name: "Change: Sign-up" })).toBeVisible();
  for (const link of screen.getAllByRole("link", { name: /Open the app/ }))
    expect(link).toHaveAttribute("href", "/chat");
});

it("goes back to the summary from a question without changing its answer", async () => {
  env.personal = false;
  const user = userEvent.setup();
  render(<StartQuickReview data={data} />, { wrapper });
  await user.click(screen.getByRole("button", { name: "Change: Two-step sign-in" }));
  await question(/Should everyone sign in with a second step/);
  await user.click(screen.getByRole("button", { name: "Back to the summary" }));
  expect(screen.getByRole("heading", { name: "Deployment" })).toBeVisible();
  expect(env.patchSettings).not.toHaveBeenCalled();
});

it("says what is left when setup finished with no model connected", () => {
  env.personal = false;
  render(<StartQuickReview data={data} />, { wrapper });
  expect(screen.getByText(/no model is connected yet, so agents cannot answer/)).toBeVisible();
  expect(screen.getByText("AI model missing")).toBeVisible();
  expect(screen.queryByText("Setup complete")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Change: AI" })).toBeVisible();
});

it("leaves the model to an administrator for someone who may not connect one", () => {
  env.personal = false;
  env.canManageOrg = false;
  useAuthStore.setState({ user: { id: "member", is_app_admin: false } as User });
  render(<StartQuickReview data={data} />, { wrapper });
  expect(screen.getByText(/an administrator still has to connect an AI model/)).toBeVisible();
  expect(screen.queryByRole("heading", { name: "Deployment" })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Organization" })).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "You" })).toBeVisible();
});

it("sums up a deployment set up alone without a company's rows, and turns it into a company", async () => {
  const user = userEvent.setup();
  render(<StartQuickReview data={data} />, { wrapper });
  expect(screen.getByText("Just me")).toBeVisible();
  for (const row of ["Company", "Sign-up", "Two-step sign-in", "Newcomers", "Team"])
    expect(screen.queryByRole("button", { name: `Change: ${row}` })).not.toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Change: Who it's for" }));
  await question("Who are you setting this up for: a company, or just yourself?");
  await user.click(screen.getByRole("button", { name: /A company/ }));
  expect(await question("Now your company: what is it called?")).toBeVisible();
});
