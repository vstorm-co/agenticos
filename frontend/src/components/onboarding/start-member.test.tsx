import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { Onboarding } from "@/lib/onboarding-api";
import { roleNavigation } from "@/lib/onboarding/quick-start";
import { useAuthStore } from "@/stores";
import type { User } from "@/types";
import { Perm } from "@/types/permissions";
import { StartMember } from "./start-member";

const ORGANIZATION_NAVIGATION = ["dashboard", "chat", "agents", "workflows", "inbox"];
const MEMBER = [Perm.agentsEdit];
const ADMIN = [Perm.agentsEdit, Perm.orgSettings, Perm.connectionsManage];

const env = vi.hoisted(() => ({
  perms: [] as string[],
  navigation: null as string[] | null,
  patch: vi.fn(),
  saveExperience: vi.fn(),
  save: vi.fn(),
  push: vi.fn(),
  chooseLocale: vi.fn(),
  report: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
  usePathname: () => "/onboarding",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
}));
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push: env.push }) }));
vi.mock("@/lib/api-client", () => ({ apiClient: { patch: env.patch } }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (perm: string) => env.perms.includes(perm) }),
}));
vi.mock("@/hooks/use-console-experience", () => ({
  useConsoleExperience: () => ({
    data: {
      presentation: {
        preferences: { navigation: env.navigation },
        organization_navigation: ORGANIZATION_NAVIGATION,
      },
    },
    save: { mutateAsync: env.saveExperience },
  }),
}));
vi.mock("@/hooks/use-start", () => ({ useStart: () => ({ save: { mutateAsync: env.save } }) }));
vi.mock("@/hooks/use-choose-locale", () => ({ useChooseLocale: () => env.chooseLocale }));
vi.mock("@/hooks/use-report-start-step", () => ({ useReportStartStep: env.report }));
vi.mock("@/components/branding/branding-provider", () => ({
  useBranding: () => ({ appName: "AgenticOS" }),
}));
vi.mock("@/components/branding/brand-mark", () => ({ BrandMark: () => null }));
vi.mock("@/components/chat/you-face", () => ({ YouFace: () => null }));
vi.mock("@/components/ui/avatar-face", () => ({ AvatarFace: () => null }));
vi.mock("./start-typed-message", () => ({
  StartTypedMessage: ({ message }: { message: string }) => <>{message}</>,
}));

const ACCOUNT: User = {
  id: "person",
  email: "ada@acme.example",
  full_name: "Ada",
  locale: "en",
  job_title: "Analyst",
  about: "Quarterly reports",
  time_zone: "Europe/Warsaw",
  working_hours: { days: [1, 2, 3, 4, 5], start: "09:00", end: "17:00" },
  is_active: true,
  created_at: "2026-01-01T00:00:00Z",
};
const data: Onboarding = {
  organization_id: "acme",
  organization_name: "Acme",
  goal: null,
  dismissed: false,
  completed: false,
  snoozed_until: null,
  has_activity: false,
  has_result: false,
  agents: [{ id: "agent-1", name: "AgenticOS" }],
  setup_agent: null,
  can_prepare: false,
  can_configure_model: false,
  support_email: null,
  latest_conversation_id: null,
  latest_completed_at: null,
};

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/onboarding");
  env.perms = [];
  env.navigation = null;
  useAuthStore.setState({ user: ACCOUNT });
  env.patch.mockImplementation(async (_path: string, changes: Partial<User>) => ({
    ...ACCOUNT,
    ...changes,
  }));
  env.saveExperience.mockImplementation(
    async ({ console }: { console: { navigation: string[] | null } }) => {
      env.navigation = console.navigation;
    },
  );
  env.save.mockResolvedValue({});
});

const thread = () => screen.getByRole("log", { name: "Setup conversation" });
/** The agent types for a moment before each question after the first. */
const question = (text: string | RegExp) => screen.findByText(text, undefined, { timeout: 3000 });

