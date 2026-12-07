import type { Agent } from "@/types/agents";
import type { ChartSpec, ChatMessage, MessagePart, ToolCall } from "@/types/chat";

const date = new Date("2026-10-19T10:15:00Z");
export const auditAgent: Agent = {
  id: "11111111-1111-4111-8111-111111111111",
  slug: "agenticos",
  name: "AgenticOS",
  status: "published",
  visibility: "private",
  description: null,
  owner_user_id: null,
  current_version_id: "audit-version",
  can_run: true,
};
export const auditRoutine = {
  id: "55555555-5555-4555-8555-555555555555",
  agentId: auditAgent.id,
};

export function auditCall(
  name: string,
  args: ToolCall["args"],
  result?: unknown,
  status: ToolCall["status"] = "completed",
): ToolCall {
  return { id: name, name, args, result, status };
}

const markdown = [
  "## Shift handoff",
  "",
  "Three customer requests need a next owner. Read the [handoff guide](https://example.com/handoff) before the morning review.",
  "",
  "> Confirm each owner in the shared queue.",
  "",
  "- **Support** has two open items.",
  "- **Operations** has one open item.",
  "",
  "| Team | Open | Next action |",
  "| --- | ---: | --- |",
  "| Support | 2 | Confirm the owner and send the handoff |",
  "| Operations | 1 | Check the deployment notes |",
  "",
  "Use `region` for the queue filter.",
  "",
  "```python",
  "def handoff_summary(open_support_requests: int, open_operations_requests: int) -> int:",
  "    return open_support_requests + open_operations_requests",
  "```",
].join("\n");

function reply(id: string, content: string, toolCalls?: ToolCall[]): ChatMessage {
  return { id, role: "assistant", timestamp: date, content, toolCalls };
}

function resultWithParts(id: string, content: string, ...calls: ToolCall[]): ChatMessage {
  const toolParts: MessagePart[] = calls.map((toolCall) => ({
    id: toolCall.id,
    type: "tool",
    toolCall,
  }));
  return {
    ...reply(id, content),
    parts: [...toolParts, { id: `${id}-answer`, type: "text", content }],
  };
}

const chart = {
  kind: "chart",
  chart_type: "bar",
  title: "Open requests by team",
  x_key: "team",
  series: [{ key: "open", label: "Open requests" }],
  data: [
    { team: "Support", open: 2 },
    { team: "Operations", open: 1 },
  ],
  style: { y_label: "Open requests" },
} satisfies ChartSpec;

export const invalidChartMessage = resultWithParts(
  "invalid-chart",
  "The queue still has three open items.",
  auditCall("create_chart", {}, { ...chart, series: null }),
);

