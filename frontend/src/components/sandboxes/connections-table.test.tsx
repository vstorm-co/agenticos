import { chooseRowAction, openRowActions } from "@/test-utils/row-actions";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as layout from "@/hooks/use-phone-layout";
import { ConnectionsTable } from "./connections-table";
import type { SandboxConnectionRecord } from "@/lib/sandbox-connections-api";

function connection(overrides: Partial<SandboxConnectionRecord> = {}): SandboxConnectionRecord {
  return {
    id: "c-1",
    name: "Local Docker",
    kind: "docker",
    base_url: "http://sandboxd:8080",
    secret_id: "s-1",
    default_runtime: "python",
    is_default: true,
    is_active: true,
    created_at: "2026-08-03T00:00:00Z",
    updated_at: null,
    ...overrides,
  };
}

function mount(rows: SandboxConnectionRecord[]) {
  const handlers = { onEdit: vi.fn(), onInspect: vi.fn(), onDelete: vi.fn() };
  render(<ConnectionsTable connections={rows} {...handlers} />);
  return handlers;
}

describe("ConnectionsTable", () => {
  it("lets a phone reader inspect a host without exposing its credentials or edit actions", async ({
    onTestFinished,
  }) => {
    const phone = vi.spyOn(layout, "usePhoneLayout").mockReturnValue(true);
    onTestFinished(() => phone.mockRestore());
    const host = connection();
    const inspect = vi.fn();
    render(
      <ConnectionsTable
        connections={[host, connection({ id: "c-2", name: "Spare", is_active: false })]}
        canManage={false}
        onEdit={vi.fn()}
        onDelete={vi.fn()}
        onInspect={inspect}
      />,
    );
    const row = screen.getByRole("button", { name: "Local Docker" });
    expect(row).toHaveAccessibleDescription(/Container service/);
    expect(screen.getByRole("button", { name: "Spare" })).toHaveAccessibleDescription(/Off/);
    await userEvent.click(row);
    const details = within(screen.getByRole("dialog", { name: /Local Docker/ }));
    expect(details.getByText("In the vault")).toBeVisible();
    expect(details.queryByText("s-1")).toBeNull();
    const menu = await openRowActions("Local Docker");
    expect(menu.getAllByRole("menuitem").map((item) => item.textContent)).toEqual([
      "What it allows",
    ]);
    await userEvent.click(menu.getByRole("menuitem", { name: "What it allows" }));
    expect(inspect).toHaveBeenCalledWith(host);
  });

  it("keeps the real column headers while the rows are loading", () => {
    render(
      <ConnectionsTable
        connections={[]}
        loading
        onEdit={vi.fn()}
        onInspect={vi.fn()}
        onDelete={vi.fn()}
      />,
    );

    expect(screen.getByRole("table")).toHaveAttribute("aria-busy", "true");
    expect(screen.getAllByRole("columnheader")).toHaveLength(5);
    expect(screen.getAllByRole("row")).toHaveLength(4);
    expect(screen.queryByText("Local Docker")).not.toBeInTheDocument();
  });

  it("says which host an agent gets when it names none", () => {
    // The only question this table exists to answer at a glance.
    mount([connection(), connection({ id: "c-2", name: "Big box", is_default: false })]);

    expect(screen.getByText("Default")).toBeVisible();
  });

  it("marks a connection that was switched off", () => {
    // It resolves for nothing, and a row that looked normal would leave an
    // operator hunting the wrong cause.
    mount([connection({ is_active: false })]);

    expect(screen.getByText("Off")).toBeVisible();
  });

  it("says a credential is missing rather than leaving the cell blank", () => {
    // It resolves and then refuses every session, inside somebody's
    // conversation rather than here.
    mount([connection({ secret_id: null })]);

    expect(screen.getByText("Missing")).toBeVisible();
  });

  it("never prints the credential itself, only that there is one", () => {
    mount([connection()]);

    expect(screen.getByText("In the vault")).toBeVisible();
    expect(screen.queryByText("s-1")).toBeNull();
  });

  it("names Daytona's address as theirs rather than showing an empty one", () => {
    // A blank cell reads as a misconfiguration rather than as the answer.
    mount([connection({ kind: "daytona", base_url: null })]);

    expect(screen.getByText("Daytona cloud")).toBeVisible();
    expect(screen.getByText("The service's own API")).toBeVisible();
  });

  it("shows a container connection with no address as unset", () => {
    mount([connection({ base_url: null })]);

    expect(screen.getByText("—")).toBeVisible();
  });

  it("says the service decides the runtime when the connection does not", () => {
    mount([connection({ default_runtime: null })]);

    expect(screen.getByText("the service's own")).toBeVisible();
  });

  it("offers the policy only where there is a service to ask", async () => {
    // Daytona publishes none: what it allows is an account setting on their side.
    mount([connection(), connection({ id: "c-2", name: "Daytona", kind: "daytona" })]);

    const docker = await openRowActions("Local Docker");
    expect(docker.getByRole("menuitem", { name: "What it allows" })).toBeVisible();
    await userEvent.keyboard("{Escape}");
    const daytona = await openRowActions("Daytona");
    expect(daytona.queryByRole("menuitem", { name: "What it allows" })).toBeNull();
  });

  it("sorts by name from its header's menu, since the caller holds every row", async () => {
    mount([
      connection({ id: "c-1", name: "Local Docker" }),
      connection({ id: "c-2", name: "Big box", is_default: false }),
    ]);

    await userEvent.click(screen.getByRole("button", { name: "Name" }));
    await userEvent.click(screen.getByRole("menuitemcheckbox", { name: "A to Z" }));

    const names = Array.from(
      screen.getAllByRole("rowgroup")[1]!.querySelectorAll("tr > td:first-child"),
      (cell) => cell.querySelector("[title]")?.textContent,
    );
    expect(names).toEqual(["Big box", "Local Docker"]);
  });

  it("hands each action the row it was pressed on", async () => {
    const handlers = mount([connection()]);

    await chooseRowAction("Local Docker", "What it allows");
    await chooseRowAction("Local Docker", "Edit");
    await chooseRowAction("Local Docker", "Delete");

    expect(handlers.onInspect).toHaveBeenCalledWith(expect.objectContaining({ id: "c-1" }));
    expect(handlers.onEdit).toHaveBeenCalledWith(expect.objectContaining({ id: "c-1" }));
    expect(handlers.onDelete).toHaveBeenCalledWith(expect.objectContaining({ id: "c-1" }));
  });
});

