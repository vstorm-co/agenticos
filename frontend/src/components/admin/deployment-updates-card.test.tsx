import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { version } from "../../../package.json";
import { ApiError } from "@/lib/api-error";
import { DeploymentUpdatesCard } from "./deployment-updates-card";

const [major, minor] = version.split(".");
const newerVersion = `${major}.${Number(minor) + 1}.0`;
let advertisedVersion = newerVersion;

const mocks = vi.hoisted(() => ({
  mutate: vi.fn(),
  actionError: null as unknown,
  status: {
    data: {
      configured: true,
      reachable: true,
      pipeline_url: null as string | null,
      managed_by: null as "desktop" | null,
      operation: null as {
        id: string;
        version: string;
        phase: string;
        scheduled_for?: number;
        reason?: string;
        backup_id?: string;
      } | null,
    },
    isError: false,
    refetch: vi.fn(),
  },
}));
vi.mock("next-intl", () => ({
  useTranslations: () => (key: string) => key,
  useLocale: () => "en",
}));
vi.mock("@/hooks/use-deployment-updates", () => ({
  useDeploymentUpdates: () => ({
    status: mocks.status,
    action: {
      mutate: mocks.mutate,
      isPending: false,
      isError: mocks.actionError !== null,
      error: mocks.actionError,
    },
  }),
}));
vi.mock("@/hooks/use-release-update", () => ({
  useReleaseUpdate: () => ({
    data: {
      latest: {
        version: advertisedVersion,
        url: `https://github.com/vstorm-co/agenticos/releases/tag/v${advertisedVersion}`,
      },
    },
    refetch: vi.fn(),
  }),
}));
beforeEach(() => {
  advertisedVersion = newerVersion;
  mocks.mutate.mockReset();
  mocks.status.data.configured = true;
  mocks.status.data.reachable = true;
  mocks.status.data.operation = null;
  mocks.status.data.pipeline_url = null;
  mocks.status.data.managed_by = null;
  mocks.actionError = null;
});
it("prepares the advertised release but never applies it automatically", () => {
  render(<DeploymentUpdatesCard />);
  fireEvent.click(screen.getByRole("button", { name: "prepare" }));
  expect(mocks.mutate).toHaveBeenCalledExactlyOnceWith({
    kind: "prepare",
    payload: { version: newerVersion },
  });
  expect(screen.getByRole("link", { name: "changelog" })).toHaveAttribute(
    "href",
    expect.stringContaining(`v${newerVersion}`),
  );
});
it("requires confirmation before applying a ready operation", () => {
  mocks.status.data.operation = { id: "a".repeat(32), version: newerVersion, phase: "ready" };
  render(<DeploymentUpdatesCard />);
  fireEvent.click(screen.getByRole("button", { name: "updateNow" }));
  expect(mocks.mutate).not.toHaveBeenCalled();
  const buttons = screen.getAllByRole("button", { name: "updateNow" });
  fireEvent.click(buttons[buttons.length - 1]!);
  expect(mocks.mutate).toHaveBeenCalledExactlyOnceWith({
    kind: "apply",
    payload: { id: "a".repeat(32), scheduled_for: null },
  });
});
it("only permits a future schedule and can cancel a scheduled operation", () => {
  mocks.status.data.operation = { id: "b".repeat(32), version: newerVersion, phase: "ready" };
  const view = render(<DeploymentUpdatesCard />);
  expect(screen.getByRole("button", { name: "schedule" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("scheduleTime"), {
    target: { value: "2020-01-01T12:00" },
  });
  expect(screen.getByRole("button", { name: "schedule" })).toBeDisabled();
  mocks.status.data.operation.phase = "scheduled";
  view.rerender(<DeploymentUpdatesCard />);
  fireEvent.click(screen.getByRole("button", { name: "cancel" }));
  expect(mocks.mutate).toHaveBeenCalledWith({ kind: "cancel", payload: { id: "b".repeat(32) } });
});
it("shows how to connect the updater instead of a button that cannot work", () => {
  mocks.status.data.configured = false;
  mocks.status.data.reachable = false;
  render(<DeploymentUpdatesCard />);
  expect(screen.getByText("methods.none.title")).toBeInTheDocument();
  expect(screen.getByText(/deploy\/updater\/install\.py/)).toBeInTheDocument();
  expect(screen.getByText("UPDATE_STATE_DIR=/run/agenticos-updater")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "prepare" })).not.toBeInTheDocument();
});
it("links the configured pipeline when no updater is connected", () => {
  mocks.status.data.configured = false;
  mocks.status.data.reachable = false;
  mocks.status.data.pipeline_url = "https://github.com/company/platform/actions";
  render(<DeploymentUpdatesCard />);
  expect(screen.getByText("methods.pipeline.title")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "pipeline" })).toHaveAttribute(
    "href",
    mocks.status.data.pipeline_url,
  );
  expect(screen.queryByText(/install\.py/)).not.toBeInTheDocument();
});
it("sends a desktop-managed workspace to the desktop app, not to a server updater", () => {
  mocks.status.data.configured = false;
  mocks.status.data.reachable = false;
  mocks.status.data.managed_by = "desktop";
  render(<DeploymentUpdatesCard />);
  expect(screen.getByText("methods.desktop.hint")).toBeInTheDocument();
  expect(screen.queryByText(/install\.py/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "prepare" })).not.toBeInTheDocument();
});
it("tells an unreachable updater apart from one never installed", () => {
  mocks.status.data.reachable = false;
  render(<DeploymentUpdatesCard />);
  expect(screen.getByText("notResponding")).toBeInTheDocument();
  expect(screen.getByText(/systemctl status agenticos-updater/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "prepare" })).not.toBeInTheDocument();
});
it("names the updater's refusal instead of a generic failure", () => {
  mocks.actionError = new ApiError(400, "Bad request", {
    error: { code: "BAD_REQUEST", message: "refused", details: { reason: "insufficient_disk" } },
  });
  render(<DeploymentUpdatesCard />);
  expect(screen.getByRole("alert")).toHaveTextContent("refused");
});
it("keeps migration failure and recovery instructions visible", () => {
  mocks.status.data.operation = {
    id: "c".repeat(32),
    version: newerVersion,
    phase: "failed",
    reason: "health_failed",
    backup_id: "c".repeat(32) + "/final",
  };
  render(<DeploymentUpdatesCard />);
  expect(screen.getByRole("alert")).toHaveTextContent("failure");
  expect(screen.getByText("recovery")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "updateNow" })).not.toBeInTheDocument();
});

it("does not offer preparation when the advertised release is already installed", () => {
  advertisedVersion = version;
  render(<DeploymentUpdatesCard />);
  expect(screen.getByText("latestInstalled")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "prepare" })).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "changelog" })).not.toBeInTheDocument();
  expect(mocks.mutate).not.toHaveBeenCalled();
});
