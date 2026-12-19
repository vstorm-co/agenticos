import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { RoutineAccessDialog } from "@/components/triggers/routine-access-dialog";
import { useMcpConnections } from "./use-mcp-connections";
import { useOrgMcpConnections } from "./use-org-mcp-connections";
import { toast } from "sonner";
import { useOrgStore } from "@/stores/org-store";
import { useAuthStore } from "@/stores/auth-store";
import { apiClient } from "@/lib/api-client";
import { routineAccessFixture } from "@/test-utils/routine-access";
import type { Trigger } from "@/types/triggers";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn() } };
});

const trigger: Trigger = {
  id: "t1",
  agent_id: "a1",
  agent_name: "Test agent",
  name: "Review test",
  created_by_user_id: "creator",
  is_active: false,
  can_manage: true,
  environment_id: null,
  runs_as_creator: true,
  trigger_type: "schedule",
  schedule_kind: "interval",
  interval_seconds: 900,
  cron_expression: null,
  time_zone: null,
  overlap: "skip",
  event_source: null,
  event_config: {},
  prompt: "Test",
  next_fire_at: null,
  last_fired_at: null,
  last_run_id: null,
  conversation_id: null,
  webhook_url: null,
  created_at: null,
  updated_at: null,
  setup_required: true,
};

function ReviewFlow({ scope }: { scope: "personal" | "organization" }) {
  const personal = useMcpConnections();
  const organization = useOrgMcpConnections();
  const connections = scope === "personal" ? personal : organization;
  const [reviewing, setReviewing] = useState(true);
  const [checked, setChecked] = useState(false);
  return (
    <>
      <button
        onClick={async () => {
          await connections.test("c1");
          setChecked(true);
        }}
      >
        Check connection
      </button>
      {checked && <p>Connection checked</p>}
      <button onClick={() => setReviewing(true)}>Review again</button>
      {reviewing && (
        <RoutineAccessDialog
          trigger={trigger}
          onClose={() => setReviewing(false)}
          onSaved={async () => {}}
        />
      )}
    </>
  );
}

const UNAVAILABLE =
  "This routine needs sources that are unavailable: notion. Restore them before saving.";

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ sessionOwnerId: "creator" });
});

it.each([
  ["personal", true],
  ["organization", true],
  ["personal", false],
  ["organization", false],
] as const)("reopens the current review after a %s probe (healthy: %s)", async (scope, healthy) => {
  let repaired = false;
  vi.mocked(apiClient.get).mockImplementation(async (path) => {
    if (path.endsWith("/access"))
      return routineAccessFixture({
        current: false,
        review_reason: "setup",
        review_token: repaired ? "new" : "old",
        unavailable_sources: repaired ? [] : ["notion"],
        required_unavailable_sources: repaired ? [] : ["notion"],
      });
    if (path.endsWith("mcp-connections")) return { items: [], total: 0 };
    throw new Error(`Unexpected GET ${path}`);
  });
  vi.mocked(apiClient.post).mockImplementation(async () => {
    repaired = healthy;
    return { ok: healthy, error: healthy ? null : "offline", tools: [] };
  });
  // The user returns before the ordinary freshness window expires. Only a
  // dependency invalidation can make this inactive review fetch again.
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  render(
    <QueryClientProvider client={client}>
      <ReviewFlow scope={scope} />
    </QueryClientProvider>,
  );
  await screen.findByText(UNAVAILABLE);
  expect(screen.getByRole("button", { name: "Save and enable" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Finish later" }));
  await userEvent.click(screen.getByRole("button", { name: "Check connection" }));
  await screen.findByText("Connection checked");
  expect(apiClient.post).toHaveBeenCalledWith(
    scope === "personal" ? "/me/mcp-connections/c1/test" : "/mcp-connections/c1/test",
  );
  await userEvent.click(screen.getByRole("button", { name: "Review again" }));
  await waitFor(() =>
    expect(
      vi.mocked(apiClient.get).mock.calls.filter(([path]) => path.endsWith("/access")),
    ).toHaveLength(2),
  );
  const enable = screen.getByRole("button", { name: "Save and enable" });
  if (healthy) {
    await waitFor(() => expect(enable).toBeEnabled());
    expect(screen.queryByText(UNAVAILABLE)).toBeNull();
  } else {
    expect(enable).toBeDisabled();
    expect(screen.getByText(UNAVAILABLE)).toBeVisible();
  }
  expect(apiClient.put).not.toHaveBeenCalled();
});

afterEach(() => vi.restoreAllMocks());

it.each([
  ["account", false],
  ["organization", false],
  ["account-roundtrip", false],
  ["organization-roundtrip", false],
  ["unmount", false],
  ["agent", false],
  ["routine", false],
  ["account", true],
  ["unmount", true],
] as const)(
  "does not enable, close or report a stale save after %s (failed: %s)",
  async (change, failed) => {
    useAuthStore.setState({ sessionOwnerId: "creator" });
    useOrgStore.setState({ activeOrgId: "organization-a" });
    vi.mocked(apiClient.get).mockResolvedValue(routineAccessFixture());
    let finish!: (value: unknown) => void;
    let refuse!: (error: Error) => void;
    vi.mocked(apiClient.put).mockImplementationOnce(
      () =>
        new Promise((resolve, reject) => {
          finish = resolve;
          refuse = reject;
        }),
    );
    const errorToast = vi.spyOn(toast, "error").mockReturnValue("error-toast");
    const onClose = vi.fn();
    const onSaved = vi.fn(async () => {
      await apiClient.post("/agents/a1/triggers/t1", { is_active: true });
    });
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    const view = render(
      <QueryClientProvider client={client}>
        <RoutineAccessDialog trigger={trigger} onSaved={onSaved} onClose={onClose} />
      </QueryClientProvider>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Save and enable" }));
    await waitFor(() => expect(apiClient.put).toHaveBeenCalled());

    if (change === "unmount") view.unmount();
    else if (change === "agent" || change === "routine") {
      view.rerender(
        <QueryClientProvider client={client}>
          <RoutineAccessDialog
            trigger={{
              ...trigger,
              ...(change === "agent" ? { agent_id: "another-agent" } : { id: "another-routine" }),
            }}
            onSaved={onSaved}
            onClose={onClose}
          />
        </QueryClientProvider>,
      );
    } else
      act(() => {
        if (change === "account" || change === "account-roundtrip") {
          useAuthStore.setState({ sessionOwnerId: "other-person" });
          if (change === "account-roundtrip") useAuthStore.setState({ sessionOwnerId: "creator" });
        } else {
          useOrgStore.setState({ activeOrgId: "organization-b" });
          if (change === "organization-roundtrip")
            useOrgStore.setState({ activeOrgId: "organization-a" });
        }
      });
    await act(async () => {
      if (failed) refuse(new Error("old context write failed"));
      else finish(routineAccessFixture({ review_token: "saved" }));
    });

    expect(onSaved).not.toHaveBeenCalled();
    expect(apiClient.post).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
    expect(errorToast).not.toHaveBeenCalled();
  },
);
