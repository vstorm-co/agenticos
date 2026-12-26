import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AddChannelDialog } from "./add-channel-dialog";
import { ZaloSetup } from "./zalo-setup";

const registration = vi.hoisted(() => ({ mutate: vi.fn(), isPending: false }));
vi.mock("@/hooks", () => ({ useOrganizationList: () => ({ data: [] }) }));
vi.mock("@/hooks/use-channel-bots", () => ({
  useCopySlackManifest: () => ({ mutate: vi.fn(), isPending: false }),
  useDownloadTeamsPackage: () => ({ mutate: vi.fn(), isPending: false }),
  useRegisterChannelWebhook: () => registration,
}));
vi.mock("@/components/channels/transcription-fields", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/channels/transcription-fields")>()),
  TranscriptionFields: () => null,
}));

beforeEach(() => {
  vi.clearAllMocks();
  registration.isPending = false;
});

describe("registering a Zalo bot", () => {
  it("asks for a name and the token only", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<AddChannelDialog open onOpenChange={vi.fn()} onSubmit={onSubmit} isPending={false} />);
    fireEvent.click(screen.getByRole("button", { name: "Zalo" }));
    expect(screen.getByText(/Zalo Bot Creator/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Name", { exact: false }), {
      target: { value: "Helper" },
    });
    fireEvent.change(screen.getByLabelText("Bot token", { exact: false }), {
      target: { value: "12345689:abc-xyz" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Register" }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    const sent = onSubmit.mock.calls[0]?.[0];
    expect(sent).toMatchObject({
      platform: "zalo",
      name: "Helper",
      token: "12345689:abc-xyz",
      ack_reaction: null,
    });
    // The backend mints both, and refuses a request that names either.
    expect(sent).not.toHaveProperty("webhook_url");
    expect(sent).not.toHaveProperty("webhook_secret");
    expect(sent).not.toHaveProperty("access_policy");
  });
});

describe("Zalo webhook registration", () => {
  it("registers the saved bot", () => {
    render(<ZaloSetup botId="saved-bot" unsaved={false} />);
    fireEvent.click(screen.getByRole("button", { name: "Register Zalo webhook" }));
    expect(registration.mutate).toHaveBeenCalledWith("saved-bot");
  });

  it("waits for a new token to be saved, and for a registration in flight", () => {
    const { rerender } = render(<ZaloSetup botId="saved-bot" unsaved />);
    expect(screen.getByRole("button", { name: "Register Zalo webhook" })).toBeDisabled();
    registration.isPending = true;
    rerender(<ZaloSetup botId="saved-bot" unsaved={false} />);
    expect(screen.getByRole("button", { name: "Register Zalo webhook" })).toBeDisabled();
  });
});
