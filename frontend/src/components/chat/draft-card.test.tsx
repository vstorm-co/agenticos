import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DraftCardView, TurnDrafts } from "./draft-card";
import { useDraftCorrectionsStore } from "@/stores/draft-corrections-store";
import { type DraftCard, type DraftField } from "@/lib/drafts";
import type { ToolCall } from "@/types";

const writeText = vi.fn().mockResolvedValue(undefined);
const write = vi.fn().mockResolvedValue(undefined);

beforeEach(() => {
  useDraftCorrectionsStore.getState().reset();
  writeText.mockClear();
  write.mockClear();
  vi.stubGlobal("navigator", { clipboard: { writeText, write } });
});

function field(overrides: Partial<DraftField> = {}): DraftField {
  return { name: null, text: "Hi Marta,", format: "text", ...overrides };
}

function card(fields: DraftField[], extra: Partial<DraftCard> = {}): DraftCard {
  return {
    id: "tc-1",
    title: "Reply to Marta",
    kind: "email",
    versions: [{ label: null, fields }],
    ...extra,
  };
}

describe("a draft card", () => {
  it("copies each field on its own, as plain text", async () => {
    const body = "\n\nHi Marta,\n\nBest\n";
    render(
      <DraftCardView
        card={card([
          field({ name: "Subject", text: "Re: Q4 deck" }),
          field({ name: "Body", text: body }),
        ])}
      />,
    );

    const buttons = screen.getAllByRole("button", { name: "Copy to clipboard" });
    expect(buttons).toHaveLength(2);
    await userEvent.click(buttons[1]!);

    expect(writeText).toHaveBeenCalledWith("Hi Marta,\n\nBest");
    expect(write).not.toHaveBeenCalled();
  });

  it("sets a text beside its translation and copies the pair as one", async () => {
    render(
      <DraftCardView
        card={card(
          [
            field({ name: "English", text: "Thanks for the deck." }),
            field({ name: "Polski", text: "Dzięki za prezentację." }),
          ],
          { kind: "Translation" },
        )}
      />,
    );

    expect(screen.getByText("Thanks for the deck.")).toBeInTheDocument();
    expect(screen.getByText("Dzięki za prezentację.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Copy all" }));
    expect(writeText).toHaveBeenCalledWith(
      "English\nThanks for the deck.\n\nPolski\nDzięki za prezentację.",
    );
  });

  it("keeps an accessible selected version when a streamed update removes versions", async () => {
    const versions = [
      { label: "First", fields: [field()] },
      { label: "Second", fields: [field({ text: "Second draft" })] },
      { label: "Third", fields: [field({ text: "Third draft" })] },
    ];
    const { rerender } = render(<DraftCardView card={card([], { versions })} />);
    await userEvent.click(screen.getByRole("tab", { name: "Third" }));
    rerender(<DraftCardView card={card([], { versions: versions.slice(0, 2) })} />);
    expect(screen.getByRole("tab", { name: "Second" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveAccessibleName("Second");
    expect(screen.getByText("Second draft")).toBeVisible();
  });

  it("shows the full kind on hover, where it is cut short", () => {
    render(<DraftCardView card={card([field({ name: "Body" })], { kind: "slack message" })} />);

    expect(screen.getByText("slack message").getAttribute("title")).toBe("slack message");
  });

  it("names a field only when its version has several", () => {
    render(<DraftCardView card={card([field({ name: "Body" })])} />);

    expect(screen.queryByText("Body")).toBeNull();
    expect(screen.queryByRole("tablist")).toBeNull();
  });

  it("shows the field names of a multi-field version", () => {
    render(
      <DraftCardView
        card={card([field({ name: "Opening", text: "a" }), field({ name: "Body", text: "b" })])}
      />,
    );

    expect(screen.getByText("Opening")).toBeVisible();
    expect(screen.getByText("Body")).toBeVisible();
  });

  it("sets a message's subject as its header, with a copy of its own", () => {
    render(
      <DraftCardView
        card={card([
          field({ name: "Subject", text: "Re: Q4" }),
          field({ name: "Body", text: "b" }),
        ])}
      />,
    );

    const header = document.querySelector("dl")!;
    expect(header).toHaveTextContent("Subject");
    expect(header).toHaveTextContent("Re: Q4");
    expect(header.querySelector("button")).not.toBeNull();
  });

  it("shows the versions as tabs and one at a time", () => {
    render(
      <DraftCardView
        card={card([], {
          versions: [
            { label: "Short", fields: [field({ text: "Hi." })] },
            { label: "With details", fields: [field({ text: "Hi Marta, the deck is attached." })] },
          ],
        })}
      />,
    );

    expect(screen.getByRole("tablist", { name: "Versions of this draft" })).toBeVisible();
    expect(screen.getByRole("tab", { name: "Short" })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByText("Hi Marta, the deck is attached.")).toBeNull();

    fireEvent.click(screen.getByRole("tab", { name: "With details" }));

    expect(screen.getByText("Hi Marta, the deck is attached.")).toBeVisible();
    expect(screen.queryByText("Hi.")).toBeNull();
  });

  it("follows the tabs pattern: one tab in the order, arrows move and wrap, the panel is named", async () => {
    render(
      <DraftCardView
        card={card([], {
          versions: [
            { label: "Short", fields: [field({ text: "Hi." })] },
            { label: "Long", fields: [field({ text: "Hello there." })] },
          ],
        })}
      />,
    );
    const [short, long] = screen.getAllByRole("tab");
    expect(short).toHaveAttribute("tabindex", "0");
    expect(long).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("tabpanel", { name: "Short" })).toHaveAttribute(
      "id",
      short!.getAttribute("aria-controls"),
    );

    short!.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(long).toHaveAttribute("aria-selected", "true");
    expect(long).toHaveFocus();
    expect(screen.getByRole("tabpanel", { name: "Long" })).toHaveTextContent("Hello there.");

    await userEvent.keyboard("{ArrowRight}");
    expect(short).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{ArrowLeft}");
    expect(long).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{Home}");
    expect(long).toHaveAttribute("aria-selected", "true");
  });

  it("marks several versions of a text that is not a message as options to choose from", () => {
    const { container } = render(
      <DraftCardView
        card={card([], {
          kind: "Social post",
          versions: [
            { label: "Short", fields: [field({ text: "Shipped." })] },
            { label: "Long", fields: [field({ text: "Shipped, with the details." })] },
          ],
        })}
      />,
    );

    expect(container.querySelector(".lucide-list-ordered")).not.toBeNull();
    expect(container.querySelector(".lucide-mail")).toBeNull();
  });

  it("falls back to a numbered tab for an unlabelled version", () => {
    render(
      <DraftCardView
        card={card([], {
          versions: [
            { label: null, fields: [field({ text: "a" })] },
            { label: null, fields: [field({ text: "b" })] },
          ],
        })}
      />,
    );

    expect(screen.getByRole("tab", { name: "2" })).toBeVisible();
  });

  it("names the language of a code part and nothing for prose", () => {
    render(
      <DraftCardView
        card={card([
          field({ text: "a" }),
          field({ text: "b", format: "markdown" }),
          field({ text: "print(1)", format: "python" }),
        ])}
      />,
    );

    expect(screen.getByText("python")).toBeVisible();
    expect(screen.queryByText("text")).toBeNull();
    expect(screen.queryByText("markdown")).toBeNull();
  });

  it("shows markup as typed in a text field", () => {
    const text = "**bold** <b>hi</b>";
    const { container } = render(<DraftCardView card={card([field({ text })])} />);

    expect(screen.getByText(text)).toBeVisible();
    expect(container.querySelector("strong, b")).toBeNull();
  });

  it("shows a placeholder in the red token, brackets kept", () => {
    const { container } = render(
      <DraftCardView card={card([field({ text: "<b>hi</b> [Your Name]" })])} />,
    );

    const mark = screen.getByText("[Your Name]");
    expect(mark.tagName).toBe("MARK");
    expect(mark.className).toContain("--draft-placeholder-ink");
    expect(container.querySelector("b")).toBeNull();
    expect(screen.getByText(/<b>hi<\/b>/)).toBeVisible();
  });

  it("copies the brackets as typed", async () => {
    render(<DraftCardView card={card([field({ text: "Thanks,\n[Your Name]" })])} />);

    await userEvent.click(screen.getByRole("button", { name: "Copy to clipboard" }));
    expect(writeText).toHaveBeenCalledWith("Thanks,\n[Your Name]");
  });

  it("marks nothing in a code field", () => {
    const { container } = render(
      <DraftCardView card={card([field({ text: "items[i]", format: "python" })])} />,
    );

    expect(container.querySelector("mark")).toBeNull();
  });

  it("keeps a field without a placeholder as one text child", () => {
    render(<DraftCardView card={card([field({ text: "Hi Marta," })])} />);

    const paragraph = screen.getByText("Hi Marta,");
    expect(paragraph.childNodes).toHaveLength(1);
    expect(paragraph.querySelector("mark")).toBeNull();
  });

  it("fills its column instead of sizing to its content", () => {
    const { container } = render(<DraftCardView card={card([field({})])} />);
    expect(container.firstElementChild).toHaveClass("w-full", "min-w-0");
  });

  it("wraps a long unbroken string inside the card", () => {
    render(<DraftCardView card={card([field({ text: "x".repeat(2000) })])} />);

    const text = screen.getByText("x".repeat(2000));
    expect(text).toHaveClass("whitespace-pre-wrap", "break-words");
    expect(text.closest("[data-draft-segment]")).toHaveClass("min-w-0");
  });
});

describe("the drafts of a turn", () => {
  const call: ToolCall = {
    id: "tc-1",
    name: "write_draft",
    presentation_kind: "draft",
    status: "completed",
    result: "Drafted Reply.",
    args: { title: "Reply", kind: "email", versions: [{ fields: [{ text: "Hi Marta," }] }] },
  };

  it("draws a card for each completed call", () => {
    render(<TurnDrafts calls={[call]} />);

    expect(screen.getByText("Reply")).toBeVisible();
    expect(screen.getByText("Hi Marta,")).toBeVisible();
  });

  it("draws nothing for a refusal or for no calls", () => {
    const { container } = render(
      <TurnDrafts calls={[{ ...call, result: "Each version needs a label." }]} />,
    );

    expect(container).toBeEmptyDOMElement();
  });
});

describe("a markdown part", () => {
  const md = "# Title\n\n**bold** text";
  const mdCard = (text = md) => card([field({ text, format: "markdown" })]);

  it("reads as rendered first, shows the source on Source and returns on Preview", async () => {
    const { container } = render(<DraftCardView card={mdCard()} />);
    expect(await screen.findByRole("heading", { level: 1, name: "Title" })).toBeVisible();
    expect(container.querySelector("strong")).not.toBeNull();
    expect(screen.queryByText(/\*\*bold\*\*/)).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Source" }));
    expect(container.querySelector("h1, strong")).toBeNull();
    expect(screen.getByText(/# Title/)).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Title" })).toBeVisible();
  });

  it("copies the source in both views, with one copy button in a code fence", async () => {
    render(<DraftCardView card={mdCard("# Title\n\n```\ncode\n```")} />);
    await screen.findByRole("heading", { level: 1 });
    const copy = screen.getAllByRole("button", { name: /^Cop(y to clipboard|ied)/ });
    expect(copy).toHaveLength(1);
    await userEvent.click(copy[0]!);
    expect(writeText).toHaveBeenLastCalledWith("# Title\n\n```\ncode\n```");
    writeText.mockClear();

    await userEvent.click(screen.getByRole("button", { name: "Source" }));
    await userEvent.click(screen.getByRole("button", { name: /^Cop(y to clipboard|ied)/ }));
    expect(writeText).toHaveBeenCalledWith("# Title\n\n```\ncode\n```");
  });

  it("keeps field controls in their own row, outside the draft text", async () => {
    const { container } = render(
      <DraftCardView
        card={card([
          field({ name: "Subject", text: "Hi", format: "markdown" }),
          field({ text: "Body", format: "markdown" }),
        ])}
      />,
    );
    const segments = Array.from(container.querySelectorAll("[data-draft-segment]"));
    for (const button of screen.getAllByRole("button", { name: "Source" })) {
      expect(button.closest("[data-draft-segment]")?.firstElementChild).toContainElement(button);
    }
    expect(segments[0]?.firstElementChild).toContainElement(screen.getByText("Subject"));
    for (const segment of segments) {
      expect(segment.firstElementChild?.nextElementSibling).not.toContainElement(
        segment.querySelector("button"),
      );
    }
  });

  it("loads no image and interprets no raw HTML", async () => {
    const { container } = render(
      <DraftCardView card={mdCard("# Hi\n\n![x](https://tracker.example/p.png) <b>hi</b>")} />,
    );
    await screen.findByRole("heading", { level: 1 });

    expect(container.querySelector("img, b")).toBeNull();
    expect(screen.getByText(/<b>hi<\/b>/)).toBeVisible();
    expect(screen.getByRole("link", { name: /x/ })).toHaveAttribute(
      "href",
      "https://tracker.example/p.png",
    );
  });

  it("offers no switch on a text or a python part", () => {
    render(<DraftCardView card={card([field(), field({ text: "x = 1", format: "python" })])} />);

    expect(screen.queryByRole("button", { name: "Source" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Preview" })).toBeNull();
  });

  it("shows one part's source at a time", async () => {
    render(
      <DraftCardView
        card={card([
          field({ name: "A", text: "# One", format: "markdown" }),
          field({ name: "B", text: "# Two", format: "markdown" }),
        ])}
      />,
    );
    await screen.findByRole("heading", { level: 1, name: "Two" });
    await userEvent.click(screen.getAllByRole("button", { name: "Source" })[0]!);

    expect(screen.getByText("# One")).toBeVisible();
    expect(screen.getByRole("heading", { level: 1, name: "Two" })).toBeVisible();
  });

  it("reads as rendered again when another version is opened", async () => {
    render(
      <DraftCardView
        card={card([], {
          versions: [
            { label: "A", fields: [field({ text: "# One", format: "markdown" })] },
            { label: "B", fields: [field({ text: "# Two", format: "markdown" })] },
          ],
        })}
      />,
    );
    await screen.findByRole("heading", { level: 1, name: "One" });
    await userEvent.click(screen.getByRole("button", { name: "Source" }));
    expect(screen.getByText("# One")).toBeVisible();

    await userEvent.click(screen.getByRole("tab", { name: "B" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Two" })).toBeVisible();
  });
});

const correctDraft = vi.hoisted(() => vi.fn());
vi.mock("@/lib/draft-corrections-api", () => ({ correctDraft }));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

describe("rewriting a part of the draft (#3959)", () => {
  beforeEach(() => {
    correctDraft.mockReset();
    toast.success.mockClear();
    toast.error.mockClear();
  });

  it("offers no edit outside the person's own chat", () => {
    render(<DraftCardView card={card([field()])} />);
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
  });

  it("offers no edit for code", () => {
    render(
      <DraftCardView
        card={card([field({ format: "python", text: "x = 1" })])}
        conversationId="c1"
      />,
    );
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
  });

  it("keeps the person's version, copies it, and says the agent will learn", async () => {
    correctDraft.mockResolvedValue({ lesson_queued: true });
    const user = userEvent.setup();
    render(<DraftCardView card={card([field()])} conversationId="c1" />);

    await user.click(screen.getByRole("button", { name: "Edit" }));
    const box = screen.getByRole("textbox", { name: "Your version" });
    await user.clear(box);
    await user.type(box, "Hi Marta!");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(correctDraft).toHaveBeenCalledWith("c1", "tc-1", {
      version: 0,
      field: 0,
      text: "Hi Marta!",
    });
    expect(await screen.findByText("Hi Marta!")).toBeVisible();
    expect(toast.success).toHaveBeenCalledWith(
      "Saved. The agent will remember how you like these written.",
    );
  });

  it("opens the words for correcting where they are clicked", async () => {
    render(<DraftCardView card={card([field()])} conversationId="c1" />);
    await userEvent.click(screen.getAllByText(/Marta/).at(-1)!);
    expect(screen.getByRole("textbox", { name: "Your version" })).toHaveFocus();
  });

  it("holds the editor while the save is in flight, so nothing typed then is lost", async () => {
    // Codex on #3959: words typed after Save vanished when the editor closed.
    let finish: (value: { lesson_queued: boolean }) => void = () => undefined;
    correctDraft.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    const user = userEvent.setup();
    render(<DraftCardView card={card([field()])} conversationId="c1" />);

    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.getByRole("textbox", { name: "Your version" })).toHaveAttribute("readonly");
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    finish({ lesson_queued: false });
    await waitFor(() => expect(screen.queryByRole("textbox", { name: "Your version" })).toBeNull());
  });

  it("keeps the editor open when the save is refused", async () => {
    correctDraft.mockRejectedValue(new Error("nope"));
    const user = userEvent.setup();
    render(<DraftCardView card={card([field()])} conversationId="c1" />);

    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.type(screen.getByRole("textbox", { name: "Your version" }), " there");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(toast.error).toHaveBeenCalled();
    expect(screen.getByRole("textbox", { name: "Your version" })).toBeVisible();
  });

  it("cancels back to the agent's text", async () => {
    const user = userEvent.setup();
    render(<DraftCardView card={card([field()])} conversationId="c1" />);

    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.getByText("Hi Marta,")).toBeVisible();
    expect(correctDraft).not.toHaveBeenCalled();
  });
});

describe("the draft sheet", () => {
  it("draws a mail with its To line as a header and offers Copy all", () => {
    render(
      <DraftCardView
        card={{
          id: "mail",
          title: "Launch",
          kind: "email",
          versions: [
            {
              label: null,
              fields: [
                { name: "To", format: "text", text: "anna@acme.example" },
                { name: "Body", format: "text", text: "Hi Anna" },
              ],
            },
          ],
        }}
      />,
    );
    expect(document.querySelector("dl")).toHaveTextContent("anna@acme.example");
    expect(screen.getByRole("button", { name: "Copy all" })).toBeInTheDocument();
  });
});
