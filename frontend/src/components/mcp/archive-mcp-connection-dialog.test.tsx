import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { ArchiveMcpConnectionDialog } from "./archive-mcp-connection-dialog";

const state = vi.hoisted(() => ({
  impact: null as {
    agents: { id: string; name: string; slug: string }[];
    hidden_agents: number;
    routines: number;
    watches: number;
    workflows: number;
  } | null,
  failed: false,
  archive: vi.fn(),
}));
vi.mock("@/hooks/use-mcp-connection-archive", () => ({
  useMcpConnectionArchiveImpact: () => ({
    impact: state.impact,
    current: state.impact !== null && !state.failed,
    failed: state.failed,
  }),
  useMcpConnectionArchive: () => ({ archive: { mutateAsync: state.archive, isPending: false } }),
}));

const connection = { id: "c1", name: "github", label: "Work GitHub" };

beforeEach(() => {
  state.impact = null;
  state.failed = false;
  state.archive.mockReset();
});

it("names the agents, says what pauses, and archives", async () => {
  state.impact = {
    agents: [{ id: "a1", name: "Clerk", slug: "clerk" }],
    hidden_agents: 1,
    routines: 1,
    watches: 2,
    workflows: 3,
  };
  state.archive.mockResolvedValue({});
  const onOpenChange = vi.fn();
  render(
    <ArchiveMcpConnectionDialog
      scope="organization"
      connection={connection}
      open
      onOpenChange={onOpenChange}
    />,
  );

  expect(screen.getByText("Archive Work GitHub?")).toBeVisible();
  expect(screen.getByRole("link", { name: "Clerk" })).toHaveAttribute("href", "/agents/a1");
  expect(screen.getByText("and 1 agent you cannot see")).toBeVisible();
  expect(screen.getByText(/1 routine registered its webhook/)).toBeVisible();
  expect(screen.getByText("2 watches read it and pause until it is restored.")).toBeVisible();
  expect(screen.getByText(/Restore it from Integrations → Archived\.$/)).toBeVisible();
  expect(
    screen.getByText(
      "3 published workflows call it. Their MCP call steps fail until it is restored.",
    ),
  ).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));

  expect(state.archive).toHaveBeenCalledWith("c1");
  expect(onOpenChange).toHaveBeenCalledWith(false);
});

it("stays open on a refusal and says nothing for a connection nothing uses", async () => {
  state.impact = { agents: [], hidden_agents: 0, routines: 0, watches: 0, workflows: 0 };
  state.archive.mockRejectedValue(new Error("refused"));
  const onOpenChange = vi.fn();
  render(
    <ArchiveMcpConnectionDialog
      scope="personal"
      connection={{ ...connection, label: null }}
      open
      onOpenChange={onOpenChange}
    />,
  );

  expect(screen.getByText("Archive github?")).toBeVisible();
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.queryByText(/routine|watch|workflow/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));

  expect(onOpenChange).not.toHaveBeenCalledWith(false);
});

it("lists nothing until it knows what archiving reaches", () => {
  render(
    <ArchiveMcpConnectionDialog
      scope="organization"
      connection={connection}
      open
      onOpenChange={vi.fn()}
    />,
  );
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.getByRole("button", { name: "Archive" })).toBeDisabled();
});

it("says when what archiving reaches could not be read, and holds the archive", () => {
  state.failed = true;
  render(
    <ArchiveMcpConnectionDialog
      scope="organization"
      connection={connection}
      open
      onOpenChange={vi.fn()}
    />,
  );
  expect(
    screen.getByText("Could not read what archiving would stop. Close this and try again."),
  ).toBeVisible();
  expect(screen.getByRole("button", { name: "Archive" })).toBeDisabled();
});
