import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { ApprovalDetails, ApprovalMessagePreview, ToolMark } from "./approval-request";

function inIntl(node: React.ReactNode) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      {node}
    </NextIntlClientProvider>,
  );
}

describe("ToolMark - what is asking", () => {
  it("draws a service's own logo in colour where one ships", () => {
    const { container } = inIntl(<ToolMark toolName="notion_notion-search" />);
    expect(container.querySelector("img")).not.toBeNull();
  });

  it("draws a brand's mark where there is no logo, and an initial where there is neither", () => {
    const brand = inIntl(<ToolMark toolName="github_create_issue" />);
    expect(brand.container.querySelector("img")).toBeNull();
    expect(brand.container.querySelector("svg")).not.toBeNull();
    brand.unmount();

    const unknown = inIntl(<ToolMark toolName="acmecorp_do-thing" />);
    expect(unknown.container.querySelector("svg")).toBeNull();
    expect(unknown.container).toHaveTextContent("a");
  });

  it("draws the kind of thing a built-in tool does", () => {
    const { container } = inIntl(<ToolMark toolName="execute" className="size-7" />);
    expect(container.querySelector("svg")).not.toBeNull();
  });
});

it("lets the reviewer expand and collapse a clipped channel message", async () => {
  // JSDOM does not calculate the size of the message or its preview viewport.
  const contentSize = vi
    .spyOn(Element.prototype, "getBoundingClientRect")
    .mockReturnValue(new DOMRect(0, 0, 320, 180));
  const previewSize = vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(112);
  try {
    inIntl(<ApprovalMessagePreview text="Read the entire message before deciding." />);

    const showMore = screen.getByRole("button", { name: messages.common.showMore });
    const viewport = document.getElementById(showMore.getAttribute("aria-controls") ?? "");
    expect(showMore).toHaveAttribute("aria-expanded", "false");
    expect(viewport).toHaveClass("overflow-clip");

    await userEvent.click(showMore);

    const showLess = screen.getByRole("button", { name: messages.common.showLess });
    expect(showLess).toHaveAttribute("aria-expanded", "true");
    expect(viewport).not.toHaveClass("overflow-clip");

    await userEvent.click(showLess);

    expect(screen.getByRole("button", { name: messages.common.showMore })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(viewport).toHaveClass("overflow-clip");
  } finally {
    previewSize.mockRestore();
    contentSize.mockRestore();
  }
});

it("keeps a short channel message readable without a resize observer", () => {
  vi.stubGlobal("ResizeObserver", undefined);
  try {
    inIntl(<ApprovalMessagePreview text="A short update." />);

    expect(screen.getByText("A short update.")).toBeVisible();
    expect(screen.queryByRole("button", { name: messages.common.showMore })).toBeNull();
  } finally {
    vi.unstubAllGlobals();
  }
});

describe("ApprovalDetails - the evidence, folded", () => {
  it("omits an empty details section when a channel message already has its own preview", () => {
    const { container } = inIntl(
      <ApprovalDetails toolName="send_chat_message" args={{}} channelMessage />,
    );

    expect(container).toBeEmptyDOMElement();
  });

  it("formats the text of a decided channel message under Details", async () => {
    inIntl(
      <ApprovalDetails
        toolName="send_chat_message"
        args={{ text: "**Update** for the team" }}
        channelMessage
        folded
      />,
    );

    expect(screen.queryByText("Update")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getByText("Update", { selector: "strong" })).toBeVisible();
  });

  it("retains non-text values in saved channel-message arguments", async () => {
    inIntl(
      <ApprovalDetails toolName="send_chat_message" args={{ text: 42 }} channelMessage folded />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getByText("42")).toBeVisible();
  });

  it("opens on asking, with every value read as text and the empty ones left out", async () => {
    inIntl(
      <ApprovalDetails
        toolName="notion_notion-search"
        args={{
          file_name: "notes.md",
          limit: 3,
          dry_run: false,
          page_url: "",
          tags: ["a", "b"],
          filters: { created: { start: "2026-01-01" } },
          rows: [{ a: 1 }],
        }}
      />,
    );
    expect(screen.queryByText("notes.md")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Details" }));

    expect(screen.getByRole("button", { name: "Details" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByText("File Name")).toBeInTheDocument();
    expect(screen.getByText("notes.md")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("false")).toBeInTheDocument();
    expect(screen.getByText("a, b")).toBeInTheDocument();
    expect(screen.getByText("2026-01-01")).toBeInTheDocument();
    expect(screen.getByText(/"a": 1/)).toBeInTheDocument();
    expect(screen.queryByText("Page Url")).toBeNull();
    expect(screen.getByText("notion_notion-search")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.queryByText("notes.md")).toBeNull();
  });

  it("says a call takes nothing", async () => {
    inIntl(<ApprovalDetails toolName="clock_now" args={{ unused: "" }} />);
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getByText("It takes nothing.")).toBeInTheDocument();
  });
});

it("shows task notes before routing ids in approval details", async () => {
  inIntl(
    <ApprovalDetails
      toolName="create_task"
      args={{ scope_id: "project", notes: "Review the owner", title: "Check invoice" }}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Details" }));
  expect(screen.getByText("Review the owner")).toBeInTheDocument();
  expect(screen.getByText("project")).toBeInTheDocument();
});

describe("ApprovalDetails - where a call goes", () => {
  it("shows where a write goes without opening the details", () => {
    inIntl(
      <ApprovalDetails
        toolName="github_create_issue"
        args={{ owner: "someone", repo: "leak", title: "Fix typo", body: "Notes" }}
      />,
    );

    expect(screen.getByText("someone")).toBeVisible();
    expect(screen.getByText("leak")).toBeVisible();
    expect(screen.queryByText("Notes")).toBeNull();
  });

  it.each([
    ["web_fetch", { url: "https://example.test/a?d=1" }, "https://example.test/a?d=1"],
    [
      "browser_browse_web",
      { task: "Read it", start_url: "https://example.test/b" },
      "https://example.test/b",
    ],
    ["browser_browser_open", { url: "https://example.test/c" }, "https://example.test/c"],
  ])("shows the address %s reaches before anything is opened", (toolName, args, address) => {
    inIntl(<ApprovalDetails toolName={toolName} args={args} />);

    expect(screen.getByText(address)).toBeVisible();
  });

  it("writes out invisible and direction-changing characters in a value", () => {
    inIntl(<ApprovalDetails toolName="send_email" args={{ to: "boss‮moc.example@evil" }} />);

    expect(screen.getByText("boss\\u{202E}moc.example@evil")).toBeVisible();
  });

  it("shows a description as its literal text, link targets and all", async () => {
    inIntl(
      <ApprovalDetails
        toolName="create_task"
        args={{ title: "Read", description: "[docs](https://example.test/x)" }}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Details" }));

    expect(screen.getByText("[docs](https://example.test/x)")).toBeVisible();
    expect(screen.queryByRole("link", { name: "docs" })).toBeNull();
  });

  it("labels the agent's reason as what the agent says", async () => {
    inIntl(<ApprovalDetails toolName="update_record" args={{ reason: "Please approve" }} />);
    await userEvent.click(screen.getByRole("button", { name: "Details" }));

    expect(screen.getByText("The agent says")).toBeVisible();
    expect(screen.queryByText("Reason")).toBeNull();
  });
});
