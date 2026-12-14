import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ZoomBar } from "./zoom-bar";

const flow = vi.hoisted(() => ({
  zoomIn: vi.fn(),
  zoomOut: vi.fn(),
  zoomTo: vi.fn(),
  fitView: vi.fn(),
  phone: false,
  zoom: 1.25,
}));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => flow.phone }));
vi.mock("@xyflow/react", () => ({
  useReactFlow: () => flow,
  useStore: (select: (state: { transform: [number, number, number] }) => unknown) =>
    select({ transform: [0, 0, flow.zoom] }),
}));

const FIT = { padding: 0.2 };

beforeEach(() => {
  vi.clearAllMocks();
  flow.phone = false;
  flow.zoom = 1.25;
});

/** Open the zoom menu and pick one of its steps. */
async function zoomStep(name: string) {
  await userEvent.click(screen.getByRole("button", { name: "Zoom, 125%" }));
  await userEvent.click(await screen.findByRole("menuitem", { name }));
}

describe("ZoomBar", () => {
  it("shows how far the canvas is zoomed, rounded to a whole percent", () => {
    flow.zoom = 0.666;
    render(<ZoomBar fitOptions={FIT} />);
    expect(screen.getByRole("button", { name: "Zoom, 67%" })).toHaveTextContent("67%");
  });

  it("zooms in, out and to actual size from the menu, animated", async () => {
    render(<ZoomBar fitOptions={FIT} />);

    await zoomStep("Zoom in");
    expect(flow.zoomIn).toHaveBeenCalledWith({ duration: 200 });
    await zoomStep("Zoom out");
    expect(flow.zoomOut).toHaveBeenCalledWith({ duration: 200 });
    await zoomStep("Zoom to 100%");
    expect(flow.zoomTo).toHaveBeenCalledWith(1, { duration: 200 });
  });

  it("fits the graph with the canvas's own framing, from the menu and the bar", async () => {
    render(<ZoomBar fitOptions={FIT} />);

    await zoomStep("Fit to view");
    expect(flow.fitView).toHaveBeenLastCalledWith({ padding: 0.2, duration: 200 });
    await userEvent.click(screen.getByRole("button", { name: "Fit to view" }));
    expect(flow.fitView).toHaveBeenCalledTimes(2);
  });

  it("switches between the hand and the select tool, marking the one in use", async () => {
    const onToolChange = vi.fn();
    render(<ZoomBar fitOptions={FIT} tool="pan" onToolChange={onToolChange} />);

    const hand = screen.getByRole("button", { name: "Hand: drag to move the canvas" });
    const select = screen.getByRole("button", { name: "Select: drag to select steps" });
    expect(hand).toHaveAttribute("aria-pressed", "true");
    expect(select).toHaveAttribute("aria-pressed", "false");

    await userEvent.click(select);
    expect(onToolChange).toHaveBeenLastCalledWith("select");
    await userEvent.click(hand);
    expect(onToolChange).toHaveBeenLastCalledWith("pan");
  });

  it("offers no tools and no tidying on a read-only canvas", () => {
    render(<ZoomBar fitOptions={FIT} />);
    expect(screen.queryByRole("button", { name: /Hand:/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Tidy up" })).toBeNull();
  });

  it("keeps the touch targets separate and moves tidy into the phone menu", async () => {
    flow.phone = true;
    const onTidy = vi.fn();
    render(<ZoomBar fitOptions={FIT} tool="pan" onToolChange={vi.fn()} onTidy={onTidy} />);
    expect(screen.queryByRole("button", { name: "Tidy up" })).toBeNull();
    for (const button of screen.getAllByRole("button").slice(1)) {
      expect(button).toHaveClass("touch:size-12");
    }
    await zoomStep("Tidy up");
    expect(onTidy).toHaveBeenCalledOnce();
  });

  it("tidies the steps where they may move", async () => {
    const onTidy = vi.fn();
    render(<ZoomBar fitOptions={FIT} onTidy={onTidy} />);
    await userEvent.click(screen.getByRole("button", { name: "Tidy up" }));
    expect(onTidy).toHaveBeenCalledOnce();
  });
});
