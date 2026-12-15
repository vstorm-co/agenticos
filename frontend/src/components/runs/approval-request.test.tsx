import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";

import messages from "../../../messages/en.json";
import { ApprovalDetails, ToolMark } from "./approval-request";

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn() } }));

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

describe("ApprovalDetails - the evidence, folded", () => {
  it("shows a command as a code block of its own, its lines kept", async () => {
    const command = "pwd && ls -la\npython - <<'PY'\nprint(1)\nPY";
    const { container } = inIntl(
      <ApprovalDetails toolName="execute" args={{ command, timeout: 120 }} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    const block = container.querySelector("pre");
    expect(block).not.toBeNull();
    expect(block!.textContent).toBe(command);
    expect(screen.getByText("120").closest("pre")).toBeNull();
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

  it("shows HTML-looking channel text literally in the formatted details", async () => {
    const { container } = inIntl(
      <ApprovalDetails
        toolName="send_chat_message"
        args={{ text: "**Update**\n\n<div data-message>\nDeployment is cancelled\n</div>" }}
        channelMessage
        folded
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    await screen.findByText("Update", { selector: "strong" });
    expect(container).toHaveTextContent(/<div data-message>\s*Deployment is cancelled\s*<\/div>/);
    expect(container.querySelector("[data-message]")).toBeNull();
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

describe("ApprovalDetails - an agent archive's card", () => {
  const AGENT = "00000000-0000-4000-8000-0000000000a1";

  function card(props: { platformCall?: boolean; folded?: boolean; toolName?: string }) {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={client}>
        <NextIntlClientProvider locale="en" messages={messages}>
          <ApprovalDetails
            toolName={props.toolName ?? "agenticos_archive_agent"}
            args={{ agent_id: AGENT }}
            platformCall={props.platformCall ?? true}
            folded={props.folded}
          />
        </NextIntlClientProvider>
      </QueryClientProvider>,
    );
  }

  it("says what else the archive stops, read live from the agent", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      counts: { routine: 2, eval_suite: 1 },
      items: [],
      others_watches: 0,
      hidden_tasks: 0,
      delegators: [],
      hidden_delegators: 0,
    });

    card({});

    expect(await screen.findByText("Also stops 2 routines and 1 eval suite.")).toBeVisible();
    expect(apiClient.get).toHaveBeenCalledWith(`/agents/${AGENT}/archive-impact`);
  });

  it("warns which agents delegate to the agent being archived", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      counts: {},
      items: [],
      others_watches: 0,
      hidden_tasks: 0,
      delegators: [{ id: "lead", name: "Lead" }],
      hidden_delegators: 0,
    });

    card({});

    expect(await screen.findByRole("link", { name: "Lead" })).toHaveAttribute(
      "href",
      "/agents/lead",
    );
    expect(screen.getByText(/Their runs fail while it is archived/)).toBeVisible();
  });

  it("reads nothing for a decided record, a call the server did not mark, or another tool", () => {
    vi.mocked(apiClient.get).mockClear();

    card({ folded: true }).unmount();
    card({ platformCall: false }).unmount();
    card({ toolName: "agenticos_archive_skill" }).unmount();

    expect(apiClient.get).not.toHaveBeenCalled();
  });
});
