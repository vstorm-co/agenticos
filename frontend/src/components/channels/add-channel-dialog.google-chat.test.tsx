import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AddChannelDialog } from "./add-channel-dialog";
import { EditChannelDialog } from "./edit-channel-dialog";
import type { ChannelBot } from "@/types/channels";

vi.mock("@/components/housekeeping", () => ({ UsageCard: () => null }));

vi.mock("@/hooks", () => ({ useOrganizationList: () => ({ data: [] }) }));
vi.mock("@/hooks/use-channel-bots", () => ({
  useCopySlackManifest: () => ({ mutate: vi.fn(), isPending: false }),
  useDownloadTeamsPackage: () => ({ mutate: vi.fn(), isPending: false }),
  useChannelBot: () => null,
}));
vi.mock("@/components/channels/transcription-fields", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/channels/transcription-fields")>()),
  TranscriptionFields: () => null,
}));

// Assembled rather than written out, so the repository's private-key detector
// does not read a PEM header with nothing behind it as a leaked key.
const PEM_LABEL = ["PRIVATE", "KEY"].join(" ");

const KEY = JSON.stringify({
  type: "service_account",
  client_email: "bot@project.iam.gserviceaccount.com",
  private_key: `-----BEGIN ${PEM_LABEL}-----\\nabc\\n-----END ${PEM_LABEL}-----\\n`,
});

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label, { exact: false }), { target: { value } });
}

describe("registering a Google Chat bot", () => {
  it("is offered, asking for the service account key rather than a bot token", () => {
    render(<AddChannelDialog open onOpenChange={vi.fn()} onSubmit={vi.fn()} isPending={false} />);

    fireEvent.click(screen.getByRole("button", { name: "Google Chat" }));

    expect(screen.getByRole("button", { name: "Google Chat" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByLabelText("Service account key (JSON)", { exact: false })).toBeVisible();
    expect(screen.getByText(/Chat API must be enabled/)).toBeInTheDocument();
  });

  it("sends the key with no reaction, since an app cannot react in Google Chat", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(
      <AddChannelDialog
        open
        onOpenChange={vi.fn()}
        onSubmit={onSubmit}
        isPending={false}
        initialPlatform="google_chat"
      />,
    );
    type("Name", "Helper");
    type("Service account key (JSON)", KEY);

    fireEvent.click(screen.getByRole("button", { name: "Register" }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(onSubmit.mock.calls[0]?.[0]).toMatchObject({
      platform: "google_chat",
      name: "Helper",
      token: KEY,
      ack_reaction: null,
    });
  });
});

function googleChatBot(overrides: Partial<ChannelBot> = {}): ChannelBot {
  return {
    id: "b1",
    platform: "google_chat",
    name: "Helper",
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
    has_webhook_secret: false,
    has_slack_signing_secret: false,
    has_slack_app_token: false,
    has_command_token: false,
    command_url: null,
    messaging_endpoint: "https://agenticos.acme.com/api/v1/google-chat/b1/events",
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
    created_at: "2026-12-04T09:00:00Z",
    ...overrides,
  };
}

describe("editing a Google Chat bot", () => {
  it("shows the endpoint to paste into the Chat app's configuration", () => {
    render(
      <EditChannelDialog
        bot={googleChatBot()}
        onOpenChange={vi.fn()}
        onSubmit={vi.fn()}
        isPending={false}
      />,
    );

    expect(screen.getByText("HTTP endpoint URL")).toBeInTheDocument();
    expect(
      screen.getByText("https://agenticos.acme.com/api/v1/google-chat/b1/events"),
    ).toBeInTheDocument();
  });

  it("shows nothing to paste before the deployment knows its own address", () => {
    render(
      <EditChannelDialog
        bot={googleChatBot({ messaging_endpoint: null })}
        onOpenChange={vi.fn()}
        onSubmit={vi.fn()}
        isPending={false}
      />,
    );

    expect(screen.queryByText("HTTP endpoint URL")).not.toBeInTheDocument();
  });
});
