import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Button } from "./button";

describe("Button component", () => {
  it("should render with children", () => {
    render(<Button>Click me</Button>);
    expect(screen.getByRole("button", { name: /click me/i })).toBeInTheDocument();
  });

  it("should handle click events", () => {
    const handleClick = vi.fn();
    render(<Button onClick={handleClick}>Click me</Button>);

    fireEvent.click(screen.getByRole("button"));
    expect(handleClick).toHaveBeenCalledTimes(1);
  });

  it("should apply variant classes", () => {
    render(<Button variant="destructive">Delete</Button>);
    const button = screen.getByRole("button");
    expect(button.className).toMatch(/destructive|red|danger/i);
  });

  it("should apply size classes", () => {
    render(<Button size="lg">Large Button</Button>);
    const button = screen.getByRole("button");
    expect(button).toBeInTheDocument();
  });

  it("should be disabled when disabled prop is true", () => {
    render(<Button disabled>Disabled</Button>);
    const button = screen.getByRole("button");
    expect(button).toBeDisabled();
  });

  it("should not trigger click when disabled", () => {
    const handleClick = vi.fn();
    render(
      <Button disabled onClick={handleClick}>
        Disabled
      </Button>,
    );

    fireEvent.click(screen.getByRole("button"));
    expect(handleClick).not.toHaveBeenCalled();
  });

  it("should support custom className", () => {
    render(<Button className="custom-class">Custom</Button>);
    const button = screen.getByRole("button");
    expect(button.className).toContain("custom-class");
  });

  it("should render as a link when asChild is used", () => {
    render(
      <Button asChild>
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
        <a href="/test/">Link Button</a>
      </Button>,
    );
    expect(screen.getByRole("link")).toBeInTheDocument();
  });

  it("should support different button types", () => {
    render(<Button type="submit">Submit</Button>);
    const button = screen.getByRole("button");
    expect(button).toHaveAttribute("type", "submit");
  });
  it("keeps the action name while busy and refuses another submission", () => {
    const click = vi.fn();
    const { rerender } = render(
      <Button loading onClick={click}>
        Save changes
      </Button>,
    );
    const button = screen.getByRole("button", { name: "Save changes" });
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(click).not.toHaveBeenCalled();
    rerender(<Button onClick={click}>Save changes</Button>);
    expect(button).toBeEnabled();
    expect(button).not.toHaveAttribute("aria-busy", "true");
    fireEvent.click(button);
    expect(click).toHaveBeenCalledOnce();
  });

  it("blocks child link handlers while an asChild action is unavailable", () => {
    const click = vi.fn();
    render(
      <Button asChild loading>
        <a href="#project" onClick={click}>
          Open project
        </a>
      </Button>,
    );
    const link = screen.getByRole("link", { name: "Open project" });
    expect(link).toHaveAttribute("aria-disabled", "true");
    expect(link).toHaveAttribute("aria-busy", "true");
    expect(fireEvent.click(link)).toBe(false);
    expect(click).not.toHaveBeenCalled();
  });

  it("preserves the caller's capture handler and externally controlled busy state", () => {
    const capture = vi.fn();
    render(
      <Button aria-busy onClickCapture={capture}>
        Refresh
      </Button>,
    );
    const button = screen.getByRole("button", { name: "Refresh" });
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toBeEnabled();
    fireEvent.click(button);
    expect(capture).toHaveBeenCalledOnce();
  });
});

it("keeps quiet destructive actions red before hover without changing button geometry", () => {
  render(<Button variant="destructive-ghost" size="icon" aria-label="Delete item" />);
  const button = screen.getByRole("button", { name: "Delete item" });
  expect(button).toHaveClass(
    "text-destructive-ink",
    "hover:bg-destructive/10",
    "h-(--control-height)",
    "w-(--control-height)",
  );
  expect(button).not.toHaveClass("text-foreground", "text-muted-foreground");
});

it("takes its height from the surface: 40px in a dialog or on a phone, 32px on a page", () => {
  // Round 3: one control height per surface, set by `MainViewport` from a tablet up.
  render(<Button>Save</Button>);
  expect(screen.getByRole("button", { name: "Save" })).toHaveClass(
    "h-(--control-height)",
    "text-(length:--control-text)",
  );
});
