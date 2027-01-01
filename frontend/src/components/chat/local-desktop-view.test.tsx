import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { Browse } from "@/lib/browse";
import { useAuthStore } from "@/stores";
import { LocalDesktopView } from "./local-desktop-view";

const live = vi.hoisted(() => ({
  value: {
    browse: null as Browse | null,
    task: "",
    canControl: false,
    canRemember: false,
    status: "connecting" as string,
    send: vi.fn(),
  },
}));

vi.mock("@/hooks/use-live-browse", () => ({
  useLiveBrowse: () => live.value,
}));

function desktop(overrides: Partial<Browse> = {}): Browse {
  return {
    callId: "screen",
    runId: "run-1",
    goal: "Computer use",
    maxSteps: 20,
    url: null,
    title: "This computer",
    steps: [],
    image: "data:image/jpeg;base64,AA==",
    imageStep: 1,
    outcome: null,
    detail: null,
    navigable: false,
    ...overrides,
  };
}

beforeEach(() => {
  live.value = {
    browse: desktop(),
    task: "Computer use",
    canControl: true,
    canRemember: false,
    status: "live",
    send: vi.fn(),
  };
  useAuthStore.setState({
    user: { id: "u1", email: "ada@acme.test", is_active: true, created_at: "2026-11-20" },
  });
});

it("shows the local desktop beside the chat and keeps Take over available", async () => {
  render(<LocalDesktopView browse={desktop()} visible />);
  expect(screen.getByRole("heading", { name: "This computer" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Take over" }));
  expect(live.value.send).toHaveBeenCalledWith({ type: "take_over" });
});

it("says when the local desktop is starting, disconnected or unavailable", () => {
  const view = render(<LocalDesktopView browse={null} visible />);
  expect(screen.getByText("Environment not started")).toBeInTheDocument();

  live.value = { ...live.value, browse: desktop({ image: null }) };
  view.rerender(<LocalDesktopView browse={desktop({ image: null })} visible />);
  expect(screen.getByText("Preparing environment")).toBeInTheDocument();

  live.value = { ...live.value, status: "live", browse: desktop() };
  view.rerender(<LocalDesktopView browse={desktop()} visible />);
  expect(screen.getByRole("button", { name: "Take over" })).toBeEnabled();

  live.value = { ...live.value, status: "unavailable" };
  view.rerender(<LocalDesktopView browse={desktop()} visible />);
  expect(screen.getByText("Live view disconnected")).toBeInTheDocument();
  expect(screen.queryByText("Live", { exact: true })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Take over" })).not.toBeInTheDocument();

  live.value = { ...live.value, status: "gone", browse: null };
  view.rerender(<LocalDesktopView browse={desktop()} visible />);
  expect(screen.getByText("Environment unavailable")).toBeInTheDocument();
});

it("hides Take over when this person may only watch", () => {
  live.value = { ...live.value, canControl: false };
  render(<LocalDesktopView browse={desktop()} visible />);
  expect(screen.queryByRole("button", { name: "Take over" })).not.toBeInTheDocument();
});

it.each([null, "data:image/jpeg;base64,AA=="])(
  "reports a capture failure before the run ends with previous image %s",
  (image) => {
    const previous = desktop({ image });
    live.value = { ...live.value, browse: previous };
    const view = render(<LocalDesktopView browse={previous} visible />);

    view.rerender(
      <LocalDesktopView
        browse={desktop({ image: null, captureError: "Your computer is not connected." })}
        visible
      />,
    );
    expect(screen.getByText("Your computer is not connected.")).toBeInTheDocument();
    expect(screen.queryByText("Preparing environment")).not.toBeInTheDocument();
    expect(screen.queryByText("Live", { exact: true })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Take over" })).not.toBeInTheDocument();

    live.value = { ...live.value, browse: desktop() };
    view.rerender(<LocalDesktopView browse={desktop()} visible />);
    expect(screen.queryByText("Your computer is not connected.")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Take over" })).toBeEnabled();
  },
);

it("says when this person cannot watch the local desktop", () => {
  live.value = { ...live.value, status: "forbidden", browse: null };
  render(<LocalDesktopView browse={desktop()} visible />);
  expect(screen.getByText("Access unavailable")).toBeInTheDocument();
});

it("keeps Give back after a capture failure while this person holds the desktop", async () => {
  const held = desktop({ heldBy: "Ada", heldById: "u1" });
  live.value = { ...live.value, browse: held };
  const view = render(<LocalDesktopView browse={held} visible />);
  expect(screen.getByRole("button", { name: "Hand it back" })).toBeEnabled();

  const failed = desktop({
    image: null,
    captureError: "Your computer is not connected.",
    heldBy: "Ada",
    heldById: "u1",
  });
  live.value = {
    ...live.value,
    browse: desktop({ image: null, captureError: "Your computer is not connected." }),
    status: "live",
    canControl: true,
  };
  view.rerender(<LocalDesktopView browse={failed} visible />);
  expect(screen.getByText("Your computer is not connected.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Hand it back" })).toBeEnabled();
  await userEvent.click(screen.getByRole("button", { name: "Hand it back" }));
  expect(live.value.send).toHaveBeenCalledWith({ type: "give_back", remember: false });
});

it("reports a capture failure that only the preview socket received", () => {
  const chat = desktop();
  live.value = {
    ...live.value,
    browse: desktop({ image: null, captureError: "Your computer is not connected." }),
    status: "live",
  };
  render(<LocalDesktopView browse={chat} visible />);
  expect(screen.getByText("Your computer is not connected.")).toBeInTheDocument();
  expect(screen.queryByText("Preparing environment")).not.toBeInTheDocument();
  expect(screen.queryByText("Live", { exact: true })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Take over" })).not.toBeInTheDocument();
});

it.each([
  [null, "Environment not started"],
  [desktop({ outcome: "done", title: "This computer" }), "This computer"],
] as const)(
  "reports a disconnect when admission fails with previous browse %s",
  (browse, stale) => {
    live.value = { ...live.value, browse: null, status: "connecting" };
    render(
      <LocalDesktopView
        browse={browse}
        visible
        unavailable="Your computer is not connected: open the AgenticOS app on it"
      />,
    );
    expect(
      screen.getByText("Your computer is not connected: open the AgenticOS app on it"),
    ).toBeInTheDocument();
    expect(screen.queryByText(stale)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Take over" })).not.toBeInTheDocument();
  },
);

it("renders nothing while the desktop pane is hidden", () => {
  const { container } = render(<LocalDesktopView browse={desktop()} visible={false} />);
  expect(container).toBeEmptyDOMElement();
});

it("keeps a chat screenshot when the preview snapshot arrives empty", () => {
  live.value = {
    ...live.value,
    browse: desktop({ image: null, imageStep: -1 }),
    status: "live",
  };
  render(<LocalDesktopView browse={desktop()} visible />);
  expect(screen.getByRole("heading", { name: "This computer" })).toBeInTheDocument();
  expect(screen.queryByText("Preparing environment")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Take over" })).toBeEnabled();
});

it("keeps the last local screen after the run ends", () => {
  live.value = { ...live.value, status: "connecting", canControl: false };
  render(
    <LocalDesktopView
      browse={desktop({ outcome: "done", image: "data:image/jpeg;base64,AA==" })}
      visible
    />,
  );
  expect(screen.getByRole("heading", { name: "This computer" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Take over" })).not.toBeInTheDocument();
});
