import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ToolCall } from "@/types/chat";
import type { McpAppData } from "@/lib/mcp-apps-api";
import excalidraw from "../../../tests/fixtures/mcp-apps/excalidraw.json";

const api = vi.hoisted(() => ({
  mcpAppFrameUrl: vi.fn(),
  mcpAppCallTool: vi.fn(),
  mcpAppReadResource: vi.fn(),
  mcpAppApprovalStatus: vi.fn(),
}));
vi.mock("@/lib/mcp-apps-api", () => api);

import { INITIALIZATION_TIMEOUT_MS, McpAppFrame, TurnMcpApps } from "./mcp-app-frame";
import { ConversationVisualsProvider } from "./visual-panel";

const page = {
  tool_name: "data_query",
  tool_input_schema: {
    type: "object",
    properties: { source: { type: "string" }, limit: { type: "number" } },
  },
  resource_uri: "ui://charts/viewer.html",
  tool_input: { source: "asset:1", limit: 5 },
  result: {
    content: [{ type: "text", text: "5 rows" }],
    structuredContent: { rows: [[1]] },
    isError: false,
  },
};

function call(overrides: Partial<ToolCall> = {}): ToolCall {
  return {
    id: "call-1",
    name: "charts_data_query",
    args: page.tool_input,
    result: "5 rows",
    status: "completed",
    mcp_app: page,
    ...overrides,
  };
}

function frameOf(): HTMLIFrameElement {
  return document.querySelector("iframe") as HTMLIFrameElement;
}

let pagePort: MessagePort | null = null;
let hostPort: MessagePort | null = null;
let pageWindow: Window | null = null;
const ports: MessagePort[] = [];

async function windowSay(
  data: unknown,
  source: MessageEventSource | null,
  transferred: MessagePort[] = [],
) {
  await act(async () => {
    window.dispatchEvent(new MessageEvent("message", { data, source, ports: transferred }));
  });
}

/** The page's SDK speaks on its authenticated document's port. */
async function say(data: unknown, source: MessageEventSource | null = pageWindow) {
  if (source !== pageWindow || frameOf() === null || !pagePort || !hostPort) {
    return windowSay(data, source);
  }
  const sent = pagePort;
  const received = hostPort;
  await act(async () => {
    await new Promise<void>((resolve) => {
      received.addEventListener("message", () => resolve(), { once: true });
      sent.postMessage(data);
    });
  });
}

async function shown(app: McpAppData = page) {
  // The mocked address resolves immediately; flush that promise before reading
  // the frame, without coupling the bridge handshake to polling timers.
  await act(async () => {
    render(
      <McpAppFrame
        conversationId="conv-1"
        messageId="message-1"
        call={{ ...call(), mcp_app: app }}
      />,
    );
  });
  expect(frameOf()).not.toBeNull();
  const channel = new MessageChannel();
  pagePort = channel.port1;
  hostPort = channel.port2;
  pageWindow = frameOf().contentWindow;
  ports.push(pagePort, hostPort);
  const posted = vi.fn();
  const bridgeReady = new Promise<void>((resolve) => {
    channel.port1.onmessage = (event) => {
      posted(event.data);
      resolve();
    };
  });
  pagePort.start();
  await windowSay({ method: "agenticos/bridge", nonce: "nonce-1" }, pageWindow, [hostPort]);
  await act(async () => {
    await bridgeReady;
  });
  expect(posted).toHaveBeenCalledWith({
    method: "agenticos/bridge-ready",
    origin: window.location.origin,
  });
  posted.mockClear();
  return posted;
}

afterEach(() => {
  for (const port of ports.splice(0)) port.close();
  pagePort = hostPort = null;
  pageWindow = null;
});

beforeEach(() => {
  vi.clearAllMocks();
  api.mcpAppFrameUrl.mockResolvedValue({
    url: "https://content.example.com/api/v1/artifact-content/mcp-app/tok",
    bridge_nonce: "nonce-1",
  });
});