it("asks a nameless member's name until it is one, then the role among those they may use", async () => {
  useAuthStore.setState({ user: { ...ACCOUNT, full_name: null } });
  env.perms = MEMBER;
  const user = userEvent.setup();
  render(<StartMember data={data} />);

  expect(
    within(thread()).getByText("Hi! Welcome to Acme. A few quick questions and you're in."),
  ).toBeVisible();
  expect(env.report).toHaveBeenLastCalledWith("member.profile", "acme", true);
  const name = screen.getByRole("textbox", { name: "Your name" });
  await user.type(name, "ada@acme.example{Enter}");
  expect(within(thread()).getByText(/That looks like an email address/)).toBeVisible();
  await user.type(name, "1234{Enter}");
  expect(within(thread()).getByText(/there are no letters in it/)).toBeVisible();
  expect(env.patch).not.toHaveBeenCalled();

  await user.type(name, "  Ada   Lovelace {Enter}");
  expect(env.patch).toHaveBeenCalledExactlyOnceWith("/users/me", { full_name: "Ada Lovelace" });
  expect(await question("Got it. What will you mostly do here?")).toBeVisible();
  expect(within(thread()).getByText("Ada Lovelace")).toBeVisible();
  const roles = screen.getByRole("list", { name: "Roles" });
  expect(within(roles).getByRole("button", { name: /Use agents/ })).toBeVisible();
  expect(within(roles).getByRole("button", { name: /Build agents/ })).toBeVisible();
  expect(within(roles).queryByRole("button", { name: /Run the platform/ })).toBeNull();
  expect(env.report).toHaveBeenLastCalledWith("member.welcome", "acme", true);
});

