import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { AnswerMark, CaseAnswer } from "./case-answer";

vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));

const ANSWER = { agentId: "a1", passed: true, answer: "Seven **days**.", error: null };

it("shows what the agent said and whether it was right", () => {
  render(<CaseAnswer answer={ANSWER} agentName="Support" />);
  expect(screen.getByRole("heading", { name: /Support/ })).toBeInTheDocument();
  expect(screen.getByText("days")).toBeInTheDocument();
  expect(screen.getByRole("img")).toHaveClass("text-success-ink");
});

it("says why there is no answer", () => {
  const { rerender } = render(
    <CaseAnswer
      answer={{ ...ANSWER, passed: false, answer: null, error: "Timed out" }}
      agentName="A"
    />,
  );
  expect(screen.getByText("Timed out")).toBeInTheDocument();
  expect(screen.getByRole("img")).toHaveClass("text-destructive-ink");
  rerender(<CaseAnswer answer={{ ...ANSWER, answer: null }} agentName="A" />);
  expect(screen.queryByText("Timed out")).toBeNull();
});

it("marks an answer nobody decided without a colour", () => {
  render(<AnswerMark passed={null} />);
  expect(screen.getByRole("img")).toHaveClass("bg-muted");
});
