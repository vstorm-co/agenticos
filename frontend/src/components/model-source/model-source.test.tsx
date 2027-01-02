import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "@/lib/api-error";
import { beforeEach, expect, it, vi } from "vitest";

import { Perm } from "@/types/permissions";

import { ModelSource } from "./model-source";

const env = vi.hoisted(() => ({
  held: [] as string[],
  gateway: true,
  accounts: [] as object[],
  profiles: [] as object[],
  secrets: [] as object[],
  listing: vi.fn(),
  create: vi.fn(),
  rotate: vi.fn(),
  createProfile: vi.fn(),
  selectModel: vi.fn(),
  accountModels: vi.fn(),
  local: vi.fn(),
}));
const providers = vi.hoisted(() => ({
  useModelProviders: () => ({
    profiles: env.profiles,
    createProfile: { mutateAsync: env.createProfile, isPending: false },
  }),
}));
vi.mock("@/hooks", () => providers);
vi.mock("@/hooks/use-model-providers", () => ({
  ...providers,
  requestProviderModels: env.listing,
  useLocalModels: env.local,
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (permission: string) => env.held.includes(permission) }),
}));
vi.mock("@/hooks/use-secrets", () => ({
  useSecrets: () => ({
    secrets: env.secrets,
    create: { mutateAsync: env.create },
    rotate: { mutateAsync: env.rotate },
  }),
  useSecretPurposes: () => ({
    purposes: [{ id: "openai", help_url: "https://keys.example.com" }],
  }),
}));
vi.mock("@/hooks/use-subscription-accounts", () => ({
  useSubscriptionAccounts: () => ({
    scope: "s",
    accounts: {
      data: { enabled: env.gateway, items: env.accounts },
      error: null,
      isLoading: false,
    },
    selectModel: { mutateAsync: env.selectModel, isPending: false },
    isCurrentScope: () => true,
  }),
}));
vi.mock("@/lib/subscription-accounts-api", async (original) => ({
  ...(await original<object>()),
  listSubscriptionAccountModels: env.accountModels,
}));
vi.mock("@/components/settings/subscription-accounts", () => ({
  SubscriptionSignInDialog: ({ provider }: { provider: string }) => <p>signing in: {provider}</p>,
}));
vi.mock("@/components/agents/subscription-model-form", () => ({
  SubscriptionModelForm: () => <p>pick by hand</p>,
}));
vi.mock("./other-providers", () => ({
  OtherProviders: ({ kind }: { kind: string }) => <p>all: {kind}</p>,
}));

const ready = vi.fn();
const open = async (way: RegExp) => {
  const user = userEvent.setup();
  render(<ModelSource onReady={ready} />);
  await user.click(screen.getByRole("button", { name: way }));
  return user;
};
const model = (id: string) => ({ id, kind: "chat", label: id });
const created = (body: object) => ({ id: "new", kind: "chat", is_enabled: true, ...body });

beforeEach(() => {
  vi.clearAllMocks();
  env.held = [Perm.secretsCreate];
  env.gateway = true;
  env.accounts = [];
  env.profiles = [];
  env.secrets = [];
  env.create.mockResolvedValue({ id: "s1" });
  env.rotate.mockResolvedValue({ id: "s1" });
  env.createProfile.mockImplementation(async (body: object) => created(body));
  env.listing.mockResolvedValue({ source: "live", items: [model("gpt-5.5")] });
  env.local.mockReturnValue({ data: { server: null }, error: null, isFetching: false });
});

it("offers no sign-in where the deployment has no gateway for it", () => {
  env.gateway = false;
  render(<ModelSource onReady={ready} />);
  expect(screen.queryByRole("button", { name: /Subscription/ })).toBeNull();
  expect(screen.getByRole("button", { name: /API key/ })).toBeVisible();
});

it("offers a model the organization has already", async () => {
  const profile = {
    id: "p1",
    provider: "ollama",
    model: "qwen3:32b",
    label: "House model",
    kind: "chat",
    is_enabled: true,
    secret_id: null,
    fallback_profile_ids: [],
  };
  env.profiles = [profile];
  render(<ModelSource onReady={ready} />);
  await userEvent.click(screen.getByRole("button", { name: /Already connected/ }));
  expect(ready).toHaveBeenCalledWith(profile, expect.any(String));
});

it("stores a key, tries it, and is ready on a model from the provider's list", async () => {
  const user = await open(/API key/);
  expect(screen.getByRole("link", { name: "Where to find it" })).toHaveAttribute(
    "href",
    "https://keys.example.com",
  );
  await user.type(screen.getByLabelText("OpenAI key"), "sk-good");
  await user.click(screen.getByRole("button", { name: "Connect" }));
  expect(env.create).toHaveBeenCalledWith({
    name: "OpenAI",
    value: { kind: "api_key", api_key: "sk-good" },
    purpose: "openai",
  });
  expect(env.createProfile).toHaveBeenCalledWith(
    expect.objectContaining({ provider: "openai", model: "gpt-5.5", secret_id: "s1" }),
  );
  expect(ready).toHaveBeenCalledWith(expect.objectContaining({ id: "new" }), "OpenAI");
});

it("runs nothing on a refused key, and the next one replaces it", async () => {
  env.listing.mockResolvedValueOnce({ source: "catalog", items: [model("gpt-5.5")] });
  const user = await open(/API key/);
  const field = screen.getByLabelText("OpenAI key");
  await user.type(field, "sk-bad");
  await user.click(screen.getByRole("button", { name: "Connect" }));
  expect(await screen.findByText(/OpenAI did not accept this key/)).toBeVisible();
  expect(ready).not.toHaveBeenCalled();
  await user.clear(field);
  await user.type(field, "sk-good");
  await user.click(screen.getByRole("button", { name: "Connect" }));
  expect(env.rotate).toHaveBeenCalledWith({
    id: "s1",
    value: { kind: "api_key", api_key: "sk-good" },
  });
  expect(env.create).toHaveBeenCalledTimes(1);
  expect(ready).toHaveBeenCalledTimes(1);
});

