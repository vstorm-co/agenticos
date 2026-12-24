import { fireEvent, render as renderBase, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { ApprovalReviewerCard } from "./approval-reviewer-card";
import type { ApprovalReviewerSpec } from "@/types/agents";

const listed = vi.hoisted(() => ({
  profiles: [] as { id: string; label: string; chat_capable?: boolean }[],
}));
vi.mock("@/hooks", () => ({
  useModelProviders: () => ({ profiles: listed.profiles, profilesStatus: "ready" }),
}));
beforeEach(() => {
  listed.profiles = [{ id: "haiku", label: "Claude Haiku" }];
});
vi.mock("@/components/agents/model-profile-picker", () => ({
  ModelProfilePicker: ({ onChange }: { onChange: (id: string | null) => void }) => (
    <button type="button" onClick={() => onChange("sonnet")}>
      pick-model
    </button>
  ),
}));

const LOW_RISK: ApprovalReviewerSpec = {
  name: "low-risk",
  model_profile_id: "haiku",
  question: "Could this send anything outside the company?",
  tools: ["send_email"],
  include_conversation: false,
};

function show(value: ApprovalReviewerSpec | null | undefined, onChange = vi.fn()) {
  const view = renderBase(
    <NextIntlClientProvider locale="en" messages={messages}>
      <ApprovalReviewerCard value={value} onChange={onChange} />
    </NextIntlClientProvider>,
  );
  for (const summary of view.container.querySelectorAll<HTMLElement>(
    "details[data-focus-frame] > summary",
  )) {
    fireEvent.click(summary);
  }
  return { onChange, view };
}

describe("ApprovalReviewerCard", () => {
  it("says it is off and that every call waits for a person", () => {
    const { view } = show(undefined);
    expect(view.container.querySelector('[data-tour="agent-approval-reviewer"]')).toHaveTextContent(
      "Approval reviewer",
    );
    expect(screen.getByText("Off")).toBeInTheDocument();
    expect(
      screen.getByText("Off. Every call that needs approval waits for a person."),
    ).toBeVisible();
  });

  it("adds a draft reviewer on the organization's first model, with no tools", async () => {
    const { onChange } = show(null);
    await userEvent.click(screen.getByRole("button", { name: "Add an approval reviewer" }));
    expect(onChange).toHaveBeenCalledWith({
      name: "approval-reviewer",
      model_profile_id: "haiku",
      question: "",
      tools: [],
      include_conversation: false,
    });
  });

  it("adds a draft reviewer with no model when the organization has none", async () => {
    listed.profiles = [];
    const { onChange } = show(undefined);
    await userEvent.click(screen.getByRole("button", { name: "Add an approval reviewer" }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ model_profile_id: null }));
  });

  it("says a configured reviewer never releases a call a person must decide", () => {
    show(LOW_RISK);
    expect(screen.getByText("Approves 1 tool")).toBeInTheDocument();
    expect(
      screen.getByText(
        "It approves only calls this agent's own tool settings hold. A tool that always asks, Ask about everything and a routine's Ask first still wait for a person.",
      ),
    ).toBeVisible();
  });

  it("edits each field and keeps the rest", async () => {
    const { onChange } = show(LOW_RISK);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "outbound" } });
    expect(onChange).toHaveBeenLastCalledWith({ ...LOW_RISK, name: "outbound" });
    fireEvent.change(screen.getByLabelText("Question a call must answer no to"), {
      target: { value: "Could this cost money?" },
    });
    expect(onChange).toHaveBeenLastCalledWith({ ...LOW_RISK, question: "Could this cost money?" });
    await userEvent.click(screen.getByRole("button", { name: "pick-model" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...LOW_RISK, model_profile_id: "sonnet" });
    await userEvent.click(screen.getByRole("switch", { name: "Let it read the conversation" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...LOW_RISK, include_conversation: true });
  });

  it("reads one tool per line, without blanks or repeats, and keeps what was typed", () => {
    const saved: ApprovalReviewerSpec[] = [];
    function Editing() {
      const [value, setValue] = useState<ApprovalReviewerSpec | null>(LOW_RISK);
      return (
        <ApprovalReviewerCard
          value={value}
          onChange={(next) => {
            if (next) saved.push(next);
            setValue(next);
          }}
        />
      );
    }
    renderBase(
      <NextIntlClientProvider locale="en" messages={messages}>
        <Editing />
      </NextIntlClientProvider>,
    );
    fireEvent.click(screen.getByText("Approval reviewer"));
    const typed = "send_email\n\n  post_message \nsend_email\n";
    fireEvent.change(screen.getByLabelText("Tools it may approve"), { target: { value: typed } });
    expect(saved.at(-1)).toEqual({ ...LOW_RISK, tools: ["send_email", "post_message"] });
    expect(screen.getByLabelText("Tools it may approve")).toHaveValue(typed);
  });

  it("shows the stored tools again once they change from elsewhere", () => {
    const { view } = show(LOW_RISK);
    fireEvent.change(screen.getByLabelText("Tools it may approve"), {
      target: { value: "send_email\npost_message" },
    });
    view.rerender(
      <NextIntlClientProvider locale="en" messages={messages}>
        <ApprovalReviewerCard value={LOW_RISK} onChange={vi.fn()} />
      </NextIntlClientProvider>,
    );
    expect(screen.getByLabelText("Tools it may approve")).toHaveValue("send_email");
  });

  it("removes the reviewer, so every call waits for a person again", async () => {
    const { onChange } = show(LOW_RISK);
    await userEvent.click(screen.getByRole("button", { name: "Remove the approval reviewer" }));
    expect(onChange).toHaveBeenCalledWith(null);
  });
});
