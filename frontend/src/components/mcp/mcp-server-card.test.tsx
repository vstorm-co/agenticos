import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { McpServerCard } from "./mcp-server-card";

it("keeps server actions separate from opening its resource card", () => {
  const open = vi.fn();
  const connect = vi.fn();
  render(
    <McpServerCard
      name="Team tools"
      icon={null}
      url={null}
      description="Search shared documents"
      onOpen={open}
      actions={<button onClick={connect}>Manage accounts</button>}
    />,
  );
  expect(screen.getByRole("group", { name: "Team tools" })).toHaveClass("bg-card");
  fireEvent.click(screen.getByText("Search shared documents"));
  expect(open).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "Manage accounts" }));
  expect(connect).toHaveBeenCalledOnce();
  expect(open).toHaveBeenCalledOnce();
});

it("keeps the page's verbs beside the logo and the line on its state at the foot", () => {
  render(
    <McpServerCard
      name="Team tools"
      icon={null}
      url={null}
      description="Search shared documents"
      status="Your account"
      actions={<button>Connect</button>}
    />,
  );
  const foot = screen.getByText("Your account");
  const verb = screen.getByRole("button", { name: "Connect" });
  const about = screen.getByText("Search shared documents");
  expect(verb.compareDocumentPosition(about)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  expect(about.compareDocumentPosition(foot)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
});

it("shows where the server stands as a ring round its logo, read out in words", () => {
  const { container } = render(
    <McpServerCard
      name="Team tools"
      icon={null}
      url={null}
      description="Search shared documents"
      ring={{ tone: "draft", label: "Needs authorization" }}
    />,
  );
  const ring = container.querySelector('[data-status-ring="draft"]');
  expect(ring).not.toBeNull();
  expect(screen.getByText("Needs authorization")).toHaveClass("status-ring-word");
  expect(ring?.contains(screen.getByText("Needs authorization"))).toBe(true);
});

it("draws no ring where the page gives none", () => {
  const { container } = render(
    <McpServerCard
      name="Team tools"
      icon={null}
      url={null}
      description="Search shared documents"
      status="Your account"
    />,
  );
  expect(container.querySelector("[data-status-ring]")).toBeNull();
  expect(screen.getByText("Your account")).toBeInTheDocument();
});
