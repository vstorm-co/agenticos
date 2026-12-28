import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { botPatch, EditChannelDialog, type ChannelBotDraft } from "./edit-channel-dialog";
import { apiClient } from "@/lib/api-client";
import type { ResourceUsage } from "@/lib/housekeeping-api";
import type { ChannelBot } from "@/types/channels";

vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn() },
}));
vi.mock("@/hooks/use-organizations", async (original) => ({
  ...(await original<typeof import("@/hooks/use-organizations")>()),
  useTenantId: () => "org-1",
}));
vi.mock("@/hooks/use-channel-bots", () => ({
  useChannelBot: () => null,
}));
vi.mock("@/components/channels/transcription-fields", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/channels/transcription-fields")>()),
  TranscriptionFields: () => null,
}));

const USAGE: ResourceUsage = {
  resource_type: "channel_bot",
  resource_id: "b1",
  last_used_at: "2026-12-20T09:00:00Z",
  last_used_by_user_id: null,
  unused_since: null,
  as_of: null,
  keep: null,
  cost_30d_usd: null,
  fires_30d: null,
  read_days_60d: null,
  syncs_30d: null,
  dependants: [],
  hidden_dependants: 0,
};

beforeEach(() => {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path === "/housekeeping/resources/channel_bot/b1/usage") return USAGE;
    throw new Error(`unexpected GET ${path}`);
  });
});

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const ENDPOINT = "https://agenticos.example.com/api/v1/feishu/b1/events";

function bot(overrides: Partial<ChannelBot> = {}): ChannelBot {
  return {
    id: "b1",
    platform: "feishu",
    name: "Ops assistant",
    is_active: true,
    webhook_mode: true,
    webhook_url: null,
    api_base_url: null,
    access_policy: {
      mode: "open",
      whitelist: [],
      allowed_groups: [],
      require_link: false,
      rate_limit_rpm: 10,
      denied_message: "Denied",
    },
    has_webhook_secret: true,
    has_slack_signing_secret: false,
    has_slack_app_token: false,
    has_command_token: false,
    command_url: null,
    feishu_region: "intl",
    feishu_tenant_key: "tenant_1",
    feishu_app_id: "cli_a1b2c3d4e5f6",
    messaging_endpoint: ENDPOINT,
    ack_reaction: null,
    stream_answers: true,
    step_display: "timeline",
    rate_answers: true,
    connection: null,
    transcribe_voice_notes: true,
    speech_to_text_provider: null,
    speech_to_text_model: null,
    speech_to_text_secret_id: null,
    agents: [],
    created_at: "2026-12-21T09:00:00Z",
    ...overrides,
  };
}

function draft(overrides: Partial<ChannelBotDraft> = {}): ChannelBotDraft {
  return {
    name: "Ops assistant",
    token: "",
    serverUrl: "",
    webhookSecret: "",
    signingSecret: "",
    appToken: "",
    commandToken: "",
    discordGuilds: "",
    whatsappPhoneNumberId: "",
    whatsappAccountId: "",
    whatsappVerifyToken: "",
    feishuVerificationToken: "",
    whatsappLateTemplate: null,
    webhookMode: true,
    respondToBroadcasts: false,
    answerUnlinkedDirect: false,
    acceptCustomerFiles: false,
    answerStyle: {
      ack_reaction: null,
      stream_answers: true,
      step_display: "timeline",
      rate_answers: true,
    },
    transcription: { mode: "inherit", provider: null, model: null, secretId: null },
    ...overrides,
  };
}

function show(current: ChannelBot, onSubmit = vi.fn().mockResolvedValue(undefined)) {
  render(
    <EditChannelDialog
      bot={current}
      onOpenChange={vi.fn()}
      onSubmit={onSubmit}
      isPending={false}
    />,
    { wrapper },
  );
  return onSubmit;
}

