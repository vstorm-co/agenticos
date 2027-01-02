import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { useAgentSelectionStore, useOrgStore } from "@/stores";

import { FollowActiveOrg } from "./follow-active-org";

const KEY = "org-storage";

function open() {
  const client = new QueryClient();
  const reset = vi.spyOn(client, "resetQueries");
  const view = render(
    <QueryClientProvider client={client}>
      <FollowActiveOrg />
    </QueryClientProvider>,
  );
  return { reset, view };
}

/** What the console's window writes, and the event this one gets for it. */
function consoleChose(id: string | null, key = KEY) {
  window.localStorage.setItem(KEY, JSON.stringify({ state: { activeOrgId: id }, version: 0 }));
  window.dispatchEvent(new StorageEvent("storage", { key }));
}

beforeEach(() => {
  useOrgStore.setState({ activeOrgId: null });
});

it("takes the organization the console chose after this window opened", async () => {
  const { reset } = open();
  consoleChose("acme");
  await waitFor(() => expect(useOrgStore.getState().activeOrgId).toBe("acme"));
  await waitFor(() => expect(reset).toHaveBeenCalledOnce());
});

it("drops what belonged to the organization the console left", async () => {
  useOrgStore.setState({ activeOrgId: "acme" });
  useAgentSelectionStore.getState().select("agent-of-acme");
  open();
  consoleChose("globex");
  await waitFor(() => expect(useOrgStore.getState().activeOrgId).toBe("globex"));
  await waitFor(() => expect(useAgentSelectionStore.getState().selectedAgentId).toBeNull());
});

it("asks for nothing again when the organization is the same, or the write was another's", async () => {
  useOrgStore.setState({ activeOrgId: "acme" });
  const { reset, view } = open();
  consoleChose("acme");
  consoleChose("globex", "theme");
  await Promise.resolve();
  expect(reset).not.toHaveBeenCalled();
  view.unmount();
  consoleChose("globex");
  expect(useOrgStore.getState().activeOrgId).toBe("acme");
});
