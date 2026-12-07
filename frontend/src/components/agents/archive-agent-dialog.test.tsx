import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { ArchiveAgentDialog } from "./archive-agent-dialog";

type Settled = { onSuccess: () => void };
const archive = vi.hoisted(() => ({
  mutate: vi.fn<(id: string, settled: Settled) => void>(),
  isPending: false,
}));
const agentsArgs = vi.hoisted(() => ({ value: undefined as unknown }));
vi.mock("@/hooks", () => ({
  useAgents: (args: unknown) => {
    agentsArgs.value = args;
    return { archive };
  },
}));
vi.mock("./archive-impact", () => ({
  ArchiveImpactLine: ({ agentId }: { agentId: string }) => <p>impact of {agentId}</p>,
}));

beforeEach(() => {
  archive.mutate.mockReset();
});

function open(onArchived?: () => void) {
  const onClose = vi.fn();
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <ArchiveAgentDialog
        agent={{ id: "a-1", name: "Helpdesk" }}
        onClose={onClose}
        onArchived={onArchived}
      />
    </NextIntlClientProvider>,
  );
  return onClose;
}

it("names the agent and what its archive stops, without reading the agent list", () => {
  open();

  expect(screen.getByText("Archive Helpdesk?")).toBeVisible();
  expect(screen.getByText("impact of a-1")).toBeVisible();
  expect(agentsArgs.value).toEqual({ enabled: false });
});

it("archives, tells the caller, then closes", async () => {
  archive.mutate.mockImplementation((_id, settled) => settled.onSuccess());
  const onArchived = vi.fn();
  const onClose = open(onArchived);

  await userEvent.click(screen.getByRole("button", { name: "Archive" }));

  await waitFor(() => expect(onClose).toHaveBeenCalled());
  expect(archive.mutate).toHaveBeenCalledWith("a-1", expect.anything());
  expect(onArchived).toHaveBeenCalledOnce();
});

it("closes after archiving for a caller with nothing to be told", async () => {
  archive.mutate.mockImplementation((_id, settled) => settled.onSuccess());
  const onClose = open();

  await userEvent.click(screen.getByRole("button", { name: "Archive" }));

  await waitFor(() => expect(onClose).toHaveBeenCalled());
});

it("stays open when the archive is refused", async () => {
  const onArchived = vi.fn();
  const onClose = open(onArchived);

  await userEvent.click(screen.getByRole("button", { name: "Archive" }));

  await waitFor(() => expect(archive.mutate).toHaveBeenCalled());
  expect(onArchived).not.toHaveBeenCalled();
  expect(onClose).not.toHaveBeenCalled();
});