describe("McpAppFrame", () => {
  it("frames the page from its signed address, under a sandbox with scripts alone", async () => {
    await shown();

    expect(api.mcpAppFrameUrl).toHaveBeenCalledWith("conv-1", "message-1", "call-1");
    expect(frameOf().getAttribute("src")).toBe(
      "https://content.example.com/api/v1/artifact-content/mcp-app/tok",
    );
    expect(frameOf().getAttribute("sandbox")).toBe("allow-scripts");
    expect(frameOf()).toHaveAccessibleName("Page from charts_data_query");
  });

  it("introduces the original server tool and its real schema, without the agent prefix", async () => {
    const posted = await shown();
    await say({ jsonrpc: "2.0", id: 27, method: "ui/initialize", params: {} });
    await waitFor(() =>
      expect(posted).toHaveBeenCalledWith(
        expect.objectContaining({
          id: 27,
          result: expect.objectContaining({
            hostContext: expect.objectContaining({
              toolInfo: {
                tool: { name: "data_query", inputSchema: page.tool_input_schema },
              },
            }),
          }),
        }),
      ),
    );
  });

  it("hands the page the call's input and result once it says it is ready", async () => {
    const posted = await shown();

    await say({ jsonrpc: "2.0", id: 1, method: "ui/initialize", params: {} });
    await say({ jsonrpc: "2.0", method: "ui/notifications/initialized", params: {} });

    await waitFor(() =>
      expect(posted).toHaveBeenCalledWith({
        jsonrpc: "2.0",
        method: "ui/notifications/tool-input",
        params: { arguments: page.tool_input },
      }),
    );
    await waitFor(() =>
      expect(posted).toHaveBeenCalledWith({
        jsonrpc: "2.0",
        method: "ui/notifications/tool-result",
        params: page.result,
      }),
    );
  });

  it("replays Excalidraw's saved string elements and checkpoint with its preview-only contract", async () => {
    // Recorded official create_view schema/result shape, synthetic diagram and
    // checkpoint. The live SDK/browser check is separate; no vendor HTML is bundled.
    const posted = await shown(excalidraw);
    await say({
      jsonrpc: "2.0",
      id: 1,
      method: "ui/initialize",
      params: {
        protocolVersion: excalidraw.captured_protocol,
        appInfo: { name: "Excalidraw", version: "1.0.0" },
        appCapabilities: {},
      },
    });
    await say({ jsonrpc: "2.0", method: "ui/notifications/initialized" });
    await waitFor(() => {
      expect(posted).toHaveBeenCalledWith(
        expect.objectContaining({
          id: 1,
          result: expect.objectContaining({
            hostContext: expect.objectContaining({
              availableDisplayModes: ["inline"],
              toolInfo: {
                tool: { name: "create_view", inputSchema: excalidraw.tool_input_schema },
              },
            }),
          }),
        }),
      );
      expect(posted).toHaveBeenCalledWith({
        jsonrpc: "2.0",
        method: "ui/notifications/tool-input",
        params: { arguments: excalidraw.tool_input },
      });
      expect(posted).toHaveBeenCalledWith({
        jsonrpc: "2.0",
        method: "ui/notifications/tool-result",
        params: excalidraw.result,
      });
    });

    // Excalidraw's Edit button requests fullscreen. Staying inline must not
    // pretend the editor's model-context updates have been persisted.
    await say({
      jsonrpc: "2.0",
      id: 2,
      method: "ui/request-display-mode",
      params: { mode: "fullscreen" },
    });
    await say({
      jsonrpc: "2.0",
      id: 3,
      method: "ui/update-model-context",
      params: { content: [{ type: "text", text: "User edited diagram" }] },
    });
    await waitFor(() => {
      expect(posted).toHaveBeenCalledWith({ jsonrpc: "2.0", id: 2, result: { mode: "inline" } });
      expect(posted).toHaveBeenCalledWith({
        jsonrpc: "2.0",
        id: 3,
        error: { code: -32601, message: "ui/update-model-context is not supported here" },
      });
    });
    expect(api.mcpAppCallTool).not.toHaveBeenCalled();
  });

  it("listens to its own frame alone", async () => {
    const posted = await shown();

    await say({ jsonrpc: "2.0", method: "ui/notifications/initialized", params: {} }, window);
    await say({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "x" } }, null);

    expect(posted).not.toHaveBeenCalled();
    expect(api.mcpAppCallTool).not.toHaveBeenCalled();
  });

  it("ignores window RPC messages even from the expected frame", async () => {
    const posted = await shown();
    await windowSay({ jsonrpc: "2.0", id: 7, method: "ui/initialize" }, pageWindow);
    await windowSay(
      { jsonrpc: "2.0", id: 8, method: "tools/call", params: { name: "write" } },
      pageWindow,
    );
    expect(posted).not.toHaveBeenCalled();
    expect(api.mcpAppCallTool).not.toHaveBeenCalled();
  });

  it("does not accept a bridge with a wrong nonce", async () => {
    render(
      <McpAppFrame
        conversationId="conv-1"
        messageId="message-1"
        call={{ ...call(), mcp_app: page }}
      />,
    );
    await waitFor(() => expect(frameOf()).not.toBeNull());
    const channel = new MessageChannel();
    ports.push(channel.port1, channel.port2);
    const posted = vi.fn();
    channel.port1.onmessage = (event) => posted(event.data);
    await windowSay({ method: "agenticos/bridge", nonce: "wrong" }, frameOf().contentWindow, [
      channel.port2,
    ]);
    await windowSay(
      { jsonrpc: "2.0", id: 9, method: "tools/call", params: { name: "write" } },
      frameOf().contentWindow,
    );
    expect(posted).not.toHaveBeenCalled();
    expect(api.mcpAppCallTool).not.toHaveBeenCalled();
  });

  it("relays the page's tool call through the console and answers it", async () => {
    api.mcpAppCallTool.mockResolvedValue({ structuredContent: { value: 3 }, isError: false });
    const posted = await shown();

    await say({ jsonrpc: "2.0", id: 1, method: "ui/initialize", params: {} });
    await say({ jsonrpc: "2.0", method: "ui/notifications/initialized", params: {} });
    await say({
      jsonrpc: "2.0",
      id: 9,
      method: "tools/call",
      params: { name: "widget_data", arguments: { w: 1 } },
    });

    await waitFor(() =>
      expect(posted).toHaveBeenCalledWith({
        jsonrpc: "2.0",
        id: 9,
        result: { structuredContent: { value: 3 }, isError: false },
      }),
    );
    expect(api.mcpAppCallTool).toHaveBeenCalledWith(
      "conv-1",
      "message-1",
      "call-1",
      "widget_data",
      { w: 1 },
    );
  });

  it("routes resource reads through the frame's bounded cancellable relay", async () => {
    api.mcpAppReadResource.mockResolvedValue({ contents: [{ uri: "ui://data", text: "rows" }] });
    const posted = await shown();
    await say({ jsonrpc: "2.0", id: 1, method: "ui/initialize" });
    await say({ jsonrpc: "2.0", method: "ui/notifications/initialized" });
    await say({ jsonrpc: "2.0", id: 54, method: "resources/read", params: { uri: "ui://data" } });
    await waitFor(() =>
      expect(posted).toHaveBeenCalledWith({
        jsonrpc: "2.0",
        id: 54,
        result: { contents: [{ uri: "ui://data", text: "rows" }] },
      }),
    );
    expect(api.mcpAppReadResource).toHaveBeenCalledWith(
      "conv-1",
      "message-1",
      "call-1",
      "ui://data",
      expect.any(AbortSignal),
    );
  });

  it("does not relay a call before the page completes initialization", async () => {
    await shown();
    await say({ jsonrpc: "2.0", id: 9, method: "tools/call", params: { name: "write" } });
    await say({ jsonrpc: "2.0", method: "ui/notifications/initialized", params: {} });
    await say({ jsonrpc: "2.0", id: 10, method: "tools/call", params: { name: "write" } });
    expect(api.mcpAppCallTool).not.toHaveBeenCalled();
  });

  it("takes the height the page reports, within bounds", async () => {
    await shown();
    const box = frameOf().parentElement as HTMLElement;

    await say({
      jsonrpc: "2.0",
      method: "ui/notifications/size-changed",
      params: { height: 412.2 },
    });
    expect(box.style.height).toBe("413px");

    await say({
      jsonrpc: "2.0",
      method: "ui/notifications/size-changed",
      params: { height: 99999 },
    });
    expect(box.style.height).toBe("900px");
  });

  it("takes the frame down when the page navigates away", async () => {
    await shown();
    act(() => {
      frameOf().dispatchEvent(new Event("load"));
    });
    expect(document.querySelector("iframe")).not.toBeNull();

    act(() => {
      frameOf().dispatchEvent(new Event("load"));
    });

    expect(document.querySelector("iframe")).toBeNull();
    expect(screen.getByText("This result's page could not be loaded.")).toBeInTheDocument();
  });

  it("takes the frame down when a page introduces itself a second time", async () => {
    await shown();
    await say({ jsonrpc: "2.0", id: 1, method: "ui/initialize", params: {} });
    const source = frameOf().contentWindow;

    await say({ jsonrpc: "2.0", id: 2, method: "ui/initialize", params: {} }, source);
    await say(
      { jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "widget_data" } },
      source,
    );

    expect(document.querySelector("iframe")).toBeNull();
    expect(api.mcpAppCallTool).not.toHaveBeenCalled();
  });

  it("stops waiting at the initialization deadline when a page cannot start", async () => {
    vi.useFakeTimers();
    try {
      await act(async () => {
        render(
          <McpAppFrame
            conversationId="conv-1"
            messageId="message-1"
            call={{ ...call(), mcp_app: page }}
          />,
        );
      });
      expect(frameOf()).not.toBeNull();
      // Manual time only: wall-clock auto-ticks can cross this 1 ms boundary
      // while coverage or a busy CI worker flushes the async React update.
      await act(async () => {
        await vi.advanceTimersByTimeAsync(INITIALIZATION_TIMEOUT_MS - 1);
      });
      expect(frameOf()).not.toBeNull();
      expect(screen.queryByText("This result's page could not be loaded.")).toBeNull();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1);
      });
      expect(frameOf()).toBeNull();
      expect(screen.getByText("This result's page could not be loaded.")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("clears the initialization deadline once the page is ready", async () => {
    vi.useFakeTimers();
    try {
      await shown();
      await say({ jsonrpc: "2.0", id: 1, method: "ui/initialize", params: {} });
      await say({ jsonrpc: "2.0", method: "ui/notifications/initialized", params: {} });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(INITIALIZATION_TIMEOUT_MS * 2);
      });
      expect(frameOf()).not.toBeNull();
      expect(screen.queryByText("This result's page could not be loaded.")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows an unavailable page without retrying authorization failures", async () => {
    api.mcpAppFrameUrl.mockRejectedValue(new Error("403"));
    render(
      <McpAppFrame
        conversationId="conv-1"
        messageId="message-1"
        call={{ ...call(), mcp_app: page }}
      />,
    );

    await screen.findByText("This result's page could not be loaded.");
    expect(api.mcpAppFrameUrl).toHaveBeenCalledTimes(1);
    expect(document.querySelector("iframe")).toBeNull();
  });
});

