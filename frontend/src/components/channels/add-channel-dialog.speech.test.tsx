import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { useOrgStore } from "@/stores";
import type { InheritedSpeechToText } from "@/types/channels";

import { AddChannelDialog } from "./add-channel-dialog";

const org = vi.hoisted(() => ({
  id: "org-1",
  speech_to_text_provider: "openai_compatible",
  speech_to_text_model: "whisper-large-v3",
  speech_to_text_language: null,
  speech_to_text_secret_id: null as string | null,
  speech_to_text_service_id: null as string | null,
}));

vi.mock("@/hooks", () => ({ useOrganizationList: () => ({ data: [org] }) }));
vi.mock("@/components/channels/transcription-fields", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/channels/transcription-fields")>()),
  TranscriptionFields: ({ inherited }: { inherited?: InheritedSpeechToText | null }) => (
    <output aria-label="usable">{String(inherited?.has_key)}</output>
  ),
}));

afterEach(() => useOrgStore.setState({ activeOrgId: null }));

it.each([
  { secret: null, service: "service-1", usable: "true" },
  { secret: "secret-1", service: null, usable: "true" },
  { secret: null, service: null, usable: "false" },
])(
  "reads the organization's pair as usable with a key or a server of its own: %o",
  ({ secret, service, usable }) => {
    org.speech_to_text_secret_id = secret;
    org.speech_to_text_service_id = service;
    useOrgStore.setState({ activeOrgId: "org-1" });
    render(
      <AddChannelDialog
        open
        onOpenChange={vi.fn()}
        onSubmit={vi.fn()}
        isPending={false}
        initialPlatform="telegram"
      />,
    );
    if (!screen.queryByLabelText("usable")) {
      fireEvent.click(screen.getByRole("button", { name: "More options" }));
    }

    expect(screen.getByLabelText("usable")).toHaveTextContent(usable);
  },
);
