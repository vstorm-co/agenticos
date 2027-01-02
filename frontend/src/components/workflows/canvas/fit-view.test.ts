import { getViewportForBounds } from "@xyflow/react";
import { describe, expect, it } from "vitest";

import { entryFitOptions, fitViewOptions, minZoomFor } from "./fit-view";

describe("fitViewOptions", () => {
  it.each([false, true])("fits a twenty-step flow on a phone (readOnly=%s)", (readOnly) => {
    const bounds = { x: 0, y: 0, width: 6000, height: 200 };
    const options = fitViewOptions(readOnly, true);
    const viewport = getViewportForBounds(
      bounds,
      320,
      600,
      options.minZoom!,
      options.maxZoom!,
      options.padding!,
    );
    expect(bounds.width * viewport.zoom).toBeLessThanOrEqual(320);
    expect(viewport.zoom).toBeGreaterThan(0);
  });

  it("keeps the legibility floor on a wide screen", () => {
    expect(fitViewOptions(false, false).minZoom).toBe(0.55);
    expect(fitViewOptions(true, false).minZoom).toBe(0.5);
  });

  it("lets a phone shrink the whole flow into view, editable or read-only", () => {
    expect(fitViewOptions(false, true)).toMatchObject({ padding: 0.2, minZoom: 0 });
    expect(fitViewOptions(true, true)).toMatchObject({ padding: 0.15, minZoom: 0 });
  });

  it("never lets the canvas zoom out less far than its own framing went", () => {
    expect(minZoomFor(false)).toBeLessThanOrEqual(fitViewOptions(true, false).minZoom!);
    expect(minZoomFor(true)).toBeLessThanOrEqual(fitViewOptions(false, true).minZoom!);
  });
});

describe("entryFitOptions", () => {
  // Four 300 px cards, 80 px apart: 1,440 px of flow.
  const flow = [0, 380, 760, 1140].map((x, index) => ({
    id: `step-${index}`,
    position: { x },
    measured: { width: 300 },
  }));
  const whole = fitViewOptions(false, false);

  it("frames the whole flow at a readable size when it fits", () => {
    const options = entryFitOptions(flow, 1600, whole, false);
    expect(options.nodes).toBeUndefined();
    expect(options.minZoom).toBe(0.8);
  });

  it("opens a flow too long to read whole on its start, never shrunk below the entry zoom", () => {
    // 820 px of canvas holds about 610 px of flow at 80% with the padding.
    const options = entryFitOptions(flow, 820, whole, false);
    expect(options.nodes).toEqual([{ id: "step-0" }, { id: "step-1" }]);
    expect(options.minZoom).toBe(0.8);
  });

  it("frames at least the first step, however narrow the view", () => {
    expect(entryFitOptions(flow, 200, whole, false).nodes).toEqual([{ id: "step-0" }]);
  });

  it("opens a phone on the start as well, at the legibility floor", () => {
    const options = entryFitOptions(flow, 460, fitViewOptions(false, true), true);
    expect(options.nodes).toEqual([{ id: "step-0" }, { id: "step-1" }]);
    expect(options.minZoom).toBe(0.55);
    expect(options.maxZoom).toBe(0.7);
  });

  it("counts a step the canvas has not measured yet at its drawn width", () => {
    const unmeasured = flow.map(({ id, position }) => ({ id, position }));
    const options = entryFitOptions(unmeasured, 360, fitViewOptions(false, true), true);
    expect(options.nodes).toEqual([{ id: "step-0" }]);
  });

  it("leaves a view not yet measured to the whole-flow framing", () => {
    expect(entryFitOptions(flow, 0, whole, false)).toBe(whole);
    expect(entryFitOptions([], 1600, whole, false)).toBe(whole);
  });
});