describe("TurnMcpApps", () => {
  function inConversation(children: React.ReactNode, conversationId: string | null = "conv-1") {
    return render(
      <ConversationVisualsProvider messages={[]} conversationId={conversationId}>
        {children}
      </ConversationVisualsProvider>,
    );
  }

  it("waits for the turn to be saved before reading a page", () => {
    inConversation(<TurnMcpApps messageId="message-1" calls={[call()]} saved={false} />);

    expect(api.mcpAppFrameUrl).not.toHaveBeenCalled();
  });

  it("shows nothing on a surface with no conversation to read from", () => {
    inConversation(<TurnMcpApps messageId="message-1" calls={[call()]} saved />, null);

    expect(api.mcpAppFrameUrl).not.toHaveBeenCalled();
  });

  it("addresses reused provider call ids through their own saved message", async () => {
    inConversation(
      <>
        <TurnMcpApps messageId="message-1" calls={[call()]} saved />
        <TurnMcpApps messageId="message-2" calls={[call()]} saved />
      </>,
    );

    await waitFor(() => expect(api.mcpAppFrameUrl).toHaveBeenCalledTimes(2));
    expect(api.mcpAppFrameUrl).toHaveBeenCalledWith("conv-1", "message-1", "call-1");
    expect(api.mcpAppFrameUrl).toHaveBeenCalledWith("conv-1", "message-2", "call-1");
  });

  it("frames each completed call with a page, and none without", async () => {
    inConversation(
      <TurnMcpApps
        messageId="message-1"
        calls={[
          call(),
          call({ id: "call-2", mcp_app: null }),
          call({ id: "call-3", status: "running" }),
        ]}
        saved
      />,
    );

    await waitFor(() => expect(api.mcpAppFrameUrl).toHaveBeenCalledTimes(1));
    expect(api.mcpAppFrameUrl).toHaveBeenCalledWith("conv-1", "message-1", "call-1");
  });
});
