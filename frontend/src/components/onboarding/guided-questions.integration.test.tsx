import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { CurrencyProvider } from "@/components/providers/currency-provider";
import type { CurrencyContext } from "@/lib/currency-api";
import type { Organization } from "@/types";
import { Perm, type Permission } from "@/types/permissions";
import { StartDeployment } from "./start-deployment";
import { StartBudget } from "./start-budget";
import { StartOrganizationSettings } from "./start-organization-settings";

const env = vi.hoisted(() => ({
  settings: {
    signup_mode: "open",
    default_organization_id: null as string | null,
    default_organization_role: "member",
    personal_organizations: true,
    announcement: null as string | null,
    announcement_level: "info",
    maintenance_mode: false,
    allowed_email_domains: ["example.com"],
  },
  save: vi.fn(),
  budget: vi.fn(),
  next: vi.fn(),
  pending: false,
  failed: false,
  loading: false,
  permissions: new Set<Permission>(),
  permissionsFailed: false,
  verified: false,
  setMfaPolicy: vi.fn(),
  currency: null as CurrencyContext | null,
}));
vi.mock("@/hooks/use-currencies", () => ({
  useCurrencies: () => ({ data: env.currency }),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
vi.mock("@/hooks/use-deployment-settings", () => ({
  useDeploymentSettings: () => ({
    settings: env.failed ? undefined : env.settings,
    error: env.failed ? new Error("unavailable") : null,
    refetch: vi.fn(),
    isLoading: env.loading,
    save: { mutateAsync: env.save, isPending: env.pending },
  }),
}));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizations: () => ({ setMonthlyBudget: env.budget, setMfaPolicy: env.setMfaPolicy }),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    can: (permission: Permission) => env.permissions.has(permission),
    isLoaded: !env.loading,
    error: env.permissionsFailed ? new Error("unavailable") : null,
    refetch: vi.fn(),
  }),
}));
vi.mock("@/components/teams", () => ({
  OrgApprovalWaiver: () => <p>Approval policy</p>,
  OrgPublicLiveData: () => <p>Data policy</p>,
  OrgRoutineTrust: () => null,
  OrgOwnAccountApprovals: () => null,
  OrgVoiceSettings: () => <p>Voice controls</p>,
  OrgProactivity: () => <p>Automation</p>,
  OrgAssistant: () => <p>Assistant</p>,
  OrgSystemAgents: () => <p>System agents</p>,
}));
vi.mock("@/stores/auth-store", () => ({
  useAuthStore: (select: (state: { user: { mfa_verified: boolean } }) => unknown) =>
    select({ user: { mfa_verified: env.verified } }),
}));
vi.mock("@/stores", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/stores")>()),
  useAuthStore: (select: (state: { user: { mfa_verified: boolean } }) => unknown) =>
    select({ user: { mfa_verified: env.verified } }),
}));
vi.mock("./start-account-mfa", () => ({
  StartAccountMfa: () => (!env.verified ? <p>Authenticator setup</p> : null),
}));
vi.mock("./start-guide", () => ({
  StartGuide: ({ message }: { message: string }) => <aside>{message}</aside>,
}));
const org: Organization = {
  id: "company",
  name: "Northwind",
  slug: "northwind",
  is_personal: false,
  avatar_url: null,
  avatar_color: null,
  owner_id: "owner",
  stripe_customer_id: null,
  subscription_tier: "free",
  seats_limit: null,
  monthly_budget_usd: null,
  chat_may_waive_approvals: false,
  public_live_data: false,
  speech_to_text_provider: null,
  speech_to_text_model: null,
  speech_to_text_secret_id: null,
  speech_to_text_language: null,
  dictation_max_seconds: 300,
  created_at: "2026-11-09T00:00:00Z",
  updated_at: null,
};
beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/onboarding");
  env.pending = false;
  env.failed = false;
  env.loading = false;
  env.permissionsFailed = false;
  env.verified = false;
  env.currency = null;
  env.permissions = new Set();
  env.save.mockResolvedValue({});
  env.budget.mockResolvedValue(org);
  Object.assign(env.settings, {
    signup_mode: "open",
    default_organization_id: null,
    default_organization_role: "member",
    personal_organizations: true,
    announcement: null,
    announcement_level: "info",
    maintenance_mode: false,
  });
});
const proceed = () => userEvent.click(screen.getByRole("button", { name: "Save and continue" }));