it("stores a new key beside a refused one the vault held, and never replaces that", async () => {
  env.secrets = [{ id: "v1", name: "OpenAI", kind: "api_key", purpose: "openai" }];
  env.listing.mockResolvedValueOnce({ source: "catalog", items: [model("gpt-5.5")] });
  env.create.mockRejectedValueOnce(
    new ApiError(409, "taken", {
      error: { code: "ALREADY_EXISTS", message: "taken", details: { name: "OpenAI" } },
    }),
  );
  const user = await open(/API key/);
  await user.click(screen.getByRole("button", { name: "Use OpenAI from the vault" }));
  expect(await screen.findByText(/OpenAI did not accept this key/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Use OpenAI from the vault" })).toBeVisible();
  await user.type(screen.getByLabelText("OpenAI key"), "sk-good");
  await user.click(screen.getByRole("button", { name: "Connect" }));
  expect(env.rotate).not.toHaveBeenCalled();
  expect(env.create).toHaveBeenLastCalledWith(expect.objectContaining({ name: "OpenAI 2" }));
  expect(ready).toHaveBeenCalledTimes(1);
});

it("says why a key could not be stored", async () => {
  env.create.mockRejectedValue(new Error("no"));
  const user = await open(/API key/);
  await user.type(screen.getByLabelText("OpenAI key"), "sk");
  await user.click(screen.getByRole("button", { name: "Connect" }));
  expect(await screen.findByRole("alert")).toBeVisible();
  expect(ready).not.toHaveBeenCalled();
});

it("without the right to store keys, offers only one the vault holds", async () => {
  env.held = [];
  env.secrets = [{ id: "v1", name: "Team key", kind: "api_key", purpose: "openai" }];
  const user = await open(/API key/);
  expect(screen.queryByLabelText("OpenAI key")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Use Team key from the vault" }));
  expect(env.listing.mock.calls[0]?.[2]).toBe("v1");
  expect(ready).toHaveBeenCalledTimes(1);
});

it("picks from the models found on a server, warning about one without tools", async () => {
  env.local.mockReturnValue({
    data: {
      server: {
        base_url: "http://ollama:11434/v1",
        models: [
          { id: "qwen3:32b", size_bytes: 20_200_000_000, tools: true },
          { id: "gemma3:12b", size_bytes: null, tools: false },
        ],
      },
    },
    error: null,
    isFetching: false,
  });
  const user = await open(/Local model/);
  expect(screen.getByRole("radio", { name: /qwen3:32b/ })).toBeChecked();
  expect(screen.queryByText(/cannot use tools/)).toBeNull();
  await user.click(screen.getByRole("radio", { name: /gemma3:12b/ }));
  expect(screen.getByText(/cannot use tools/)).toBeVisible();
  await user.click(screen.getByRole("radio", { name: /qwen3:32b/ }));
  await user.click(screen.getByRole("button", { name: "Use qwen3:32b" }));
  expect(env.createProfile).toHaveBeenCalledWith(
    expect.objectContaining({
      provider: "ollama",
      model: "qwen3:32b",
      secret_id: null,
      base_url: "http://ollama:11434/v1",
    }),
  );
  expect(ready).toHaveBeenCalledWith(expect.anything(), "qwen3:32b");
});

it("asks for an address when no server answered, and looks there", async () => {
  const user = await open(/Local model/);
  expect(screen.getByRole("heading", { name: "No Ollama answered" })).toBeVisible();
  await user.type(screen.getByLabelText("Address of the Ollama server"), "10.0.0.5:11434");
  await user.click(screen.getByRole("button", { name: "Look there" }));
  expect(env.local).toHaveBeenLastCalledWith("http://10.0.0.5:11434");
});

const account = { name: "a.json", provider: "codex", disabled: false, unavailable: false };

it("asks for a sign-in, and goes straight on with an account that is there", async () => {
  const user = await open(/Subscription/);
  await user.click(screen.getByRole("button", { name: /ChatGPT/ }));
  expect(screen.getByText("signing in: codex")).toBeVisible();
  expect(ready).not.toHaveBeenCalled();
});

it("chooses the everyday model of an account that is signed in", async () => {
  env.accounts = [account];
  env.accountModels.mockResolvedValue(["gpt-5.5"]);
  env.selectModel.mockResolvedValue({ model: "pin/gpt-5.5" });
  const user = await open(/Subscription/);
  await user.click(screen.getByRole("button", { name: /ChatGPT/ }));
  await vi.waitFor(() =>
    expect(ready).toHaveBeenCalledWith(
      expect.objectContaining({ model: "pin/gpt-5.5" }),
      "ChatGPT",
    ),
  );
  expect(screen.queryByText(/signing in/)).toBeNull();
});

it("asks which model when the account's list cannot be read", async () => {
  env.accounts = [account];
  env.accountModels.mockRejectedValue(new Error("offline"));
  const user = await open(/Subscription/);
  await user.click(screen.getByRole("button", { name: /ChatGPT/ }));
  expect(await screen.findByText("pick by hand")).toBeVisible();
});

it("goes back to the sources, and on to every provider", async () => {
  const user = await open(/API key/);
  await user.click(screen.getByRole("button", { name: "Another provider" }));
  expect(await screen.findByText("all: hosted")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Change source" }));
  expect(screen.getByRole("button", { name: /Local model/ })).toBeVisible();
});
