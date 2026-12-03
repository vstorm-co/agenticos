import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { Onboarding } from "@/lib/onboarding-api";
import { StartQuickSetup } from "./start-quick-setup";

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
    saveScope: { mutateAsync: vi.fn() },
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
  useDeploymentSettings: () => ({ settings: null }),
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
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
  // Saving updates the experience the conversation reads its answer back from.
  env.saveExperience.mockImplementation(
    async ({ console }: { console: { navigation: string[] | null } }) => {
      env.navigation = console.navigation;
    },
  );
});

const thread = () => screen.getByRole("log", { name: "Setup conversation" });
const box = () => screen.getByRole("textbox", { name: "Company name" });
const send = () => screen.getByRole("button", { name: "Send" });
/** The agent types for a moment before each question after the first. */
const question = (text: string | RegExp) => screen.findByText(text, undefined, { timeout: 3000 });

it("answers a 5,000-character paste by asking again, and sends nothing", async () => {
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />);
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
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />);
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
  expect(await question("Which language should we use?")).toBeVisible();
});

it("passes on the server's refusal as the agent's reply and stays on the question", async () => {
  env.createOrg.mockRejectedValue(new Error("An organization with this name already exists"));
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />);
  await user.type(box(), "Northwind{Enter}");

  expect(
    await within(thread()).findByText(/I couldn't create the workspace with that name/),
  ).toBeVisible();
  expect(env.switchOrg).not.toHaveBeenCalled();
  expect(box()).toBeEnabled();
});

it("starts at language when the owner already works in a company", async () => {
  env.personal = false;
  render(<StartQuickSetup data={data} />);
  expect(screen.queryByRole("textbox", { name: "Company name" })).toBeNull();
  expect(within(thread()).getByText("Northwind Labs")).toBeVisible();
  expect(await question("Which language should we use?")).toBeVisible();
  const languages = screen.getByRole("list", { name: "Languages" });
  expect(within(languages).getByRole("button", { name: /English/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

it("loads the later questions' providers and tools from the first question", () => {
  render(<StartQuickSetup data={data} />);
  expect(warmed.providers).toHaveBeenCalled();
  expect(warmed.tools).toHaveBeenCalled();
});

it("names each language in its own words and the page's, and takes one by its number", async () => {
  env.personal = false;
  render(<StartQuickSetup data={data} />);
  await question("Which language should we use?");
  const languages = screen.getByRole("list", { name: "Languages" });
  const german = within(languages).getByRole("button", { name: /Deutsch/ });
  expect(german).toHaveTextContent("German");
  // The page's own language is not named twice.
  expect(within(languages).getByRole("button", { name: /English/ })).not.toHaveTextContent(
    /English.*English/,
  );
  await userEvent.setup().keyboard("1");
  expect(await question("Got it. What will you mostly do here?")).toBeVisible();
});

it("sets the sidebar from the role picked by its number", async () => {
  env.personal = false;
  env.search = "start-step=quick.role";
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />);
  await question("Got it. What will you mostly do here?");
  await user.keyboard("1");
  expect(env.saveExperience).toHaveBeenCalledWith({
    console: { navigation: ["dashboard", "chat", "inbox"] },
  });
  expect(
    await question("Now the important part: how should your agents reach a model?"),
  ).toBeVisible();
  expect(within(thread()).getByText("Use agents")).toBeVisible();
});

it("says so when the role cannot be saved, and asks again", async () => {
  env.personal = false;
  env.search = "start-step=quick.role";
  env.saveExperience.mockRejectedValue(new Error("Network down"));
  const user = userEvent.setup();
  render(<StartQuickSetup data={data} />);
  await question("Got it. What will you mostly do here?");
  await user.click(screen.getByRole("button", { name: /Build agents/ }));
  expect(await within(thread()).findByText(/I couldn't save that/)).toBeVisible();
  expect(screen.getByRole("button", { name: /Build agents/ })).toBeEnabled();
});

it("moves on by itself once the model asked for is connected", async () => {
  env.personal = false;
  env.search = "start-step=quick.ai";
  const user = userEvent.setup();
  const { rerender } = render(<StartQuickSetup data={data} />);
  await question("Now the important part: how should your agents reach a model?");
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
  const { rerender } = render(<StartQuickSetup data={data} />);
  await question("Now the important part: how should your agents reach a model?");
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
  render(<StartQuickSetup data={data} />);
  await question("Now the important part: how should your agents reach a model?");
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
  render(<StartQuickSetup data={data} />);
  await question("Now the important part: how should your agents reach a model?");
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
  render(<StartQuickSetup data={data} />);
  await question("Now the important part: how should your agents reach a model?");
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
  render(<StartQuickSetup data={taskData} />);
  await waitFor(() => expect(env.prepare).toHaveBeenCalledWith("shared"));
  expect(env.prepare).toHaveBeenCalledTimes(1);
});

it("opens the examples on a person's own subscription when it is the only model", async () => {
  env.personal = false;
  env.search = "start-step=quick.task";
  env.profiles = [{ id: "mine", label: "Claude Sonnet", signs_in: true, fallback_profile_ids: [] }];
  const user = userEvent.setup();
  render(<StartQuickSetup data={taskData} />);
  expect(
    await screen.findByText(/Your Claude Sonnet subscription answers your own chats/),
  ).toBeVisible();
  expect(env.prepare).not.toHaveBeenCalled();

  await user.click(screen.getByRole("button", { name: /Turn meeting notes into an action plan/ }));
  await waitFor(() => expect(env.push).toHaveBeenCalledTimes(1));
  expect(env.saveControls).toHaveBeenCalledWith({ modelProfileId: "mine" });
  // No `with`: the chat opens on the starter, which a turn bringing this model
  // publishes for it.
  const [[href]] = env.push.mock.calls as [[string]];
  const opened = new URL(href, "http://console");
  expect(opened.pathname).toBe("/chat");
  expect(opened.searchParams.get("with")).toBeNull();
  expect(opened.searchParams.get("example")).toBe("meeting");
});

it("opens the examples on the subscription model the person picked", async () => {
  env.personal = false;
  env.search = "start-step=quick.task";
  // Listed by label, so the picked model is not the first one.
  env.profiles = [
    { id: "haiku", label: "Claude Haiku", signs_in: true, fallback_profile_ids: [] },
    { id: "sonnet", label: "Claude Sonnet", signs_in: true, fallback_profile_ids: [] },
  ];
  env.savedModel = "sonnet";
  const user = userEvent.setup();
  render(<StartQuickSetup data={taskData} />);
  expect(
    await screen.findByText(/Your Claude Sonnet subscription answers your own chats/),
  ).toBeVisible();

  await user.click(screen.getByRole("button", { name: /Turn meeting notes into an action plan/ }));
  await waitFor(() => expect(env.push).toHaveBeenCalledTimes(1));
  expect(env.saveControls).toHaveBeenCalledWith({ modelProfileId: "sonnet" });
});
