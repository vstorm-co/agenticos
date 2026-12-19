import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useSkillShortcut } from "./skill-shortcut";
import { useAgenticOSAskStore } from "@/stores/agenticos-ask-store";
import { Perm, type Permission } from "@/types/permissions";

/**
 * "Make a skill of this" (#2301): a new AgenticOS chat, which cannot see this
 * one, is handed what was asked and how it was answered - and only somebody who
 * may write skills and run agents is offered it.
 */

const state = vi.hoisted(() => ({ held: [] as string[] }));

vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (permission: Permission) => state.held.includes(permission) }),
}));
vi.mock("@/hooks/use-ask-agenticos", async () => {
  const { useAgenticOSAskStore } = await import("@/stores/agenticos-ask-store");
  return {
    useAskAgenticOS:
      () =>
      (text = "") =>
        useAgenticOSAskStore.getState().ask(text),
  };
});

/** The action as the menu draws it: one row, named by its label. */
function SkillShortcut(props: { request: string; answer: string; conversationId?: string }) {
  const action = useSkillShortcut(props);
  return action ? (
    <button type="button" aria-label={action.label} onClick={action.onSelect} />
  ) : null;
}

const REQUEST = "Compare these three vendors";
const ANSWER = "I read each pricing page, then built a table.";

beforeEach(() => {
  state.held = [Perm.skillsEdit, Perm.skillsCreate, Perm.agentsRun];
  useAgenticOSAskStore.setState({ request: null });
});

describe("SkillShortcut", () => {
  it("hands AgenticOS the request and the answer", async () => {
    render(<SkillShortcut request={REQUEST} answer={ANSWER} />);

    await userEvent.click(screen.getByRole("button", { name: "Make a skill of this" }));

    const asked = useAgenticOSAskStore.getState().request;
    expect(asked?.text).toContain(REQUEST);
    expect(asked?.text).toContain(ANSWER);
  });

  it("hands a saved turn's conversation over to be read whole", async () => {
    // The steps and tool calls that made the answer are in the conversation, not
    // in its last words.
    render(<SkillShortcut request={REQUEST} answer={ANSWER} conversationId="c-42" />);

    await userEvent.click(screen.getByRole("button", { name: "Make a skill of this" }));

    const text = useAgenticOSAskStore.getState().request?.text;
    expect(text).toContain("c-42");
    expect(text).toContain("read_conversation");
    expect(text).toContain(REQUEST);
    expect(text).not.toContain(ANSWER);
  });

  it("cuts a long answer short rather than flooding the chat", async () => {
    render(<SkillShortcut request={REQUEST} answer={`${"a".repeat(2000)}TAIL`} />);

    await userEvent.click(screen.getByRole("button", { name: "Make a skill of this" }));

    expect(useAgenticOSAskStore.getState().request?.text).not.toContain("TAIL");
  });

  it("is not offered to somebody who may not write skills", () => {
    state.held = [Perm.agentsRun];
    render(<SkillShortcut request={REQUEST} answer={ANSWER} />);

    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("is not offered to somebody who may not run agents", () => {
    state.held = [Perm.skillsEdit];
    render(<SkillShortcut request={REQUEST} answer={ANSWER} />);

    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
