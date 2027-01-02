import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import type { ToolStep } from "@/lib/tool-steps";
import { ServiceMark, ServiceMarks } from "./service-mark";

const step = (over: Partial<ToolStep>): ToolStep => ({
  label: "Step",
  detail: null,
  kind: "tool",
  ...over,
});

it("draws the service's logo, and the fallback where there is none or it does not load", () => {
  const fallback = <i data-testid="plug" />;
  const { container, rerender } = render(
    <ServiceMark step={step({ logoDomain: "linear.app" })} fallback={fallback} />,
  );
  expect(screen.queryByTestId("plug")).toBeNull();
  fireEvent.error(container.querySelector("img")!);
  expect(screen.getByTestId("plug")).toBeInTheDocument();

  rerender(<ServiceMark step={step({ brand: "gmail" })} fallback={fallback} />);
  expect(screen.queryByTestId("plug")).toBeNull();
  rerender(<ServiceMark step={step({})} fallback={fallback} />);
  expect(screen.getByTestId("plug")).toBeInTheDocument();
});

it("shows each service once, three at most, and nothing for our own tools", () => {
  const { container, rerender } = render(
    <ServiceMarks
      steps={[
        step({ logoDomain: "linear.app" }),
        step({ logoDomain: "linear.app" }),
        step({}),
        step({ logoDomain: "github.com" }),
        step({ logoDomain: "notion.so" }),
        step({ logoDomain: "figma.com" }),
      ]}
    />,
  );
  expect(container.querySelectorAll("img")).toHaveLength(3);
  rerender(<ServiceMarks steps={[step({})]} />);
  expect(container).toBeEmptyDOMElement();
});
