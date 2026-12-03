import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { STAGED_INVITATION_KEEPALIVE_MS, useStagedInvitation } from "./use-staged-invitation";
import { previewStagedInvitation } from "@/lib/invitation-staging";

vi.mock("@/lib/invitation-staging", () => ({ previewStagedInvitation: vi.fn() }));

const FLOW = "0123456789abcdef0123456789abcdef";
const LANDING = `/invitations/pending?flow=${FLOW}`;
const PREVIEW = {
  organization_name: "Acme",
  role: "member",
  email: "invitee@acme.test",
  account_exists: false,
};

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.mocked(previewStagedInvitation).mockReset().mockResolvedValue(PREVIEW);
});

afterEach(() => vi.useRealTimers());

describe("the staged invitation a sign-in page is bound to", () => {
  it("reads the flow its landing names", async () => {
    const { result } = renderHook(() => useStagedInvitation(LANDING), { wrapper });

    await waitFor(() => expect(result.current).toEqual(PREVIEW));
    expect(previewStagedInvitation).toHaveBeenCalledWith(FLOW);
  });

  it("reads nothing for a page that was not sent by an invitation", () => {
    const { result } = renderHook(() => useStagedInvitation("/agents"), { wrapper });

    expect(result.current).toBeUndefined();
    expect(previewStagedInvitation).not.toHaveBeenCalled();
  });

  it("reads it again while the page stays open, which keeps the handle alive", async () => {
    // Every read renews the handle's window server-side (#3730): a sign-up form left
    // open for longer than that window must not arrive to a lapsed invitation.
    renderHook(() => useStagedInvitation(LANDING), { wrapper });
    await waitFor(() => expect(previewStagedInvitation).toHaveBeenCalledTimes(1));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(STAGED_INVITATION_KEEPALIVE_MS);
    });

    expect(previewStagedInvitation).toHaveBeenCalledTimes(2);
    expect(STAGED_INVITATION_KEEPALIVE_MS).toBeLessThan(30 * 60 * 1000);
  });
});
