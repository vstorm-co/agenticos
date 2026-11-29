import { beforeEach, describe, expect, it, vi } from "vitest";

const post = vi.hoisted(() => vi.fn());
const get = vi.hoisted(() => vi.fn());
vi.mock("./api-client", () => ({ apiClient: { post, get } }));

import {
  mcpAppApprovalStatus,
  mcpAppCallTool,
  mcpAppFrameUrl,
  mcpAppReadResource,
} from "./mcp-apps-api";

// A provider's call id can hold characters a path cannot.
const ROOT = "/conversations/c-1/tool-calls/call%2F1%3Fx/app";

describe("mcp-apps-api", () => {
  beforeEach(() => post.mockReset());

  it("asks for the page's signed address and answers with it alone", async () => {
    post.mockResolvedValue({
      url: "https://content.example/mcp-app/token",
      bridge_nonce: "nonce-1",
    });

    await expect(mcpAppFrameUrl("c-1", "m-1", "call/1?x")).resolves.toEqual({
      url: "https://content.example/mcp-app/token",
      bridge_nonce: "nonce-1",
    });
    expect(post).toHaveBeenCalledWith(`${ROOT}?message_id=m-1`);
  });

  it("relays a page's tool call with its name and arguments", async () => {
    const result = { content: [], isError: false };
    post.mockResolvedValue(result);

    await expect(
      mcpAppCallTool("c-1", "m-1", "call/1?x", "get_series", { range: "7d" }),
    ).resolves.toBe(result);
    expect(post).toHaveBeenCalledWith(`${ROOT}/tools-call?message_id=m-1`, {
      name: "get_series",
      arguments: { range: "7d" },
    });
  });

  it("relays a page's resource read by its address", async () => {
    const read = { contents: [] };
    post.mockResolvedValue(read);

    await expect(mcpAppReadResource("c-1", "m-1", "call/1?x", "ui://widget")).resolves.toBe(read);
    expect(post).toHaveBeenCalledWith(
      `${ROOT}/resources-read?message_id=m-1`,
      { uri: "ui://widget" },
      undefined,
    );
  });
  it("cancels resource reads with the frame's signal", async () => {
    const signal = new AbortController().signal;
    post.mockResolvedValue({ contents: [] });
    await mcpAppReadResource("c-1", "m-1", "call/1?x", "ui://widget", signal);
    expect(post).toHaveBeenCalledWith(
      `${ROOT}/resources-read?message_id=m-1`,
      { uri: "ui://widget" },
      { signal },
    );
  });
});

it("pins an approved replay to its stored approval", async () => {
  post.mockResolvedValue({ content: [] });
  await mcpAppCallTool("c-1", "m-1", "call/1?x", "write", { text: "original" }, "approval-1");
  expect(post).toHaveBeenLastCalledWith(`${ROOT}/tools-call?message_id=m-1`, {
    name: "write",
    arguments: { text: "original" },
    approval_id: "approval-1",
  });
});

it("reads only the page request's scoped approval state, with cancellation", async () => {
  get.mockResolvedValue({ status: "pending", can_decide: false });
  const signal = new AbortController().signal;
  await expect(
    mcpAppApprovalStatus("c-1", "m-1", "call/1?x", "approval/1", signal),
  ).resolves.toEqual({
    status: "pending",
    can_decide: false,
  });
  expect(get).toHaveBeenCalledWith(`${ROOT}/approvals/approval%2F1`, {
    params: { message_id: "m-1" },
    signal,
  });
});
