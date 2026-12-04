import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ComposerModelList } from "./composer-model-list";
import type { ModelProfile } from "@/types/providers";

const state = vi.hoisted(() => ({
  profiles: [] as Partial<ModelProfile>[],
  loaded: true,
}));
vi.mock("@/hooks/use-model-providers", () => ({
  useModelProfiles: () => ({ profiles: state.profiles, loaded: state.loaded }),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true, isLoading: false }),
}));
vi.mock("@/hooks/use-secrets", () => ({
  secretListQuery: () => ({ queryKey: ["secrets"], queryFn: () => new Promise(() => {}) }),
}));

const profile = (id: string, model: string, overrides: Partial<ModelProfile> = {}) => ({
  id,
  label: model,
  provider: "openrouter",
  model,
  secret_id: "k1",
  params: {},
  ...overrides,
});

const AGENT_MODEL = {
  profile_id: "p-agent",
  provider: "anthropic",
  model: "claude-opus-4-1",
  label: "Opus",
};

function mount(props: Partial<Parameters<typeof ComposerModelList>[0]> = {}, keys = 1) {
  const client = new QueryClient();
  client.setQueryData(["secrets"], {
    items: Array.from({ length: keys }, (_, index) => ({
      id: `k${index + 1}`,
      name: `OpenRouter-${index + 1}`,
      purpose: "openrouter",
    })),
    total: keys,
  });
  const onPick = vi.fn();
  const onBrowse = vi.fn();
  render(
    <QueryClientProvider client={client}>
      <ComposerModelList
        agentModel={AGENT_MODEL}
        value={null}
        onPick={onPick}
        onBrowse={onBrowse}
        {...props}
      />
    </QueryClientProvider>,
  );
  return { onPick, onBrowse };
}

beforeEach(() => {
  state.loaded = true;
  state.profiles = [
    profile("p-agent", "claude-opus-4-1", { provider: "anthropic" }),
    profile("p-1", "openai/gpt-5"),
    profile("p-2", "openai/gpt-5", { secret_id: "k2" }),
    profile("p-tts", "openai/tts-1", { chat_capable: false }),
  ];
});

describe("the chat's short model list", () => {
  it("offers the agent's own model first, then the models that can chat", () => {
    mount();

    const rows = screen.getAllByRole("radio");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("Agent's model");
    expect(rows[0]).toBeChecked();
    expect(screen.queryByText("tts-1")).toBeNull();
  });

  it("picks a profile, which carries the model, key and endpoint the library would save", async () => {
    const { onPick } = mount();

    await userEvent.click(screen.getAllByRole("radio")[1]!);

    expect(onPick).toHaveBeenCalledWith("p-1");
  });

  it("goes back to the agent's model by picking its row", async () => {
    const { onPick } = mount({ value: "p-1" });

    expect(screen.getAllByRole("radio")[1]).toBeChecked();
    await userEvent.click(screen.getAllByRole("radio")[0]!);

    expect(onPick).toHaveBeenCalledWith(null);
  });

  it("names a model's key only where its provider has more than one", () => {
    mount({}, 2);

    expect(screen.getByText("OpenRouter-1")).toBeInTheDocument();
    expect(screen.getByText("OpenRouter-2")).toBeInTheDocument();
  });

  it("names no key where the provider has one", () => {
    mount({}, 1);

    expect(screen.queryByText("OpenRouter-1")).toBeNull();
  });

  it("opens the whole library one step further, for whoever may add models", async () => {
    const { onBrowse } = mount();

    await userEvent.click(screen.getByRole("button", { name: "Browse all models…" }));

    expect(onBrowse).toHaveBeenCalledOnce();
  });

  it("offers no library to a member who may not add a model", () => {
    mount({ onBrowse: undefined });

    expect(screen.queryByRole("button", { name: "Browse all models…" })).toBeNull();
  });
});
