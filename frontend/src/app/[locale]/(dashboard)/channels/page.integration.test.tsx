import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ChannelsPage from "./page";
import { apiClient } from "@/lib/api-client";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { useOrgStore } from "@/stores";
import type { ChannelBot } from "@/types/channels";

vi.mock("@/lib/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api-client")>();
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { toast } from "sonner";

const permissions = {
  can: vi.fn(() => true),
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
};
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => permissions }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function bot(overrides: Partial<ChannelBot> = {}): ChannelBot {
  return {
    id: "b1",
    platform: "mattermost",
    name: "Acme Support",
    is_active: true,
    webhook_mode: false,
    webhook_url: null,
    api_base_url: "https://mattermost.acme.com",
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
    ack_reaction: null,
    stream_answers: true,
    step_display: "timeline",
    rate_answers: true,
    connection: null,
    transcribe_voice_notes: true,
    speech_to_text_provider: null,
    speech_to_text_model: null,
    speech_to_text_secret_id: null,
    agents: [
      {
        exposure_id: "e1",
        is_active: true,
        id: "a1",
        name: "Support",
        slug: "support",
        has_avatar: false,
      },
    ],
    created_at: "2026-08-09T18:00:00Z",
    ...overrides,
  };
}

/** The vault as the key field reads it: one organization-wide OpenAI key, one private. */
const SECRETS = [
  {
    id: "team-openai",
    name: "Team OpenAI",
    kind: "api_key",
    hint: "abcd",
    purpose: "openai",
    visibility: "org",
  },
  {
    id: "mine-openai",
    name: "My OpenAI",
    kind: "api_key",
    hint: "wxyz",
    purpose: "openai",
    visibility: "private",
  },
];

/** The housekeeping suggestions about bots the page is served. */
let findings: HousekeepingFinding[] = [];

function finding(overrides: Partial<HousekeepingFinding> = {}): HousekeepingFinding {
  return {
    id: `f-${overrides.resource_id ?? "b1"}`,
    resource_type: "channel_bot",
    resource_id: "b1",
    resource_name: "Acme Support",
    rule: "bot_unused",
    reason_key: "no_message",
    params: { days: 74, last_message_at: null, agents: 1 },
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-01T00:00:00Z",
    snoozed_until: null,
    ...overrides,
  };
}

const USAGE = {
  resource_type: "channel_bot",
  resource_id: "b1",
  last_used_at: null,
  last_used_by_user_id: null,
  unused_since: "2026-09-01T00:00:00Z",
  as_of: "2026-12-01T00:00:00Z",
  keep: null,
  cost_30d_usd: null,
  fires_30d: null,
  read_days_60d: null,
  syncs_30d: null,
  mcp: null,
  chats_30d: 3,
  dependants: [{ resource_type: "agent", resource_id: "a1", name: "Support" }],
  hidden_dependants: 0,
};

function housekeeping(path: string): unknown {
  if (path === "/housekeeping/findings") {
    return { items: findings, total: findings.length, as_of: null };
  }
  if (path === "/housekeeping/summary") {
    return {
      items: findings.length
        ? [
            {
              resource_type: "channel_bot",
              count: findings.length,
              oldest_since: "2026-11-01T00:00:00Z",
              newest_since: "2026-11-01T00:00:00Z",
              estimated_monthly_usd: null,
            },
          ]
        : [],
      as_of: "2026-12-01T00:00:00Z",
      money_visible: false,
    };
  }
  return USAGE;
}

function serve(bots: ChannelBot[]) {
  // By URL: the dialogs now also fetch the speech-to-text catalog and the
  // vault, and a single resolved value would answer those with a list of bots.
  vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
    path.startsWith("/housekeeping/")
      ? housekeeping(path)
      : path === "/agents"
        ? { items: [], total: 0 }
        : path === "/secrets"
          ? { items: SECRETS, total: SECRETS.length }
          : path === "/secrets/kinds"
            ? { items: [] }
            : path.startsWith("/providers/speech-to-text-models")
              ? {
                  items: [
                    {
                      provider: "openai",
                      name: "OpenAI",
                      models: [
                        {
                          id: "whisper-1",
                          name: "Whisper",
                          description: "Widest language coverage.",
                        },
                      ],
                    },
                  ],
                  total: 1,
                }
              : path.startsWith("/channels/bots/")
                ? // The edit form reads its one bot for what "inherit" resolves to.
                  {
                    ...bots.find((candidate) => path.endsWith(`/${candidate.id}`)),
                    inherited_speech_to_text: {
                      provider: "openai",
                      model: "whisper-1",
                      language: null,
                      pair_source: "agent",
                      language_source: null,
                      agent_name: "Support",
                      has_key: true,
                    },
                  }
                : { items: bots, total: bots.length },
  );
}

