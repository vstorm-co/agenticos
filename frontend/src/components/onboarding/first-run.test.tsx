import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { Onboarding } from "@/lib/onboarding-api";
import { useAuthStore } from "@/stores";
import type { User } from "@/types";
import { FirstRun } from "./first-run";

const env = vi.hoisted(() => ({
  personal: false,
  search: "",
  gateway: true,
  profiles: [] as object[],
  createOrg: vi.fn(),
  switchOrg: vi.fn(),
  finish: vi.fn(),
  push: vi.fn(),
  ready: true,
  notify: vi.fn(),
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
vi.mock("sonner", () => ({ toast: { info: env.notify } }));
vi.mock("@/hooks/use-finish-setup", () => ({
  useFinishSetup: () => ({ ready: env.ready, pending: false, finish: env.finish }),
}));
vi.mock("@/hooks/use-model-providers", () => ({
  useModelProfiles: () => ({ profiles: env.profiles, loaded: true }),
}));
vi.mock("@/hooks/use-subscription-accounts", () => ({
  useSubscriptionAccounts: () => ({ accounts: { data: { enabled: env.gateway } } }),
}));
vi.mock("@/components/branding/branding-provider", () => ({
  useBranding: () => ({ appName: "AgenticOS" }),
}));
vi.mock("@/components/branding/brand-mark", () => ({ BrandMark: () => null }));
vi.mock("./start-language", () => ({ StartLanguage: () => null }));
vi.mock("@/components/model-source/model-source", () => ({
  ModelSource: ({
    first,
    onReady,
  }: {
    first: string;
    onReady: (profile: object, name: string) => void;
  }) => <button onClick={() => onReady({ id: "p1" }, "ChatGPT")}>{`connect ${first}`}</button>,
}));
const data = { organization_id: "org", agents: [], scopes: [] } as unknown as Onboarding;

beforeEach(() => {
  vi.clearAllMocks();
  Object.assign(env, {
    personal: false,
    search: "",
    gateway: true,
    profiles: [],
    ready: true,
  });
  env.finish.mockResolvedValue({ closedSignup: true });
  env.createOrg.mockResolvedValue({ id: "created" });
  useAuthStore.setState({ user: { id: "owner", is_app_admin: true } as User });
});

it("goes from a source to a connected model and straight to a new chat", async () => {
  const user = userEvent.setup();
  render(<FirstRun data={data} />);
  const [subscription, key] = screen.getAllByRole("radio");
  expect(subscription).toBeChecked();
  await user.click(key!);
  await user.click(screen.getByRole("button", { name: "Next" }));
  await user.click(screen.getByRole("button", { name: "connect key" }));

  expect(screen.getByRole("status")).toHaveTextContent("ChatGPT is connected");
  expect(env.finish).toHaveBeenCalledExactlyOnceWith({ id: "p1" });
  await waitFor(() =>
    expect(env.push).toHaveBeenCalledExactlyOnceWith(expect.stringMatching(/answerer=agenticos/)),
  );
  // An open sign-up was closed without a question, so it is said.
  expect(env.notify).toHaveBeenCalledWith(expect.stringMatching(/join by invitation/));
});

it("waits for what finishing needs, and says nothing about a sign-up it left alone", async () => {
  env.ready = false;
  env.finish.mockResolvedValue({ closedSignup: false });
  const user = userEvent.setup();
  const { rerender } = render(<FirstRun data={data} />);
  await user.click(screen.getByRole("button", { name: "Next" }));
  await user.click(screen.getByRole("button", { name: "connect subscription" }));
  expect(env.finish).not.toHaveBeenCalled();
  env.ready = true;
  rerender(<FirstRun data={data} />);
  await waitFor(() => expect(env.push).toHaveBeenCalledOnce());
  expect(env.notify).not.toHaveBeenCalled();
});

it("says why the chat did not open, and tries again", async () => {
  env.finish.mockRejectedValueOnce(new Error("Network down"));
  const user = userEvent.setup();
  render(<FirstRun data={data} />);
  await user.click(screen.getByRole("button", { name: "Next" }));
  await user.click(screen.getByRole("button", { name: "connect subscription" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Network down");
  expect(env.push).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(env.push).toHaveBeenCalledOnce());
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
  expect(env.finish).toHaveBeenCalledWith(expect.objectContaining({ id: "p2" }));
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
