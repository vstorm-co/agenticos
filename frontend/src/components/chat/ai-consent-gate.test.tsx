import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AiConsentGate } from "./ai-consent-gate";

const state = vi.hoisted(() => ({
  shell: null as { platform: string } | null,
  processing: vi.fn(),
  consent: vi.fn(),
}));
vi.mock("@/hooks/use-shell", () => ({ useShell: () => state.shell }));
vi.mock("@/hooks/use-moderation", () => ({
  useAiProcessing: (enabled: boolean) => state.processing(enabled),
  useConsentToAiProcessing: () => ({ mutateAsync: state.consent, isPending: false }),
}));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const PROVIDERS = [
  { name: "Anthropic", models: ["claude-sonnet-5-5"] },
  { name: "OpenRouter", models: [] },
];

function gate() {
  return render(
    <AiConsentGate>
      <textarea aria-label="Message" />
    </AiConsentGate>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  state.shell = { platform: "ios" };
  state.processing.mockReturnValue({ data: { consented_at: null, providers: PROVIDERS } });
});

describe("consent to AI processing", () => {
  it("does not ask in a browser or the desktop app", () => {
    state.shell = null;
    const { unmount } = gate();
    expect(screen.getByRole("textbox", { name: "Message" })).toBeInTheDocument();
    expect(state.processing).toHaveBeenCalledWith(false);
    unmount();
    state.shell = { platform: "macos" };
    gate();
    expect(screen.getByRole("textbox", { name: "Message" })).toBeInTheDocument();
  });

  it("names the providers in the phone app until the reader agrees", async () => {
    state.consent.mockResolvedValue({});
    gate();
    expect(state.processing).toHaveBeenCalledWith(true);
    expect(screen.queryByRole("textbox", { name: "Message" })).toBeNull();
    expect(screen.getByText("Anthropic")).toBeInTheDocument();
    expect(screen.getByText(/claude-sonnet-5-5/)).toBeInTheDocument();
    expect(screen.getByText("OpenRouter")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Agree and continue" }));
    expect(state.consent).toHaveBeenCalled();
  });

  it("says when no provider is configured, and when the answer was not saved", async () => {
    state.processing.mockReturnValue({ data: { consented_at: null, providers: [] } });
    state.consent.mockRejectedValue(new Error("offline"));
    gate();
    expect(
      screen.getByText("This organization has not configured an AI provider yet."),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Agree and continue" }));
    expect(toast.error).toHaveBeenCalledWith("offline");
  });

  it("opens the composer once the reader has agreed, or while the answer loads", () => {
    state.processing.mockReturnValue({
      data: { consented_at: "2026-12-09T10:00:00Z", providers: PROVIDERS },
    });
    const { unmount } = gate();
    expect(screen.getByRole("textbox", { name: "Message" })).toBeInTheDocument();
    unmount();
    state.processing.mockReturnValue({ data: undefined });
    gate();
    expect(screen.getByRole("textbox", { name: "Message" })).toBeInTheDocument();
  });
});