describe("editing a Feishu / Lark bot", () => {
  it("shows the edition, the app, its usage and the request url, and no secret", async () => {
    show(bot());

    expect(await screen.findByRole("region", { name: "Usage" })).toBeVisible();
    expect(screen.getByText("Lark (international)")).toBeInTheDocument();
    expect(screen.getByText("cli_a1b2c3d4e5f6")).toBeInTheDocument();
    expect(screen.getByText("tenant_1")).toBeInTheDocument();
    expect(screen.getByText(/not a live connection test/)).toBeInTheDocument();
    expect(
      document.querySelector("#edit-channel-broadcasts, #edit-channel-rate-answers"),
    ).toBeNull();
    expect(screen.getByText(ENDPOINT)).toBeInTheDocument();
    for (const label of ["Replace App Secret", "Encrypt Key", "Verification Token"]) {
      const input = screen.getByLabelText(label, { exact: false });
      expect(input).toHaveAttribute("type", "password");
      expect(input).toHaveValue("");
    }
  });

  it("keeps the China edition visible when switching a socket bot to webhook setup", () => {
    show(
      bot({
        feishu_region: "cn",
        webhook_mode: false,
        has_webhook_secret: false,
        messaging_endpoint: null,
      }),
    );
    expect(screen.getByText("Feishu (China)")).toBeInTheDocument();
    expect(screen.queryByText("Lark (international)")).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: /Webhook/ }));
    expect(screen.getByText("Feishu (China)")).toBeInTheDocument();
    expect(screen.queryByRole("radiogroup", { name: "Edition" })).toBeNull();
  });

  it("does not imply a connection or guess the region when configuration is incomplete", () => {
    show(bot({ feishu_region: null, messaging_endpoint: null }));
    expect(screen.getByText(/Check the app, tenant/)).toBeInTheDocument();
    expect(screen.queryByText("Feishu (China)")).toBeNull();
  });

  it("offers no way to change the edition or the app", () => {
    show(bot());

    expect(screen.queryByRole("radiogroup", { name: "Edition" })).toBeNull();
    expect(screen.queryByLabelText("App ID", { exact: true })).toBeNull();
  });

  it("switches away from webhook without submitting hidden credentials", () => {
    const save = show(bot());
    fireEvent.change(screen.getByLabelText(/Encrypt Key/), { target: { value: "hidden-value" } });
    fireEvent.click(screen.getByRole("radio", { name: /WebSocket/ }));
    expect(screen.queryByText(ENDPOINT)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(save).toHaveBeenCalledWith("b1", { webhook_mode: false });
  });

  it("requires new keys to switch from a socket to a webhook", () => {
    const save = show(
      bot({ webhook_mode: false, has_webhook_secret: false, messaging_endpoint: null }),
    );
    expect(screen.getByText(/card.action.trigger/)).toBeInTheDocument();
    expect(screen.queryByText(/not a live connection test/)).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: /Webhook/ }));
    const button = screen.getByRole("button", { name: "Save" });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Encrypt Key/), { target: { value: "new-encrypt" } });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Verification Token/), {
      target: { value: "new-verification" },
    });
    fireEvent.click(button);
    expect(save).toHaveBeenCalledWith("b1", {
      webhook_mode: true,
      webhook_secret: "new-encrypt",
      feishu_verification_token: "new-verification",
    });
  });

  it("sends only the secret somebody typed", () => {
    const onSubmit = show(bot());
    fireEvent.change(screen.getByLabelText("Verification Token", { exact: false }), {
      target: { value: "a-new-verification-token" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(onSubmit).toHaveBeenCalledWith("b1", {
      feishu_verification_token: "a-new-verification-token",
    });
  });

  it("holds back a secret too short to be sealed", () => {
    show(bot());
    fireEvent.change(screen.getByLabelText("Encrypt Key", { exact: false }), {
      target: { value: "short" },
    });

    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });
});

describe("what a Feishu / Lark edit sends", () => {
  it("sends nothing for an untouched form", () => {
    expect(botPatch(bot(), draft())).toEqual({});
  });

  it("sends the rotated App Secret, Encrypt Key and Verification Token each under its own key", () => {
    expect(
      botPatch(
        bot(),
        draft({
          token: "rotated-app-secret",
          webhookSecret: "rotated-encrypt-key",
          feishuVerificationToken: "rotated-verification",
        }),
      ),
    ).toEqual({
      token: "rotated-app-secret",
      webhook_secret: "rotated-encrypt-key",
      feishu_verification_token: "rotated-verification",
    });
  });

  it("never carries a Feishu key for another platform", () => {
    expect(
      botPatch(
        bot({ platform: "telegram" }),
        draft({ feishuVerificationToken: "left-over-value" }),
      ),
    ).toEqual({});
  });
});