export const auditMessages: Record<string, ChatMessage> = {
  request: {
    id: "request",
    role: "user",
    timestamp: date,
    content: "Can you turn this handoff into a checklist for the morning review?",
  },
  attachments: {
    id: "attachments",
    role: "user",
    timestamp: date,
    content: "Use the screenshot and the shift notes.",
    files: [
      {
        id: "audit-image",
        filename: "shift-preview.png",
        mime_type: "image/png",
        file_type: "image",
      },
      {
        id: "audit-text",
        filename: "handoff-and-escalation-notes.pdf",
        mime_type: "application/pdf",
        file_type: "pdf",
      },
    ],
  },
  answer: reply("answer", markdown),
  sources: resultWithParts(
    "sources",
    "The [handoff guide](https://example.com/handoff) recommends recording the owner before opening a new request.",
    auditCall(
      "web_search",
      { query: "support handoff checklist" },
      JSON.stringify({
        kind: "web_search",
        query: "support handoff checklist",
        results: [
          {
            title: "Shift handoff guide",
            url: "https://example.com/handoff",
            content: "Record the owner before opening a new request.",
          },
          {
            title: "On-call checklist",
            url: "https://example.org/on-call",
            content: "Check for unresolved work before handing off.",
          },
        ],
      }),
    ),
  ),
  progress: {
    ...reply("progress", "I’m checking the source and preparing the handoff."),
    isStreaming: true,
    parts: [
      { id: "reason", type: "thinking", content: "Check the date and source first." },
      {
        id: "read",
        type: "tool",
        toolCall: auditCall(
          "web_fetch",
          { url: "https://example.com/handoff" },
          undefined,
          "running",
        ),
      },
      { id: "text", type: "text", content: "I’m checking the source and preparing the handoff." },
    ],
  },
  failed: { ...reply("failed", ""), runFailed: true, runError: "The connected service timed out." },
  "answered-question": {
    ...reply("answered-question", "I’ll send the draft to Support."),
    parts: [
      {
        id: "where",
        type: "ask_user",
        question: "Which queue should get the update?",
        answer: "Support",
      },
      { id: "continue", type: "text", content: "I’ll prepare the draft for Support." },
    ],
  },
  workflow: {
    ...reply("workflow", "The handoff workflow finished."),
    parts: [
      {
        id: "workflow-done",
        type: "workflow_run",
        workflowRun: {
          workflowId: "11111111-1111-4111-8111-111111111111",
          runId: null,
          workflowName: "Customer handoff and weekly follow-up",
          status: "succeeded",
          error: null,
        },
      },
    ],
  },
  image: reply("image", "Here’s a preview image for the handoff.", [
    auditCall(
      "generate_image",
      { prompt: "An illustration for a shift handoff" },
      {
        kind: "generated_image",
        filename: "chat-audit-image.png",
        prompt: "Shift handoff illustration",
      },
    ),
  ]),
  audio: resultWithParts(
    "audio",
    "I recorded the handoff summary.",
    auditCall(
      "generate_speech",
      {},
      {
        kind: "generated_speech",
        filename: "chat-audit-speech.wav",
        voice: "Morgan",
      },
    ),
  ),
  video: resultWithParts(
    "video",
    "I prepared a short demo.",
    auditCall(
      "generate_video",
      {},
      {
        kind: "generated_video",
        filename: "chat-audit-video.mp4",
        prompt: "Morning handoff demo",
      },
    ),
  ),
  screenshot: resultWithParts(
    "screenshot",
    "This is the saved workspace view.",
    auditCall(
      "computer_save_screenshot",
      {},
      {
        kind: "desktop_screenshot",
        filename: "chat-audit-image.png",
        caption: "Handoff workspace",
      },
    ),
  ),
  chart: resultWithParts(
    "chart",
    "The queue has three items left.",
    auditCall("create_chart", {}, chart),
  ),
  browser: resultWithParts(
    "browser",
    "I found the handoff guide.",
    auditCall(
      "browser_open",
      { url: "https://example.com/handoff" },
      "PAGE: Shift handoff guide - https://example.com/handoff",
    ),
  ),
  draft: resultWithParts("draft", "I prepared the announcement.", {
    ...auditCall(
      "write_draft",
      {
        kind: "email",
        title: "Support handoff",
        versions: [
          {
            fields: [
              { name: "Subject", text: "Morning handoff", format: "text" },
              {
                name: "Body",
                text: "Please confirm ownership of the two remaining support items.",
                format: "text",
              },
            ],
          },
        ],
      },
      "Drafted Support handoff",
    ),
    presentation_kind: "draft",
  }),
  artifact: reply("artifact", "I prepared a dashboard you can open from chat.", [
    auditCall(
      "publish_artifact",
      {},
      JSON.stringify({
        kind: "artifact",
        artifact_id: "22222222-2222-4222-8222-222222222222",
        version_id: "33333333-3333-4333-8333-333333333333",
        version: 1,
        title: "Shift handoff dashboard",
      }),
    ),
  ]),
  visual: resultWithParts(
    "visual",
    "The handoff has two steps.",
    auditCall(
      "draw",
      {
        kind: "svg",
        title: "Handoff flow",
        content:
          '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 160"><rect width="360" height="160" fill="#22212a"/><text x="24" y="61" fill="white" font-size="18">1. Assign an owner</text><text x="24" y="107" fill="#c6b6ff" font-size="18">2. Confirm in Support</text></svg>',
      },
      "Drew Handoff flow",
    ),
  ),
  coding: resultWithParts(
    "coding",
    "The coding task produced an update.",
    auditCall(
      "run_coding_agent",
      { task: "Improve the handoff guide" },
      {
        kind: "coding_agent",
        harness: "codex",
        access: "edit",
        outcome: "completed",
        answer: "Updated the ownership checklist and checked the guide.",
        files_changed: ["docs/shift-handoff.md"],
        steps: [{ kind: "edit", title: "Update ownership checklist" }],
      },
    ),
  ),
  "mcp-app": {
    ...resultWithParts("mcp-app", "I opened the linked queue.", {
      ...auditCall("queue_show_board", {}, "There are two items ready to review."),
      mcp_app: {
        tool_name: "show_board",
        tool_input_schema: { type: "object" },
        resource_uri: "ui://queue/board",
        tool_input: {},
        result: { content: [{ type: "text", text: "Queue loaded" }] },
      },
    }),
    conversationId: "44444444-4444-4444-8444-444444444444",
  },
};

export const auditTools = {
  source: auditCall(
    "web_fetch",
    { url: "https://example.com/handoff" },
    "Shift handoff guide. Review it before 09:00.",
  ),
  context: auditCall(
    "list_context",
    {},
    { files: [{ name: "Escalation process", scope: "organization" }] },
  ),
  knowledge: auditCall(
    "search_documents",
    { query: "handoff" },
    { hits: [{ title: "Shift handoff", score: 0.94 }] },
  ),
  file: auditCall(
    "read_file",
    { path: "work/reports/team-customer-handoff-and-escalation.md" },
    "# Handoff\nThe queue has three items.",
  ),
  python: auditCall(
    "run_python",
    { code: "count = sum([2, 1])\nprint(f'Open requests: {count}')\ncount" },
    "stdout:\nOpen requests: 3\n\nresult: 3",
  ),
  memory: auditCall(
    "remember",
    { text: "Use the local timezone for shift handoffs." },
    "Preference recorded.",
  ),
  plan: auditCall(
    "write_plan",
    { tasks: [{ description: "Verify the handoff owner", status: "completed" }] },
    "Updated the checklist.",
  ),
  platform: auditCall(
    "agenticos_list_routines",
    { agent_id: "shift-handoff" },
    { items: [{ name: "Morning handoff", is_active: true }] },
  ),
  mcp: auditCall(
    "queue_get_ticket",
    { id: "handoff-42" },
    "The ticket is open. Owner: Support. Next action: confirm the escalation contact.",
  ),
  approval: auditCall(
    "queue_send_message",
    { channel: "support", text: "The handoff is ready." },
    undefined,
    "awaiting_approval",
  ),
  question: auditCall(
    "ask_user_question",
    { question: "Where should this land?" },
    undefined,
    "awaiting_answer",
  ),
  error: auditCall(
    "queue_get_ticket",
    { id: "missing" },
    "MCP error -32001: This ticket is no longer available.",
    "error",
  ),
};
