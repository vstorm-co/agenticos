import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { DEFAULT_ENV, EnvironmentField } from "./environment-field";
import type { AgentEnvironment } from "@/types/agents";

const privateEnvironment: AgentEnvironment = {
  id: "private-env",
  agent_id: "agent",
  name: "PRIVATE ENVIRONMENT",
  version_id: "v1",
  version: 1,
  tracks_latest: false,
  is_default: false,
  behind_by: 0,
  logfire_token_secret_id: null,
  service_name: null,
  connections: [],
  guard_suite_ids: [],
  created_at: "2026-01-01T00:00:00Z",
};

it("offers only default without exposing private environment metadata", async () => {
  render(
    <EnvironmentField
      value={DEFAULT_ENV}
      onChange={vi.fn()}
      environments={[privateEnvironment]}
      defaultEnvironment={privateEnvironment}
      canViewConfiguration={false}
    />,
  );
  await userEvent.click(screen.getByRole("combobox", { name: "Environment" }));
  expect(screen.getByRole("option", { name: "Default" })).toBeVisible();
  expect(screen.queryByText("PRIVATE ENVIRONMENT")).not.toBeInTheDocument();
  expect(screen.getAllByRole("option")).toHaveLength(1);
});

it("preserves a held environment until the caller explicitly selects default", async () => {
  const change = vi.fn();
  render(
    <EnvironmentField
      value="held-env"
      onChange={change}
      environments={[privateEnvironment]}
      canViewConfiguration={false}
    />,
  );
  expect(change).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("combobox", { name: "Environment" }));
  await userEvent.click(screen.getByRole("option", { name: "Default" }));
  expect(change).toHaveBeenCalledWith(DEFAULT_ENV);
  expect(screen.queryByText("PRIVATE ENVIRONMENT")).not.toBeInTheDocument();
});
