import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  ReplyQuote,
  ReplyingTo,
  replyExcerpt,
  replyPassage,
  selectedPassage,
  selectedPassageMessageId,
} from "./reply-quote";
import { useAuthStore } from "@/stores";

const anna = { user_id: "u-2", name: "Anna", has_avatar: false, avatar_color: null };

beforeEach(() => {
  useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
});

describe("ReplyQuote", () => {
  it("says whom the turn answers - a teammate, the reader, or an agent by name", () => {
    const { rerender } = render(
      <ReplyQuote reply={{ messageId: "m", role: "user", excerpt: "x", sender: anna }} />,
    );
    expect(screen.getByText("In reply to Anna")).toBeInTheDocument();

    rerender(<ReplyQuote reply={{ messageId: "m", role: "user", excerpt: "x" }} />);
    expect(screen.getByText("In reply to you")).toBeInTheDocument();

    rerender(
      <ReplyQuote
        reply={{
          messageId: "m",
          role: "user",
          excerpt: "x",
          account: { platform: "slack", name: "ada" },
        }}
      />,
    );
    expect(screen.getByText("In reply to ada")).toBeInTheDocument();

    rerender(
      <ReplyQuote
        reply={{ messageId: "m", role: "assistant", excerpt: "x", agentId: "a-1" }}
        agents={[{ id: "a-1", name: "Analyst" }]}
        align="start"
      />,
    );
    expect(screen.getByText("In reply to Analyst")).toBeInTheDocument();

    rerender(<ReplyQuote reply={{ messageId: "m", role: "assistant", excerpt: "x" }} />);
    expect(screen.getByText("In reply to The agent")).toBeInTheDocument();
  });

  it("goes to the message it quotes, and lights it for a moment", async () => {
    const target = document.createElement("div");
    target.dataset.messageId = "m-7";
    target.scrollIntoView = vi.fn();
    target.animate = vi.fn();
    document.body.append(target);

    render(<ReplyQuote reply={{ messageId: "m-7", role: "assistant", excerpt: "Plan: A" }} />);
    await userEvent.click(screen.getByRole("button", { name: /Plan: A/ }));

    expect(target.scrollIntoView).toHaveBeenCalled();
    expect(target.animate).toHaveBeenCalled();
    target.remove();
  });

  it("does nothing for a quoted message no longer on screen", async () => {
    render(<ReplyQuote reply={{ messageId: "gone", role: "assistant", excerpt: "old" }} />);
    await userEvent.click(screen.getByRole("button", { name: /old/ }));
  });

  it("expands the full saved passage when its source is gone", async () => {
    const excerpt = "First line\nSecond line\nLast saved line";
    render(<ReplyQuote reply={{ messageId: "gone", role: "assistant", excerpt, passage: true }} />);
    const passage = screen.getByText(excerpt, { normalizer: (text) => text });
    const more = screen.getByRole("button", { name: "Show more" });
    expect(passage).toHaveClass("line-clamp-2");
    expect(more).toHaveAttribute("aria-expanded", "false");

    await userEvent.click(more);
    expect(passage).not.toHaveClass("line-clamp-2");
    const less = screen.getByRole("button", { name: "Show less" });
    expect(less).toHaveAttribute("aria-expanded", "true");

    await userEvent.click(less);
    expect(passage).toHaveClass("line-clamp-2");
  });

  it("jumps without animation when reduced motion is requested", async () => {
    const media = window.matchMedia("");
    const match = vi.spyOn(window, "matchMedia").mockReturnValue({ ...media, matches: true });
    const target = document.createElement("div");
    target.dataset.messageId = "still";
    target.scrollIntoView = vi.fn();
    target.animate = vi.fn();
    document.body.append(target);
    render(
      <ReplyQuote reply={{ messageId: "still", role: "assistant", excerpt: "Still quote" }} />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Still quote/ }));
    expect(target.scrollIntoView).toHaveBeenCalledWith({ behavior: "auto", block: "center" });
    expect(target.animate).not.toHaveBeenCalled();
    target.remove();
    match.mockRestore();
  });

  it("folds a message into one short line", () => {
    expect(replyExcerpt("a\n\n  b")).toBe("a b");
    expect(replyExcerpt("x".repeat(300))).toBe(`${"x".repeat(280)}…`);
  });

  it("keeps a selected passage past the whole-message excerpt", () => {
    expect(replyPassage("  step two\n\n about dates  ")).toBe("  step two\n\n about dates  ");
    expect(replyPassage("x".repeat(300))).toBe("x".repeat(300));
    expect(replyPassage("y".repeat(8000))).toBe("y".repeat(8000));
    expect(replyPassage("y".repeat(8001))).toBe(`${"y".repeat(7999)}…`);
    expect(replyPassage("🙂".repeat(8000))).toBe("🙂".repeat(8000));
  });

  it("reads a selection only when it sits inside the message", () => {
    const root = document.createElement("p");
    root.setAttribute("data-message-text", "");
    root.textContent = "Plan: step two about dates";
    document.body.append(root);
    expect(selectedPassage(null)).toBeNull();
    expect(selectedPassageMessageId(null)).toBeNull();
    expect(selectedPassage(root)).toBeNull();

    const range = document.createRange();
    range.selectNodeContents(root);
    window.getSelection()?.removeAllRanges();
    window.getSelection()?.addRange(range);
    expect(selectedPassage(root)).toBe("Plan: step two about dates");
    root.setAttribute("data-source-message-id", "m-early");
    expect(selectedPassageMessageId(root)).toBe("m-early");

    const outside = document.createElement("p");
    outside.textContent = "elsewhere";
    document.body.append(outside);
    const other = document.createRange();
    other.selectNodeContents(outside);
    window.getSelection()?.removeAllRanges();
    window.getSelection()?.addRange(other);
    expect(selectedPassage(root)).toBeNull();
    expect(selectedPassageMessageId(root)).toBeNull();

    root.textContent = "   ";
    const blank = document.createRange();
    blank.selectNodeContents(root);
    window.getSelection()?.removeAllRanges();
    window.getSelection()?.addRange(blank);
    expect(selectedPassage(root)).toBeNull();
    root.remove();
    outside.remove();
  });
});

describe("ReplyingTo", () => {
  it("names whom the reply being written answers, and lets it be dropped", async () => {
    const cancel = vi.fn();
    const { rerender } = render(
      <ReplyingTo
        reply={{ messageId: "m", role: "assistant", excerpt: "Plan", agentName: "Analyst" }}
        onCancel={cancel}
      />,
    );
    expect(screen.getByText("Analyst")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Don't reply" }));
    expect(cancel).toHaveBeenCalled();

    rerender(
      <ReplyingTo reply={{ messageId: "m", role: "user", excerpt: "x" }} onCancel={cancel} />,
    );
    expect(screen.getByText("Replying to yourself")).toBeInTheDocument();

    rerender(
      <ReplyingTo
        reply={{
          messageId: "m",
          role: "assistant",
          excerpt: "a__b  = 1\n\nprint(a__b)",
          passage: true,
        }}
        onCancel={cancel}
      />,
    );
    expect(
      screen.getByText("a__b  = 1\n\nprint(a__b)", { normalizer: (text) => text }),
    ).toHaveClass("whitespace-pre-wrap");
  });
});