it("identifies E2B as a cloud connection without showing a fake address", () => {
  mount([connection({ kind: "e2b", base_url: null })]);
  expect(screen.getByText("E2B cloud")).toBeVisible();
  expect(screen.getByText("The service's own API")).toBeVisible();
});

it("identifies boxd as a cloud connection without showing a fake address", () => {
  mount([connection({ kind: "boxd", base_url: null, default_runtime: "data-tools" })]);
  expect(screen.getByText("boxd cloud")).toBeVisible();
  expect(screen.getByText("The service's own API")).toBeVisible();
  expect(screen.getByText("data-tools")).toBeVisible();
});

it("names an OpenSandbox server and shows its configured address", () => {
  mount([
    connection({
      kind: "opensandbox",
      base_url: "https://sandbox.example",
      default_runtime: "python:3.12-slim",
    }),
  ]);
  expect(screen.getByText("OpenSandbox")).toBeInTheDocument();
  expect(screen.getByText("https://sandbox.example")).toBeInTheDocument();
});

it("pages all held connections and preserves row actions on later pages", async () => {
  const user = userEvent.setup();
  const handlers = mount(
    Array.from({ length: 51 }, (_, index) =>
      connection({ id: `host-${index}`, name: `Host ${String(index).padStart(2, "0")}` }),
    ),
  );
  expect(screen.getByText("1 / 2")).toBeInTheDocument();
  expect(screen.queryByText("Host 50")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Next page" }));
  expect(screen.getByText("Host 50")).toBeInTheDocument();
  await chooseRowAction("Host 50", "Edit");
  expect(handlers.onEdit).toHaveBeenCalledWith(expect.objectContaining({ id: "host-50" }));
});