it("passes on the server's refusal of a name and stays on the question", async () => {
  useAuthStore.setState({ user: { ...ACCOUNT, full_name: "" } });
  env.patch.mockRejectedValue(new Error("Name rejected"));
  const user = userEvent.setup();
  render(<StartMember data={data} />);
  await user.type(screen.getByRole("textbox", { name: "Your name" }), "Ada{Enter}");
  expect(await within(thread()).findByText(/I couldn't save that name/)).toBeVisible();
  expect(screen.getByRole("textbox", { name: "Your name" })).toBeEnabled();
});

it("asks nothing the account already holds, with no stage counter or second button", () => {
  render(<StartMember data={data} />);

  expect(
    within(thread()).getByText("Hi Ada! Welcome to Acme. A few quick questions and you're in."),
  ).toBeVisible();
  expect(
    within(thread()).getByText(
      "That's everything, thank you. Your agents are waiting in the chat.",
    ),
  ).toBeVisible();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("list", { name: "Languages" })).toBeNull();
  expect(screen.queryByRole("list", { name: "Roles" })).toBeNull();
  expect(screen.queryByText(/Stage \d of \d/)).toBeNull();
  expect(screen.queryByText(/two-step/i)).toBeNull();
  expect(screen.queryByText(/subscription|MCP|Builder/i)).toBeNull();
  expect(env.report).toHaveBeenLastCalledWith("member.task", "acme", true);
});

it("asks the language only when the account has none, and moves on with the one in use", async () => {
  useAuthStore.setState({ user: { ...ACCOUNT, locale: null } });
  const user = userEvent.setup();
  render(<StartMember data={data} />);
  expect(within(thread()).getByText("Which language should we use?")).toBeVisible();
  await user.click(
    within(screen.getByRole("list", { name: "Languages" })).getByRole("button", {
      name: /English/,
    }),
  );
  expect(env.chooseLocale).toHaveBeenCalledWith("en", { navigate: false });
  expect(
    await question("That's everything, thank you. Your agents are waiting in the chat."),
  ).toBeVisible();
});

it("writes the next question into the address before reloading in another language", async () => {
  useAuthStore.setState({ user: { ...ACCOUNT, locale: null } });
  const user = userEvent.setup();
  render(<StartMember data={data} />);
  await user.click(
    within(screen.getByRole("list", { name: "Languages" })).getByRole("button", {
      name: /Polski/,
    }),
  );
  expect(env.chooseLocale).toHaveBeenCalledWith("pl");
  const address = new URLSearchParams(window.location.search);
  expect(address.get("workspace")).toBe("acme");
  expect(address.get("start-plan")).toBe("language.task");
  expect(address.get("start-step")).toBe("member.task");
});

it("continues a conversation carried in the address after the language reload", async () => {
  // The language is saved by now, so recomputing would drop the question.
  window.history.replaceState(
    null,
    "",
    "/onboarding?workspace=acme&start-plan=language.task&start-step=member.task",
  );
  render(<StartMember data={data} />);
  expect(within(thread()).getByText("Which language should we use?")).toBeVisible();
  expect(
    await question("That's everything, thank you. Your agents are waiting in the chat."),
  ).toBeVisible();
});

it("ignores a plan carried for another organization", () => {
  window.history.replaceState(
    null,
    "",
    "/onboarding?workspace=other&start-plan=language.task&start-step=member.task",
  );
  render(<StartMember data={data} />);
  expect(screen.queryByText("Which language should we use?")).toBeNull();
  expect(new URLSearchParams(window.location.search).get("start-plan")).toBe("task");
});

it("sets the sidebar from the role picked by its number", async () => {
  env.perms = MEMBER;
  const user = userEvent.setup();
  render(<StartMember data={data} />);
  expect(within(thread()).getByText("Got it. What will you mostly do here?")).toBeVisible();
  expect(
    within(thread()).getByText(
      "This sets your sidebar. You can change it any time from the sidebar.",
    ),
  ).toBeVisible();
  await user.keyboard("2");
  expect(env.saveExperience).toHaveBeenCalledWith({
    console: { navigation: roleNavigation("build", ORGANIZATION_NAVIGATION) },
  });
  expect(
    await question("That's everything, thank you. Your agents are waiting in the chat."),
  ).toBeVisible();
  expect(within(thread()).getByText("Build agents")).toBeVisible();
});

it("offers an administrator all three roles", () => {
  env.perms = ADMIN;
  render(<StartMember data={data} />);
  expect(
    within(screen.getByRole("list", { name: "Roles" })).getByRole("button", {
      name: /Run the platform/,
    }),
  ).toBeVisible();
});

it("tells a member who cannot connect a model who can, and still sends them to the chat", async () => {
  const user = userEvent.setup();
  render(<StartMember data={{ ...data, agents: [], support_email: "owner@acme.example" }} />);

  expect(within(thread()).getByText(/no agent can answer you here yet/)).toBeVisible();
  expect(within(thread()).getByText(/ask owner@acme\.example/)).toBeVisible();
  expect(screen.queryByText(/in the chat/)).toBeNull();
  const mail = screen.getByRole("link", { name: "Email owner@acme.example" });
  expect(mail).toHaveAttribute(
    "href",
    `mailto:owner@acme.example?subject=${encodeURIComponent("Connecting an AI model in Acme")}`,
  );
  expect(env.report).toHaveBeenLastCalledWith("member.models", "acme", true);

  await user.click(screen.getByRole("button", { name: "Continue" }));
  expect(await question(/Once an agent can answer you/)).toBeVisible();
  await user.click(within(thread()).getByRole("button", { name: "Go to the chat" }));
  expect(env.save).toHaveBeenCalledWith({ completed: true });
  expect(env.push).toHaveBeenCalledWith(
    expect.stringMatching(/^\/chat\?new=[^&]+&answerer=agenticos$/),
  );
});

it("names the workspace's administrators when there is no address to write to", () => {
  render(<StartMember data={{ ...data, agents: [] }} />);
  expect(within(thread()).getByText(/The administrators of Acme set this up/)).toBeVisible();
  expect(screen.queryByRole("link", { name: /Email/ })).toBeNull();
});

it("sends someone who may connect a model to the chat to do it", async () => {
  const user = userEvent.setup();
  render(
    <StartMember
      data={{
        ...data,
        agents: [],
        can_configure_model: true,
        support_email: "owner@acme.example",
      }}
    />,
  );
  expect(within(thread()).getByText(/because no AI model is connected/)).toBeVisible();
  expect(within(thread()).getByText(/You can connect one in the chat/)).toBeVisible();
  expect(screen.queryByRole("link", { name: /Email/ })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Continue" }));
  await user.click(await screen.findByRole("button", { name: "Go to the chat" }));
  expect(env.save).toHaveBeenCalledWith({ completed: true });
  expect(env.push).toHaveBeenCalledWith(
    expect.stringMatching(/^\/chat\?new=[^&]+&answerer=agenticos$/),
  );
});

it("finishes setup with one way on: a new chat with AgenticOS", async () => {
  const user = userEvent.setup();
  render(<StartMember data={data} />);
  expect(screen.queryByRole("list", { name: "First task examples" })).toBeNull();
  expect(screen.getAllByRole("button")).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Go to the chat" }));
  expect(env.save).toHaveBeenCalledWith({ completed: true });
  expect(env.push).toHaveBeenCalledWith(
    expect.stringMatching(/^\/chat\?new=[^&]+&answerer=agenticos$/),
  );
});

it("says so when setup cannot be finished, and stays", async () => {
  env.save.mockRejectedValue(new Error("Network down"));
  const user = userEvent.setup();
  render(<StartMember data={data} />);
  await user.click(screen.getByRole("button", { name: "Go to the chat" }));
  expect(await within(thread()).findByText(/Something went wrong/)).toBeVisible();
  expect(env.push).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Go to the chat" })).toBeEnabled();
});

it("reports no step once setup is complete", () => {
  render(<StartMember data={{ ...data, completed: true }} />);
  expect(env.report).toHaveBeenLastCalledWith("member.task", "acme", false);
});

it("skips the first task and opens the configured agent without sending a prompt", async () => {
  const user = userEvent.setup();
  render(
    <StartMember
      data={{
        ...data,
        agents: [...data.agents, { id: "welcome-agent", name: "Welcome agent" }],
        hide_member_models: true,
        hide_member_first_task: true,
        member_start_agent_id: "welcome-agent",
      }}
    />,
  );
  expect(
    screen.queryByText("That's everything, thank you. Your agents are waiting in the chat."),
  ).toBeNull();
  await user.click(screen.getByRole("button", { name: "Go to the chat" }));
  expect(env.save).toHaveBeenCalledWith({ completed: true });
  expect(env.push).toHaveBeenCalledWith(
    expect.stringMatching(/^\/chat\?new=[^&]+&with=welcome-agent$/),
  );
});

it("asks who the person is, what they work on and when, while the profile does not say", async () => {
  const blank = {
    ...ACCOUNT,
    full_name: "Ada Lovelace",
    job_title: null,
    about: null,
    time_zone: null,
    working_hours: null,
  };
  useAuthStore.setState({ user: blank });
  env.patch.mockImplementation(async (_path: string, changes: Partial<User>) => ({
    ...useAuthStore.getState().user!,
    ...changes,
  }));
  const user = userEvent.setup();
  render(<StartMember data={data} />);

  expect(
    within(thread()).getByText("Hi Ada! Welcome to Acme. A few quick questions and you're in."),
  ).toBeVisible();
  expect(
    within(thread()).getByText("Tell me a little about yourself. What's your role?"),
  ).toBeVisible();
  expect(env.report).toHaveBeenLastCalledWith("member.profile", "acme", true);
  await user.type(screen.getByRole("textbox", { name: "Your role" }), "  Head   of sales {Enter}");
  expect(env.patch).toHaveBeenCalledExactlyOnceWith("/users/me", { job_title: "Head of sales" });

  expect(await question(/What are you working on these days/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Skip this question" }));
  expect(env.patch).toHaveBeenCalledTimes(1);

  expect(await question("And when do you usually work?")).toBeVisible();
  expect(within(thread()).getByText("Skipped for now")).toBeVisible();
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  expect(screen.getByRole("combobox", { name: "Your time zone" })).toHaveTextContent(zone);
  await user.click(screen.getByRole("button", { name: /Mon–Fri · 09:00–17:00/ }));
  expect(env.patch).toHaveBeenLastCalledWith("/users/me", {
    time_zone: zone,
    working_hours: { days: [1, 2, 3, 4, 5], start: "09:00", end: "17:00" },
  });
  expect(
    await question("That's everything, thank you. Your agents are waiting in the chat."),
  ).toBeVisible();
  expect(within(thread()).getByText(`Mon–Fri · 09:00–17:00 · ${zone}`)).toBeVisible();
});

it("does not ask again when the person answered that their week varies", () => {
  useAuthStore.setState({
    user: { ...ACCOUNT, time_zone: "Europe/Warsaw", working_hours: null },
  });
  render(<StartMember data={data} />);
  expect(screen.queryByText("And when do you usually work?")).toBeNull();
  expect(screen.queryByRole("button", { name: /It varies/ })).toBeNull();
});

it("keeps the person's own days and hours, or none when their week varies", async () => {
  useAuthStore.setState({ user: { ...ACCOUNT, time_zone: null, working_hours: null } });
  const user = userEvent.setup();
  const { unmount } = render(<StartMember data={data} />);
  await user.click(screen.getByRole("button", { name: /Set my own days and hours/ }));
  await user.click(screen.getByRole("button", { name: "Sat" }));
  await user.click(screen.getByRole("button", { name: "Save my hours" }));
  expect(env.patch).toHaveBeenLastCalledWith("/users/me", {
    time_zone: expect.any(String),
    working_hours: { days: [1, 2, 3, 4, 5, 6], start: "09:00", end: "17:00" },
  });
  unmount();

  useAuthStore.setState({ user: { ...ACCOUNT, time_zone: null, working_hours: null } });
  window.history.replaceState(null, "", "/onboarding");
  render(<StartMember data={data} />);
  await user.click(screen.getByRole("button", { name: /It varies/ }));
  expect(env.patch).toHaveBeenLastCalledWith("/users/me", {
    time_zone: expect.any(String),
    working_hours: null,
  });
});