/** The reads this page made beyond the organization list every dashboard page shares. */
function gated(): unknown[] {
  return vi
    .mocked(apiClient.get)
    .mock.calls.map(([path]) => path)
    .filter((path) => path !== "/orgs");
}

async function mount() {
  render(<ChannelsPage />, { wrapper });
  await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
}

beforeEach(() => {
  vi.clearAllMocks();
  findings = [];
  permissions.can.mockReturnValue(true);
  permissions.isLoading = false;
  permissions.error = null;
});

describe("the channels page", () => {
  it("shows a permission-read failure without claiming a refusal or offering writes", () => {
    permissions.can.mockReturnValue(false);
    permissions.error = new Error("permissions unavailable");
    render(<ChannelsPage />, { wrapper });
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByText(/channels:manage/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Add channel" })).toBeNull();
  });

  it("does not flash a refusal or an empty list while permissions are loading", async () => {
    permissions.can.mockReturnValue(false);
    permissions.isLoading = true;
    serve([]);
    const view = render(<ChannelsPage />, { wrapper });
    expect(screen.queryByText(/channels:manage/)).toBeNull();
    expect(screen.queryByText("No channel registered yet")).toBeNull();
    expect(view.container.querySelector(".animate-pulse")).not.toBeNull();
    expect(screen.queryByLabelText("Show")).toBeNull();
    expect(gated()).toEqual([]);
    permissions.isLoading = false;
    permissions.can.mockReturnValue(true);
    view.rerender(<ChannelsPage />);
    expect(await screen.findByText("No channel registered yet")).toBeVisible();
    expect(screen.getByLabelText("Show")).toBeInTheDocument();
  });

  it("names each bot and the server it lives on", async () => {
    // "Mattermost" does not say which of them on a deployment with two.
    serve([bot()]);
    await mount();

    expect(await screen.findByText("Acme Support")).toBeVisible();
    expect(screen.getByText("Mattermost · https://mattermost.acme.com")).toBeVisible();
  });

  it.each([["Edit Acme Support"], ["Pause Acme Support"], ["Remove Acme Support"]])(
    "names the %s icon on hover",
    async (name) => {
      serve([bot()]);
      await mount();

      await userEvent.hover(await screen.findByRole("button", { name }));
      expect(await screen.findByRole("tooltip")).toHaveTextContent(name);
    },
  );

  it("names the agents that answer there", async () => {
    serve([bot()]);
    await mount();

    expect(await screen.findByText("@support")).toBeVisible();
  });

  it("says out loud that a bot nobody bound answers nothing", async () => {
    // Registered, live, and silent - which from a chat window is
    // indistinguishable from broken, and is why this column exists.
    serve([bot({ agents: [] })]);
    await mount();

    expect(await screen.findByText(/No agent bound/)).toBeVisible();
  });

  it("warns that a Socket Mode bot has no token to open its socket with", async () => {
    // This asserted "Signing secret" here, on a polling bot, and passed - which
    // is the bug written down as a test. Socket Mode verifies nothing inbound;
    // what it cannot start without is the xapp- token.
    serve([bot({ platform: "slack", api_base_url: null, webhook_mode: false })]);
    await mount();

    expect(await screen.findByText("No app-level token")).toBeVisible();
    expect(screen.queryByText("No signing secret")).toBeNull();
  });

  it("warns that a Slack webhook cannot verify what arrives", async () => {
    // The other transport, and the other credential: without the signing secret
    // the events route answers 500 to everything, the URL challenge included.
    serve([
      bot({
        platform: "slack",
        api_base_url: null,
        webhook_mode: true,
        has_slack_signing_secret: false,
      }),
    ]);
    await mount();

    expect(await screen.findByText("No signing secret")).toBeVisible();
  });

  it("says nothing is missing once a Socket Mode bot has its app token", async () => {
    serve([
      bot({
        platform: "slack",
        api_base_url: null,
        webhook_mode: false,
        has_slack_app_token: true,
        has_slack_signing_secret: false,
      }),
    ]);
    await mount();

    await screen.findByText("Acme Support");
    expect(screen.queryByText("No app-level token")).toBeNull();
    expect(screen.queryByText("No signing secret")).toBeNull();
  });

  it("says out loud that a live bot's connection is down", async () => {
    // The state this exists for: the row showed `Polling`, an agent bound and
    // nothing else, while the reason sat in a container log (#1351).
    serve([
      bot({
        connection: { state: "down", reason: "Add the xapp- token in the bot's settings." },
      }),
    ]);
    await mount();

    expect(await screen.findByText("Not connected")).toBeVisible();
  });

  it("carries the reason where somebody can read it", async () => {
    serve([bot({ connection: { state: "down", reason: "Add the xapp- token." } })]);
    await mount();

    expect(await screen.findByTitle("Add the xapp- token.")).toBeVisible();
  });

  it("says nothing about a connection that is up", async () => {
    serve([bot({ connection: { state: "up", reason: null } })]);
    await mount();

    await screen.findByText("Acme Support");
    expect(screen.queryByText("Not connected")).toBeNull();
  });

  it("says nothing about a connection nobody could report on", async () => {
    // No Redis, or an entry that expired. Unknown is not a fault, and a red
    // badge on every bot would be this defect pointing the other way.
    serve([bot({ connection: null })]);
    await mount();

    await screen.findByText("Acme Support");
    expect(screen.queryByText("Not connected")).toBeNull();
  });

  it("does not call a paused bot disconnected", async () => {
    // It has no connection by design, and the row already says `Paused`.
    serve([bot({ is_active: false, connection: { state: "down", reason: "stopped" } })]);
    await mount();

    expect(await screen.findByText("Paused")).toBeVisible();
    expect(screen.queryByText("Not connected")).toBeNull();
  });

  it("warns that a Mattermost webhook has no token to check", async () => {
    serve([bot({ webhook_mode: true, has_webhook_secret: false })]);
    await mount();

    expect(await screen.findByText("No webhook token")).toBeVisible();
  });

  it("says a paused bot is paused rather than showing nothing", async () => {
    serve([bot({ is_active: false })]);
    await mount();

    expect(await screen.findByText("Paused")).toBeVisible();
  });

  it("says how to get started when there are no channels", async () => {
    serve([]);
    await mount();

    expect(await screen.findByText("No channel registered yet")).toBeVisible();
  });

  it("registers a Mattermost bot from the dialog", async () => {
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(bot());
    await mount();

    await userEvent.click((await screen.findAllByRole("button", { name: "Add channel" })).at(-1)!);
    await userEvent.type(screen.getByLabelText(/Name/), "Acme Support");
    await userEvent.type(screen.getByLabelText(/Bot token/), "a-long-enough-token");
    await userEvent.type(screen.getByLabelText(/Server URL/), "https://mattermost.acme.com");
    await userEvent.click(screen.getByRole("switch", { name: "Respond to group mentions" }));
    await userEvent.click(screen.getByRole("button", { name: "Register" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/channels/bots", {
        platform: "mattermost",
        access_policy: { respond_to_broadcasts: true },
        name: "Acme Support",
        token: "a-long-enough-token",
        api_base_url: "https://mattermost.acme.com",
        ack_reaction: "eyes",
        stream_answers: true,
        step_display: "timeline",
        rate_answers: false,
      }),
    );
  });

  it("registers a bot that does not listen, or one with a pair of its own", async () => {
    // Inherit is the server's default and sends nothing; the other two say so.
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(bot());
    await mount();

    for (const [choice, sent] of [
      ["Off", { transcribe_voice_notes: false }],
      [
        "Choose",
        {
          speech_to_text_provider: "openai",
          speech_to_text_model: "whisper-1",
          // The one organization-wide key, picked by itself and sent explicitly.
          speech_to_text_secret_id: "team-openai",
        },
      ],
    ] as const) {
      await userEvent.click(
        (await screen.findAllByRole("button", { name: "Add channel" })).at(-1)!,
      );
      await userEvent.type(screen.getByLabelText(/Name/), "Acme Support");
      await userEvent.type(screen.getByLabelText(/Bot token/), "a-long-enough-token");
      await userEvent.type(screen.getByLabelText(/Server URL/), "https://mattermost.acme.com");
      // Transcription waits under More options, beside the answer style.
      await userEvent.click(screen.getByRole("button", { name: "More options" }));
      await userEvent.click(screen.getByRole("radio", { name: choice }));
      await userEvent.click(screen.getByRole("button", { name: "Register" }));

      await waitFor(() =>
        expect(apiClient.post).toHaveBeenLastCalledWith("/channels/bots", {
          platform: "mattermost",
          name: "Acme Support",
          token: "a-long-enough-token",
          api_base_url: "https://mattermost.acme.com",
          ack_reaction: "eyes",
          stream_answers: true,
          step_display: "timeline",
          rate_answers: false,
          ...sent,
        }),
      );
    }
  });

  it("refreshes externally registered plugin bots without posting a manual registration", async () => {
    serve([]);
    await mount();
    await userEvent.click((await screen.findAllByRole("button", { name: "Add channel" })).at(-1)!);
    await userEvent.click(screen.getByRole("radio", { name: /Use plugin/ }));
    serve([bot()]);
    await userEvent.click(screen.getByRole("button", { name: "Refresh channels" }));
    expect(await screen.findByText("Acme Support")).toBeVisible();
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("will not register a Mattermost bot without its server", async () => {
    // Mattermost is self-hosted: a bot that does not know its server cannot
    // reply, and the backend refuses to save one. Said before the round trip.
    serve([]);
    await mount();

    await userEvent.click((await screen.findAllByRole("button", { name: "Add channel" })).at(-1)!);
    await userEvent.type(screen.getByLabelText(/Name/), "Acme Support");
    await userEvent.type(screen.getByLabelText(/Bot token/), "a-long-enough-token");

    expect(screen.getByRole("button", { name: "Register" })).toBeDisabled();
  });

  it("asks a Slack bot for its own credentials instead", async () => {
    serve([]);
    await mount();

    await userEvent.click((await screen.findAllByRole("button", { name: "Add channel" })).at(-1)!);
    await userEvent.click(screen.getByRole("button", { name: "Slack" }));

    expect(screen.getByLabelText(/Signing secret/)).toBeVisible();
    expect(screen.queryByLabelText(/Server URL/)).toBeNull();
  });

  it("keeps a half-typed Mattermost server out of a Slack registration", async () => {
    // Switching platform asks other questions, so the answers to the old ones
    // go - otherwise a Slack bot is posted with a Mattermost address on it.
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(bot());
    await mount();

    await userEvent.click((await screen.findAllByRole("button", { name: "Add channel" })).at(-1)!);
    await userEvent.type(screen.getByLabelText(/Server URL/), "https://mattermost.acme.com");
    await userEvent.click(screen.getByRole("button", { name: "Slack" }));
    await userEvent.type(screen.getByLabelText(/Name/), "Acme Slack");
    await userEvent.type(screen.getByLabelText(/Bot token/), "xoxb-a-long-token");
    await userEvent.click(screen.getByRole("button", { name: "Register" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/channels/bots", {
        platform: "slack",
        name: "Acme Slack",
        token: "xoxb-a-long-token",
        // Slack calls this deployment unless told the deployment connects out.
        webhook_mode: true,
        ack_reaction: "eyes",
        stream_answers: true,
        step_display: "timeline",
        rate_answers: false,
      }),
    );
  });

  it("pauses a bot without touching anything else about it", async () => {
    serve([bot()]);
    vi.mocked(apiClient.post).mockResolvedValue(bot({ is_active: false }));
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Pause Acme Support" }));

    expect(apiClient.post).toHaveBeenCalledWith("/channels/bots/b1/deactivate", {});
  });

  it("says nothing here about what a turn costs", async () => {
    // That is the agent author's decision about this surface, so it lives under
    // the binding in the Builder. On this page it was an operator's setting in
    // a table of servers and tokens, next to nothing else about the agent.
    serve([bot()]);
    await mount();

    await screen.findByText("Acme Support");
    expect(screen.queryByRole("combobox", { name: /Cost reporting/ })).toBeNull();
  });

  it("adds the app token a Slack bot was registered without", async () => {
    // The flow this dialog exists for: the xapp- token is generated on another
    // Slack screen, minutes after the bot was registered here, and the only way
    // to supply it used to be deleting the bot - which takes its binding too.
    const jarvis = bot({ id: "b9", platform: "slack", name: "Jarvis", api_base_url: null });
    serve([jarvis]);
    vi.mocked(apiClient.patch).mockResolvedValue({ ...jarvis, has_slack_app_token: true });
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));
    await userEvent.type(screen.getByLabelText(/App-level token/), "xapp-1-A0000-abc");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/channels/bots/b9", {
        slack_app_token: "xapp-1-A0000-abc",
      }),
    );
  });

  it("keeps the dialog open and says so when the save is refused", async () => {
    // A refused patch must not read as a saved one: the credential is still
    // missing and the operator has to see that it is.
    serve([bot({ platform: "slack", name: "Jarvis", api_base_url: null })]);
    vi.mocked(apiClient.patch).mockRejectedValue(new Error("nope"));
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));
    await userEvent.type(screen.getByLabelText(/App-level token/), "xapp-1-A0000-abc");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.getByRole("button", { name: "Save" })).toBeVisible();
  });

  it("will not save a dialog nobody edited", async () => {
    // A patch of {} is a write that reseals every stored credential under a new
    // key version for no reason, so there is nothing to send and nothing to do.
    serve([bot({ platform: "slack", name: "Jarvis", api_base_url: null })]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));

    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("does not offer the platform for editing", async () => {
    // It decides which credentials the row carries and how messages reach it,
    // so changing it is registering a different bot under one id.
    serve([bot({ platform: "slack", name: "Jarvis", api_base_url: null })]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));

    expect(screen.queryByRole("button", { name: "Telegram" })).toBeNull();
  });

  it("never puts a stored credential back in the box", async () => {
    // Sealed at rest and never read back, so the input starts empty and says
    // that leaving it empty keeps what is there.
    serve([
      bot({
        platform: "slack",
        name: "Jarvis",
        api_base_url: null,
        has_slack_app_token: true,
      }),
    ]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));

    expect(screen.getByLabelText(/App-level token/)).toHaveValue("");
    expect(screen.getAllByText(/Leave blank to keep it/).length).toBeGreaterThan(0);
  });

  it("renames a bot without touching a credential", async () => {
    const acme = bot();
    serve([acme]);
    vi.mocked(apiClient.patch).mockResolvedValue({ ...acme, name: "Acme Ops" });
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Acme Support" }));
    await userEvent.clear(screen.getByLabelText(/Name/));
    await userEvent.type(screen.getByLabelText(/Name/), "Acme Ops");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/channels/bots/b1", { name: "Acme Ops" }),
    );
  });

  it("refuses a token too short to be one the platform issued", async () => {
    serve([bot({ platform: "slack", name: "Jarvis", api_base_url: null })]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));
    await userEvent.type(screen.getByLabelText(/Replace bot token/), "xoxb-1");

    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByText(/not one the platform issued/)).toBeVisible();
  });

  it("offers a transcription model for an existing bot", async () => {
    // A voice note is the one attachment an agent cannot be handed as a file, so
    // somebody has to choose what listens to it.
    serve([bot({ platform: "telegram", name: "Jarvis", api_base_url: null })]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));

    expect(await screen.findByLabelText(/Voice transcription/)).toBeVisible();
  });

  it("sends both halves of the transcription pair together", async () => {
    // A provider with no model has nothing to call, and the server refuses one
    // alone - so the picker never produces that state.
    const jarvis = bot({ platform: "telegram", name: "Jarvis", api_base_url: null });
    serve([jarvis]);
    vi.mocked(apiClient.patch).mockResolvedValue(jarvis);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));
    await userEvent.click(await screen.findByRole("radio", { name: "Choose" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith(`/channels/bots/${jarvis.id}`, {
        speech_to_text_provider: "openai",
        speech_to_text_model: "whisper-1",
        speech_to_text_secret_id: "team-openai",
      }),
    );
  });

  it("shows a refused key under the key field", async () => {
    const jarvis = bot({ platform: "telegram", name: "Jarvis", api_base_url: null });
    serve([jarvis]);
    const { ApiError } = await import("@/lib/api-error");
    vi.mocked(apiClient.patch).mockRejectedValue(
      new ApiError(400, "That key is for groq", {
        error: {
          code: "BAD_REQUEST",
          message: "That key is for groq",
          details: {
            fields: [{ field: "speech_to_text_secret_id", message: "That key is for groq" }],
          },
        },
      }),
    );
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));
    await userEvent.click(await screen.findByRole("radio", { name: "Choose" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("That key is for groq")).toBeVisible();
  });

  it("says what inheriting resolves to, from the bot's own read", async () => {
    serve([bot({ platform: "telegram", name: "Jarvis", api_base_url: null })]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));

    expect(await screen.findByText("OpenAI · whisper-1, from agent Support")).toBeVisible();
    expect(apiClient.get).toHaveBeenCalledWith("/channels/bots/b1");
  });

  it("returns a bot with its own pair to inherit by clearing the pair", async () => {
    // A null pair inherits now; it used to be how a bot was switched off.
    const listening = bot({
      platform: "telegram",
      name: "Jarvis",
      api_base_url: null,
      speech_to_text_provider: "openai",
      speech_to_text_model: "whisper-1",
      speech_to_text_secret_id: "team-openai",
    });
    serve([listening]);
    vi.mocked(apiClient.patch).mockResolvedValue(listening);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));
    await userEvent.click(await screen.findByRole("radio", { name: "Inherit" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith(`/channels/bots/${listening.id}`, {
        speech_to_text_provider: null,
        speech_to_text_model: null,
      }),
    );
  });

  it("turns transcription off with the switch, which clears the pair", async () => {
    const listening = bot({
      platform: "telegram",
      name: "Jarvis",
      api_base_url: null,
      speech_to_text_provider: "openai",
      speech_to_text_model: "whisper-1",
      speech_to_text_secret_id: "team-openai",
    });
    serve([listening]);
    vi.mocked(apiClient.patch).mockResolvedValue(listening);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Jarvis" }));
    await userEvent.click(await screen.findByRole("radio", { name: "Off" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith(`/channels/bots/${listening.id}`, {
        transcribe_voice_notes: false,
      }),
    );
  });

  it("removes a bot only after confirmation", async () => {
    serve([bot()]);
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Remove Acme Support" }));

    expect(apiClient.delete).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/every agent bound to it/)).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: /^Remove bot$/ }));
    await waitFor(() => expect(apiClient.delete).toHaveBeenCalledWith("/channels/bots/b1"));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("cancels removal without changing the bot", async () => {
    serve([bot()]);
    await mount();
    await userEvent.click(await screen.findByRole("button", { name: "Remove Acme Support" }));
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(apiClient.delete).not.toHaveBeenCalled();
    expect(screen.getByText("Acme Support")).toBeVisible();
  });

  it("keeps removal open after a refusal and allows retry", async () => {
    serve([bot()]);
    vi.mocked(apiClient.delete)
      .mockRejectedValueOnce(new Error("temporarily unavailable"))
      .mockResolvedValueOnce(undefined);
    await mount();
    await userEvent.click(await screen.findByRole("button", { name: "Remove Acme Support" }));
    const confirm = within(screen.getByRole("dialog")).getByRole("button", {
      name: /^Remove bot$/,
    });
    await userEvent.click(confirm);
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.getByRole("dialog")).toBeVisible();
    await userEvent.click(confirm);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(apiClient.delete).toHaveBeenCalledTimes(2);
  });

  it("does not ask for the list at all without channels:manage", async () => {
    // The backend gates the listing on it, so fetching would put a 403 in the
    // network log of every member who visits the page.
    permissions.can.mockReturnValue(false);
    serve([]);
    render(<ChannelsPage />, { wrapper });

    expect(await screen.findByText(/channels:manage/)).toBeVisible();
    expect(gated()).toEqual([]);
  });

  it("connects a Slack bot out to Slack, with the app token, when there is no public address", async () => {
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(bot());
    await mount();
    await userEvent.click((await screen.findAllByRole("button", { name: "Add channel" })).at(-1)!);
    await userEvent.click(screen.getByRole("button", { name: "Slack" }));
    await userEvent.click(screen.getByRole("radio", { name: /AgenticOS connects to Slack/ }));
    await userEvent.type(screen.getByLabelText(/Name/), "Acme Slack");
    await userEvent.type(screen.getByLabelText(/Bot token/), "xoxb-a-long-token");
    await userEvent.type(screen.getByLabelText(/App-level token/), "xapp-1-token");
    // The reaction waits under More options, picked from a list.
    await userEvent.click(screen.getByRole("button", { name: "More options" }));
    await userEvent.click(screen.getByRole("combobox", { name: /React to a question with/ }));
    await userEvent.click(await screen.findByRole("option", { name: /eyes/ }));
    await userEvent.click(screen.getByRole("button", { name: "Register" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/channels/bots",
        expect.objectContaining({
          webhook_mode: false,
          slack_app_token: "xapp-1-token",
          ack_reaction: "eyes",
        }),
      ),
    );
  });
});