it("sends only the access decision and advances only after its save", async () => {
  let resolve: (() => void) | undefined;
  env.save.mockImplementation(
    () =>
      new Promise<void>((done) => {
        resolve = done;
      }),
  );
  render(<StartDeployment org={org} onContinue={env.next} />);
  await userEvent.click(screen.getByRole("button", { name: /By invitation/ }));
  expect(env.save).not.toHaveBeenCalled();
  await proceed();
  expect(env.save).toHaveBeenCalledWith({ signup_mode: "invite_only" });
  expect(screen.getByRole("heading", { name: "Who should be able to join?" })).toBeVisible();
  await act(async () => resolve?.());
  expect(
    await screen.findByRole("heading", { name: "Where should new accounts start?" }),
  ).toBeVisible();
});
it("keeps the current answer and reports a failed save", async () => {
  env.save.mockRejectedValueOnce(new Error("Unavailable"));
  render(<StartDeployment org={org} onContinue={env.next} />);
  await userEvent.click(screen.getByRole("button", { name: /By invitation/ }));
  await proceed();
  expect(screen.getByRole("alert")).toHaveTextContent("weren't saved");
  expect(screen.getByRole("button", { name: /By invitation/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(env.next).not.toHaveBeenCalled();
  await proceed();
  expect(
    await screen.findByRole("heading", { name: "Where should new accounts start?" }),
  ).toBeVisible();
});
it("skips optional decisions without applying their unsaved changes", async () => {
  render(<StartDeployment org={org} onContinue={env.next} />);
  await userEvent.click(screen.getByRole("button", { name: /By invitation/ }));
  await userEvent.click(screen.getByRole("button", { name: "Keep current settings" }));
  await proceed();
  await userEvent.type(screen.getByRole("textbox", { name: "Team announcement" }), "Hello team");
  expect(screen.getByText("Live preview")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Keep current settings" }));
  expect(screen.getByRole("heading", { name: "The rest can wait" })).toBeVisible();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  await proceed();
  expect(env.next).toHaveBeenCalledOnce();
  expect(env.save).not.toHaveBeenCalled();
});
it("previews the destination's starting role when the saved role belongs elsewhere", async () => {
  env.settings.default_organization_id = "another-company";
  env.settings.default_organization_role = "custom";
  render(<StartDeployment org={org} onContinue={env.next} />);
  await proceed();
  const destination = screen.getByRole("button", { name: /Northwind/ });
  expect(destination).toHaveTextContent(/starting role is: member/);
  await userEvent.click(destination);
  expect(destination).toHaveTextContent(/starting role is: member/);
  expect(env.save).not.toHaveBeenCalled();
});

it("does not move old users or change the default role when choosing a company", async () => {
  render(<StartDeployment org={org} onContinue={env.next} />);
  await proceed();
  await userEvent.click(screen.getByRole("button", { name: /Northwind/ }));
  await userEvent.click(screen.getByRole("switch", { name: "Also create personal organizations" }));
  await proceed();
  expect(env.save).toHaveBeenCalledWith({
    default_organization_id: "company",
    personal_organizations: false,
  });
});
it("keeps drafts when navigating between questions and does not write on view", async () => {
  render(<StartDeployment org={org} onContinue={env.next} />);
  await proceed();
  await userEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(screen.getByRole("button", { name: /Self-service sign-up/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(env.save).not.toHaveBeenCalled();
});
it("leaves the step from its first question through the wizard's Back, and from later ones to the question before", async () => {
  const back = vi.fn();
  render(<StartDeployment org={org} onContinue={env.next} onBack={back} />);
  await userEvent.click(await screen.findByRole("button", { name: "Back" }));
  expect(back).toHaveBeenCalledOnce();

  await proceed();
  await userEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(back).toHaveBeenCalledOnce();
  expect(screen.getByRole("button", { name: /Self-service sign-up/ })).toBeVisible();
});
it("leaves organization settings from the budget question through the wizard's Back", async () => {
  const back = vi.fn();
  render(<StartBudget org={org} onContinue={env.next} onBack={back} />);
  await userEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(back).toHaveBeenCalledOnce();
});
it("offers maintenance guidance without an activation switch", async () => {
  env.settings.maintenance_mode = true;
  render(<StartDeployment org={org} onContinue={env.next} />);
  for (let index = 0; index < 3; index++)
    await userEvent.click(screen.getByRole("button", { name: "Keep current settings" }));
  expect(screen.getByRole("status")).toHaveTextContent("currently active");
  expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  expect(env.save).not.toHaveBeenCalled();
});
it("changes a budget by preset and slider but saves only on Continue", async () => {
  render(<StartBudget org={org} onContinue={env.next} />);
  expect(env.budget).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "$100" }));
  fireEvent.change(screen.getByRole("slider"), { target: { value: "350" } });
  expect(screen.getByRole("textbox", { name: "Budget (USD)" })).toHaveValue("350");
  expect(screen.getByRole("slider")).toHaveValue("350");
  expect(env.budget).not.toHaveBeenCalled();
  await proceed();
  expect(env.budget).toHaveBeenCalledWith("company", "350", {
    monthly_budget_usd: { amount: "350", currency: "USD" },
  });
  expect(env.next).toHaveBeenCalledOnce();
});
it("preserves an existing decimal cap without an unnecessary write", async () => {
  render(<StartBudget org={{ ...org, monthly_budget_usd: "1250.120000" }} onContinue={env.next} />);
  expect(screen.getByRole("slider")).toHaveValue("1250");
  expect(screen.getByRole("slider")).toHaveAttribute("aria-valuetext", "$1,250");
  await proceed();
  expect(env.budget).not.toHaveBeenCalled();
  expect(env.next).toHaveBeenCalledOnce();
});
it("keeps a failed budget save in the same question", async () => {
  env.budget.mockRejectedValue(new Error("Denied"));
  render(<StartBudget org={org} onContinue={env.next} />);
  await userEvent.click(screen.getByRole("button", { name: "$25" }));
  await proceed();
  expect(screen.getByRole("alert")).toHaveTextContent("weren't saved");
  expect(env.next).not.toHaveBeenCalled();
});
it("keeps the slider above zero and supports no ceiling", async () => {
  render(<StartBudget org={{ ...org, monthly_budget_usd: "100" }} onContinue={env.next} />);
  fireEvent.change(screen.getByRole("slider"), { target: { value: "0" } });
  expect(screen.getByRole("slider")).toHaveValue("1");
  await userEvent.click(screen.getByRole("button", { name: "No limit" }));
  await proceed();
  expect(env.budget).toHaveBeenCalledWith("company", null, undefined);
});
it("never offers a budget or approval change without its effective permission", async () => {
  env.permissions.add(Perm.orgSettings);
  render(<StartOrganizationSettings org={org} onContinue={env.next} />);
  expect(screen.queryByRole("slider")).not.toBeInTheDocument();
  await userEvent.click(screen.getByText("Approvals and public data"));
  expect(screen.getByText("Data policy")).toBeVisible();
  expect(screen.queryByText("Approval policy")).not.toBeInTheDocument();
  expect(env.budget).not.toHaveBeenCalled();
  await proceed();
  expect(env.next).toHaveBeenCalledOnce();
});

it("resumes a deployment question without applying a draft", () => {
  window.history.replaceState(
    null,
    "",
    "/onboarding?start-step=admin.deployment&workspace=company&question=announcement",
  );
  render(<StartDeployment org={org} onContinue={env.next} />);
  expect(screen.getByRole("textbox", { name: "Team announcement" })).toBeVisible();
  expect(env.save).not.toHaveBeenCalled();
});

it("does not let a hidden deployment flow replace another step's position", () => {
  window.history.replaceState(
    null,
    "",
    "/onboarding?start-step=admin.organization&workspace=company&question=budget",
  );
  render(<StartDeployment org={org} active={false} onContinue={env.next} />);
  expect(new URLSearchParams(window.location.search).get("question")).toBe("budget");
});

const openAnnouncement = () => {
  window.history.replaceState(
    null,
    "",
    "/onboarding?start-step=admin.deployment&workspace=company&question=announcement",
  );
  render(<StartDeployment org={org} onContinue={env.next} />);
};

it("keeps an absent announcement empty when continuing without an edit", async () => {
  openAnnouncement();
  const message = screen.getByRole("textbox", { name: "Team announcement" });
  expect(message).toHaveValue("");
  expect(message).toHaveAttribute(
    "placeholder",
    "Welcome! Start a conversation with AgenticOS, or ask your team for help.",
  );
  expect(screen.getByRole("region", { name: "Live preview" })).toHaveTextContent(
    "No announcement will be displayed.",
  );
  expect(screen.getByRole("region", { name: "Live preview" })).not.toContainElement(message);
  await proceed();
  expect(env.save).not.toHaveBeenCalled();
});

it("previews a typed announcement and saves it only after continuing", async () => {
  openAnnouncement();
  await userEvent.type(
    screen.getByRole("textbox", { name: "Team announcement" }),
    "Welcome Northwind",
  );
  expect(screen.getByRole("region", { name: "Live preview" })).toHaveTextContent(
    "Welcome Northwind",
  );
  expect(env.save).not.toHaveBeenCalled();
  await proceed();
  expect(env.save).toHaveBeenCalledWith({ announcement: "Welcome Northwind" });
});

it("preserves an existing announcement", async () => {
  env.settings.announcement = "Our existing welcome";
  openAnnouncement();
  expect(screen.getByRole("textbox", { name: "Team announcement" })).toHaveValue(
    "Our existing welcome",
  );
  await proceed();
  expect(env.save).not.toHaveBeenCalled();
});

it("allows clearing an existing welcome message", async () => {
  env.settings.announcement = "Existing welcome";
  openAnnouncement();
  await userEvent.clear(screen.getByRole("textbox", { name: "Team announcement" }));
  expect(screen.getByRole("textbox", { name: "Team announcement" })).toHaveAttribute(
    "placeholder",
    "Welcome! Start a conversation with AgenticOS, or ask your team for help.",
  );
  await proceed();
  expect(env.save).toHaveBeenCalledWith({ announcement: null });
});

it("shows every deployment extras link without expanding a section", () => {
  window.history.replaceState(
    null,
    "",
    "/onboarding?start-step=admin.deployment&workspace=company&question=extras",
  );
  render(<StartDeployment org={org} onContinue={env.next} />);
  const links = screen.getAllByRole("link", { name: /Open settings/ });
  expect(links).toHaveLength(4);
  for (const [index, href] of [
    "/admin/settings?section=identity",
    "/orgs/company/members?tab=voice",
    "/admin/settings?section=services",
    "/admin/settings?section=notices",
  ].entries()) {
    expect(links[index]).toBeVisible();
    expect(links[index]).toHaveAttribute("href", href);
    expect(links[index]).toHaveAttribute("target", "_blank");
  }
  expect(document.querySelector("details")).not.toBeInTheDocument();
});

it("selects and saves a budget in whole dollars", async () => {
  render(<StartBudget org={{ ...org, monthly_budget_usd: "100" }} onContinue={env.next} />);
  const slider = screen.getByRole("slider");
  expect(slider).toHaveAttribute("step", "1");
  fireEvent.change(slider, { target: { value: "354.4" } });
  expect(slider).toHaveValue("354");
  expect(slider).toHaveAttribute("aria-valuetext", "$354");
  await proceed();
  expect(env.budget).toHaveBeenCalledWith("company", "354", {
    monthly_budget_usd: { amount: "354", currency: "USD" },
  });
});

it("still leaves the step when its settings could not be read", async () => {
  env.failed = true;
  const back = vi.fn();
  const { unmount } = render(<StartDeployment org={org} onContinue={env.next} onBack={back} />);
  await userEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(back).toHaveBeenCalledOnce();
  unmount();

  env.permissionsFailed = true;
  render(<StartOrganizationSettings org={org} onContinue={env.next} onBack={back} />);
  await userEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(back).toHaveBeenCalledTimes(2);
});

it("still leaves the step while its settings are loading", async () => {
  env.loading = true;
  const back = vi.fn();
  const { unmount } = render(<StartDeployment org={org} onContinue={env.next} onBack={back} />);
  await userEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(back).toHaveBeenCalledOnce();
  unmount();

  render(<StartOrganizationSettings org={org} onContinue={env.next} onBack={back} />);
  await userEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(back).toHaveBeenCalledTimes(2);
});

it("keeps a separate announcement preview in sync and saves its tone on Continue", async () => {
  openAnnouncement();
  const preview = screen.getByRole("region", { name: "Live preview" });
  const editor = screen.getByRole("textbox", { name: "Team announcement" });
  expect(preview).not.toContainElement(editor);
  expect(screen.getAllByRole("textbox")).toHaveLength(1);
  await userEvent.clear(editor);
  await userEvent.type(editor, "Support hours: 9–17");
  await userEvent.click(screen.getByRole("button", { name: /^Notice$/ }));
  expect(preview.querySelector("[data-level]")).toHaveAttribute("data-level", "warning");
  expect(preview).toHaveTextContent("Support hours: 9–17");
  expect(editor).toHaveValue("Support hours: 9–17");
  expect(env.save).not.toHaveBeenCalled();
  await proceed();
  expect(env.save).toHaveBeenCalledWith({
    announcement: "Support hours: 9–17",
    announcement_level: "warning",
  });
});
it("keeps optional controls collapsed and opens their actual settings destination", async () => {
  env.permissions = new Set([Perm.orgSettings]);
  render(<StartOrganizationSettings org={org} onContinue={env.next} />);
  const groups = document.querySelectorAll("details");
  expect(groups).toHaveLength(3);
  for (const group of groups) expect(group).not.toHaveAttribute("open");
  expect(screen.getByRole("link", { name: "Open assistant settings" })).not.toBeVisible();
  await userEvent.click(screen.getByText("Organization assistants and automation"));
  expect(screen.getByRole("link", { name: "Open assistant settings" })).toHaveAttribute(
    "href",
    "/orgs/company/members?tab=assistant",
  );
  expect(screen.getByRole("link", { name: "All organization settings ↗" })).toHaveAttribute(
    "href",
    "/orgs/company/members?tab=profile",
  );
});

it("does not offer the organization profile editor to a budget-only operator", async () => {
  env.permissions = new Set([Perm.budgetsManage]);
  render(<StartOrganizationSettings org={org} onContinue={env.next} />);
  await userEvent.click(screen.getByRole("button", { name: "Keep current settings" }));
  expect(
    screen.queryByRole("link", { name: "All organization settings ↗" }),
  ).not.toBeInTheDocument();
  expect(screen.getByText("Organization assistants and automation")).toBeVisible();
});

it("accepts a precise monthly cap through its labelled input without writing on mount", async () => {
  render(<StartBudget org={org} onContinue={env.next} />);
  const field = screen.getByRole("textbox", { name: "Budget (USD)" });
  expect(env.budget).not.toHaveBeenCalled();
  fireEvent.change(field, { target: { value: "1250.12" } });
  expect(field).toHaveValue("1250.12");
  await proceed();
  expect(env.budget).toHaveBeenCalledWith("company", "1250.12", {
    monthly_budget_usd: { amount: "1250.12", currency: "USD" },
  });
});
it("keeps an invalid budget editable with a linked error and no save", async () => {
  render(<StartBudget org={org} onContinue={env.next} />);
  const field = screen.getByRole("textbox", { name: "Budget (USD)" });
  fireEvent.change(field, { target: { value: "-2" } });
  expect(field).toHaveValue("-2");
  await proceed();
  expect(field).toHaveAttribute("aria-invalid", "true");
  expect(screen.getByText("Choose a positive amount, or no limit.")).toHaveAttribute(
    "role",
    "alert",
  );
  expect(field.getAttribute("aria-describedby")).toContain(
    screen.getByText("Choose a positive amount, or no limit.").id,
  );
  expect(env.budget).not.toHaveBeenCalled();
  expect(env.next).not.toHaveBeenCalled();
});

it("labels and saves whole slider units in the frozen reporting currency", async () => {
  env.currency = {
    currency: "PLN",
    default_currency: "PLN",
    inherited: true,
    reporting_units_per_usd: "4",
    rates: { USD: "1", PLN: "9" },
  };
  render(
    <CurrencyProvider>
      <StartBudget org={{ ...org, monthly_budget_usd: "100" }} onContinue={env.next} />
    </CurrencyProvider>,
  );
  const slider = screen.getByRole("slider", { name: "Monthly budget slider (PLN)" });
  const input = screen.getByRole("textbox", { name: "Budget (PLN)" });
  expect(input).toHaveValue("400");
  expect(env.budget).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: /100/ }));
  expect(input).toHaveValue("100");
  fireEvent.change(slider, { target: { value: "354.4" } });
  expect(slider).toHaveValue("354");
  expect(input).toHaveValue("354");
  expect(env.budget).not.toHaveBeenCalled();
  await proceed();
  expect(env.budget).toHaveBeenCalledWith("company", "88.5", {
    monthly_budget_usd: { amount: "354", currency: "PLN" },
  });
});

it("holds currency-dependent choices until the reporting quote is available", async () => {
  render(
    <CurrencyProvider>
      <StartBudget org={{ ...org, monthly_budget_usd: "100" }} onContinue={env.next} />
    </CurrencyProvider>,
  );
  expect(screen.getByRole("textbox", { name: "Budget (—)" })).toBeDisabled();
  expect(screen.getByRole("slider")).toBeDisabled();
  for (const preset of screen.getAllByRole("button", { name: "—" })) {
    expect(preset).toBeDisabled();
  }
  expect(env.budget).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Keep current settings" }));
  expect(env.budget).not.toHaveBeenCalled();
  expect(env.next).toHaveBeenCalledOnce();
});

it("runs deployment setup before the first organization without a fake destination or automatic completion", async () => {
  window.history.replaceState(
    null,
    "",
    "/onboarding?start-scope=deployment&start-step=admin.deployment",
  );
  render(<StartDeployment onContinue={env.next} />);
  expect(env.next).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Save and continue" }));
  expect(screen.getByRole("heading", { name: "A first hello for your team?" })).toBeVisible();
  expect(screen.queryByText("Northwind")).not.toBeInTheDocument();
  expect(env.next).not.toHaveBeenCalled();
});

it("lets a verified installation administrator require MFA during the access step", async () => {
  const deployment = <StartDeployment org={org} onContinue={env.next} />;
  const view = render(deployment);
  const toggle = screen.getByRole("switch", { name: "Require two-step verification" });
  expect(toggle).toBeDisabled();
  expect(toggle).toHaveAccessibleDescription(
    "Everyone must complete two-step verification before accessing this installation.",
  );
  expect(screen.getByText("Authenticator setup")).toBeVisible();
  env.verified = true;
  view.rerender(<StartDeployment org={org} onContinue={env.next} />);
  await userEvent.click(toggle);
  expect(env.save).not.toHaveBeenCalled();
  await proceed();
  expect(env.save).toHaveBeenCalledWith({ require_mfa: true });
});

it("offers the organization MFA policy only to organization settings administrators", async () => {
  env.verified = true;
  env.setMfaPolicy.mockResolvedValue({ ...org, require_mfa: true });
  const view = render(<StartOrganizationSettings org={org} onContinue={env.next} />);
  expect(screen.queryByRole("switch", { name: "Require two-step verification" })).toBeNull();

  env.permissions.add(Perm.orgSettings);
  view.rerender(<StartOrganizationSettings org={org} onContinue={env.next} />);
  await userEvent.click(screen.getByRole("switch", { name: "Require two-step verification" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(
    within(dialog).getByRole("button", { name: "Require two-step verification" }),
  );
  expect(env.setMfaPolicy).toHaveBeenCalledWith(org.id, true);
});