describe("reviewing bots", () => {
  const idle = bot();
  const off = bot({ id: "b2", name: "Old desk", is_active: false, agents: [] });
  const stale = finding({
    id: "f-b2",
    resource_id: "b2",
    resource_name: "Old desk",
    rule: "archived_long",
    reason_key: "deactivated_long",
    params: { days: 200 },
  });

  beforeEach(() => {
    useOrgStore.setState({ activeOrgId: "org-1" });
  });
  afterEach(() => {
    useOrgStore.setState({ activeOrgId: null });
  });

  async function review(name: string, action: string) {
    const row = (await screen.findByText(name)).closest("tr") as HTMLElement;
    await userEvent.click(within(row).getByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: action }));
  }

  it("puts the chip by the bot's name and Review first among its actions", async () => {
    findings = [finding()];
    serve([idle, off]);
    await mount();

    const row = (await screen.findByText("Acme Support")).closest("tr") as HTMLElement;
    const [name, ...rest] = within(row).getAllByRole("cell");
    expect(name).toHaveTextContent("No message in 74 days");
    expect(within(name!).queryByRole("button", { name: "Review" })).toBeNull();
    const actions = within(rest.at(-1)!).getAllByRole("button");
    expect(actions[0]).toHaveAccessibleName("Review");
  });

  it("marks a bot paused long enough to delete by its chip alone, undimmed", async () => {
    findings = [stale];
    serve([off, bot({ id: "b3", name: "Quiet desk", is_active: false, agents: [] })]);
    await mount();

    const row = (await screen.findByText("Old desk")).closest("tr") as HTMLElement;
    expect(within(row).getByText("Paused 200 days")).toBeVisible();
    expect(within(row).queryByText("Paused")).toBeNull();
    expect(row.querySelector(".opacity-60")).toBeNull();
    const quiet = screen.getByText("Quiet desk").closest("tr") as HTMLElement;
    expect(within(quiet).getByText("Paused")).toBeVisible();
    expect(quiet.querySelector(".opacity-60")).not.toBeNull();
  });

  it("holds Review's width on a row with nothing to review, out of reach", async () => {
    findings = [finding()];
    serve([idle, off]);
    await mount();

    const row = (await screen.findByText("Old desk")).closest("tr") as HTMLElement;
    expect(within(row).queryByRole("button", { name: "Review" })).toBeNull();
    expect(row.querySelector("[data-slot='review-placeholder']")).toHaveAttribute("inert");
  });

  it("shows the banner together with the list rather than above a list still loading", async () => {
    findings = [finding()];
    serve([idle]);
    const answered = vi.mocked(apiClient.get).getMockImplementation()!;
    let listBots: (value: unknown) => void = () => {};
    vi.mocked(apiClient.get).mockImplementation((path: string) =>
      path === "/channels/bots"
        ? new Promise((resolve) => {
            listBots = resolve;
          })
        : answered(path),
    );
    await mount();

    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/housekeeping/summary"));
    expect(screen.queryByText(/1 channel bot to review/)).toBeNull();
    await act(async () => listBots({ items: [idle], total: 1 }));

    expect(await screen.findByText(/1 channel bot to review/)).toBeVisible();
    expect(screen.getByText("Acme Support")).toBeVisible();
  });

  it("narrows the list to the bots waiting for review from the banner", async () => {
    findings = [finding()];
    serve([idle, bot({ id: "b3", name: "Busy desk" })]);
    await mount();

    const banner = (await screen.findByText(/1 channel bot to review/)).closest(
      "[role=status]",
    ) as HTMLElement;
    expect(await screen.findByText("Busy desk")).toBeVisible();
    await userEvent.click(within(banner).getByRole("button", { name: "Review" }));

    expect(await screen.findByText("No message in 74 days")).toBeVisible();
    expect(screen.queryByText("Busy desk")).toBeNull();
  });

  it("pauses a bot nobody messages", async () => {
    findings = [finding()];
    serve([idle]);
    vi.mocked(apiClient.post).mockResolvedValue({ ...idle, is_active: false });
    await mount();

    await review("Acme Support", "Pause");

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/channels/bots/b1/deactivate", {}),
    );
  });

  it("reviews a bot from its edit dialog's Usage card", async () => {
    findings = [finding()];
    serve([idle]);
    vi.mocked(apiClient.post).mockResolvedValue({ ...idle, is_active: false });
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Acme Support" }));
    const card = await screen.findByRole("region", { name: "Usage" });
    expect(within(card).getByText("No message in 74 days")).toBeVisible();
    await userEvent.click(within(card).getByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Pause" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/channels/bots/b1/deactivate", {}),
    );
  });

  it("deletes a bot off for long after a plain confirmation", async () => {
    findings = [stale];
    serve([off]);
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    await mount();

    expect(await screen.findByText("Paused 200 days")).toBeVisible();
    await review("Old desk", "Delete…");

    const dialog = await screen.findByRole("dialog", { name: "Delete Old desk?" });
    expect(within(dialog).getByText(/conversations stay for as long as retention/)).toBeVisible();
    const confirm = within(dialog).getByRole("button", { name: "Delete" });
    expect(within(dialog).queryByRole("textbox")).toBeNull();
    await userEvent.click(confirm);

    await waitFor(() => expect(apiClient.delete).toHaveBeenCalledWith("/channels/bots/b2"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("closes the delete without deleting", async () => {
    findings = [stale];
    serve([off]);
    await mount();

    await review("Old desk", "Delete…");
    const dialog = await screen.findByRole("dialog", { name: "Delete Old desk?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(apiClient.delete).not.toHaveBeenCalled();
  });

  it("hides a suggestion the bot has moved past since the nightly pass", async () => {
    findings = [finding(), finding({ ...stale, resource_id: "b3", id: "f-b3" })];
    serve([bot({ is_active: false }), bot({ id: "b3", name: "Back on" })]);
    await mount();

    await screen.findByText("Back on");
    expect(screen.queryByText("No message in 74 days")).toBeNull();
    expect(screen.queryByText("Paused 200 days")).toBeNull();
  });

  it("says when nothing waits, and goes back to every bot", async () => {
    serve([idle]);
    await mount();

    await userEvent.click(await screen.findByRole("combobox", { name: "Show" }));
    await userEvent.click(await screen.findByRole("option", { name: "To review" }));

    expect(await screen.findByText("No bot to review")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Show all bots" }));
    expect(await screen.findByText("Acme Support")).toBeVisible();
  });

  it("names how many bots wait in To review", async () => {
    findings = [finding()];
    serve([idle]);
    await mount();

    await userEvent.click(await screen.findByRole("combobox", { name: "Show" }));

    expect(await screen.findByRole("option", { name: "To review (1)" })).toBeVisible();
  });

  it("says when the suggestions could not be read, and reads them again", async () => {
    serve([idle]);
    const served = vi.mocked(apiClient.get).getMockImplementation()!;
    let failing = true;
    vi.mocked(apiClient.get).mockImplementation(async (path: string, options?: unknown) => {
      if (failing && path === "/housekeeping/findings") throw new Error("Suggestions unavailable");
      return served(path, options as never);
    });
    await mount();

    await userEvent.click(await screen.findByRole("combobox", { name: "Show" }));
    await userEvent.click(await screen.findByRole("option", { name: "To review" }));
    expect(await screen.findByText("Suggestions unavailable")).toBeVisible();

    failing = false;
    findings = [finding()];
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No message in 74 days")).toBeVisible();
  });

  it("shows a bot's usage in its settings", async () => {
    serve([idle]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Edit Acme Support" }));

    const usage = await screen.findByRole("region", { name: "Usage" });
    expect(within(usage).getByText(/Nobody has messaged it since/)).toBeVisible();
    expect(within(usage).getByText("3 chats in 30 days")).toBeVisible();
    expect(within(usage).getByText("Used by Support")).toBeVisible();
  });
});

it("offers recovery when permissions could not be read", async () => {
  permissions.can.mockReturnValue(false);
  permissions.error = new Error("permissions unavailable");
  render(<ChannelsPage />, { wrapper });
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(permissions.refetch).toHaveBeenCalledOnce();
});
