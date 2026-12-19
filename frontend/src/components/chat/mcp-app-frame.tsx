"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { LinkRequestDialog } from "@/components/artifacts/artifact-frame";
import { PreviewSkeleton } from "@/components/ui/preview-skeleton";
import { useMcpAppRelay } from "@/hooks/use-mcp-app-relay";
import { useDecideApproval } from "@/hooks/use-runs";
import { ToolApprovalDialog } from "./tool-approval-dialog";
import type { ActionRequest } from "@/types/chat";
import { useAskingGate } from "@/hooks/use-artifact-actions";
import { answer, asMessage, hostContext, type HostContext } from "@/lib/mcp-app-host";
import { mcpAppFrameUrl, type McpAppAddress, type McpAppData } from "@/lib/mcp-apps-api";
import { mcpCall, toolStep, type McpServerRef } from "@/lib/tool-steps";
import { cn } from "@/lib/utils";
import type { ToolCall } from "@/types/chat";
import { getResolvedTheme, useThemeStore } from "@/stores/theme-store";
import { useConversationOnScreen } from "./visual-panel";

/**
 * An artifact's sandbox without its native dialogs: the page is a third party's,
 * and a `prompt()` from it would be labelled with this deployment's content
 * origin. Links already go through the host.
 */
const MCP_APP_SANDBOX = "allow-scripts";

/** Where a page starts before it reports its own height. */
const INITIAL_HEIGHT = 320;
/** The tallest a page stands under the message; past this it scrolls inside its frame. */
const MAX_HEIGHT = 900;
const MIN_HEIGHT = 80;
/** A page that cannot initialize must stop waiting, including blocked external dependencies. */
export const INITIALIZATION_TIMEOUT_MS = 30_000;
type AppToolCall = ToolCall & { mcp_app: McpAppData };

/**
 * One MCP Apps page under the message whose tool call it belongs to (#3450).
 *
 * The page is the server's own HTML, served from a signed content address under
 * the app sandbox: an opaque origin, with external resources denied unless the
 * connection approves their exact server-requested origins. It talks over
 * a nonce-authenticated, document-bound port. Window messages only bootstrap that
 * port, so navigation cannot inherit the page's relay authority. Its tool calls and
 * resource reads go to the backend, which relays them with the connection's
 * credential; a link it asks to open is put to the person first.
 */
export function McpAppFrame({
  conversationId,
  messageId,
  call,
  mcpServers = [],
}: {
  conversationId: string;
  messageId: string;
  call: AppToolCall;
  mcpServers?: readonly McpServerRef[];
}) {
  const t = useTranslations("chat.mcpApp");
  const toolText = useTranslations("chat.tools");
  const locale = useLocale();
  const theme = getResolvedTheme(useThemeStore((state) => state.theme));
  const frame = useRef<HTMLIFrameElement>(null);
  const [address, setAddress] = useState<McpAppAddress | null>(null);
  const [failed, setFailed] = useState(false);
  const [height, setHeight] = useState(INITIAL_HEIGHT);
  const [shown, setShown] = useState(false);
  const [link, setLink] = useState<string | null>(null);
  const asking = useAskingGate();
  const app = call.mcp_app;
  const named = mcpCall(call.name, mcpServers);
  const step = toolStep(named ? call.name : app.tool_name, call.args, true, toolText, mcpServers);
  const title = t("title", { tool: step.label });
  const relay = useMcpAppRelay(conversationId, messageId, call.id);
  // The page answered once. A frame that loads again, or a page that introduces
  // itself again, has navigated away from the server's page: whatever runs there
  // now is not the page this host relays for, so the frame is taken down.
  const loads = useRef(0);
  const introduced = useRef(false);
  const initialized = useRef(false);
  const bridge = useRef<MessagePort | null>(null);
  const gone = useRef(false);
  const cancelRelay = relay.cancel;
  const leave = useCallback(() => {
    gone.current = true;
    bridge.current?.close();
    bridge.current = null;
    cancelRelay();
    setFailed(true);
  }, [cancelRelay]);

  useEffect(() => {
    let current = true;
    mcpAppFrameUrl(conversationId, messageId, call.id).then(
      (address) => current && !gone.current && setAddress(address),
      () => current && leave(),
    );
    return () => {
      current = false;
    };
  }, [conversationId, messageId, call.id, leave]);

  const context: HostContext = useMemo(
    () => ({ theme, locale, toolName: app.tool_name, toolInputSchema: app.tool_input_schema }),
    [theme, locale, app.tool_name, app.tool_input_schema],
  );
  // Read by the listener, which is set up once per page.
  const latest = useRef({
    context,
    app,
    callTool: relay.callTool,
    readResource: relay.readResource,
  });
  useEffect(() => {
    latest.current = { context, app, callTool: relay.callTool, readResource: relay.readResource };
  });

  // The page transfers its port once. Install before iframe scripts can run,
  // including a cached response that can beat a passive effect.
  useLayoutEffect(() => {
    if (address === null) return;
    let channel: MessagePort | null = null;
    const post = (message: unknown) => channel?.postMessage(message);
    const receive = (event: MessageEvent) => {
      if (gone.current) return;
      const message = asMessage(event.data);
      if (message === null) return;
      const { method, id, params = {} } = message;
      if (method === "ui/initialize") {
        if (introduced.current) {
          leave();
          return;
        }
        if (id === undefined) return;
        introduced.current = true;
      }
      if (method === "ui/notifications/initialized") {
        if (!introduced.current || initialized.current) return;
        initialized.current = true;
        const data = latest.current.app;
        setShown(true);
        post({
          jsonrpc: "2.0",
          method: "ui/notifications/tool-input",
          params: { arguments: data.tool_input },
        });
        post({ jsonrpc: "2.0", method: "ui/notifications/tool-result", params: data.result });
      } else if (method === "ui/notifications/size-changed") {
        if (typeof params.height === "number" && Number.isFinite(params.height)) {
          setHeight(Math.min(MAX_HEIGHT, Math.max(MIN_HEIGHT, Math.ceil(params.height))));
        }
      } else if (method !== undefined && id !== undefined) {
        if (!initialized.current && method !== "ui/initialize" && method !== "ping") {
          // i18n-exempt: protocol error sent to the third-party page
          post({
            jsonrpc: "2.0",
            id,
            error: { code: -32000, message: "The page must initialize first" },
          });
          return;
        }
        void answer({ ...message, id, method }, latest.current.context, {
          callTool: (name, args) => latest.current.callTool(name, args),
          readResource: (uri) => latest.current.readResource(uri),
          openLink: (href) => {
            // Dropped while the console is already asking about something else.
            if (asking.take("link")) setLink(href);
          },
        }).then((reply) => {
          if (!gone.current) post(reply);
        });
      }
    };
    const bootstrap = (event: MessageEvent) => {
      if (gone.current || channel !== null) return;
      if (frame.current === null || event.source !== frame.current.contentWindow) return;
      const data: unknown = event.data;
      if (
        typeof data !== "object" ||
        data === null ||
        !("method" in data) ||
        data.method !== "agenticos/bridge" ||
        !("nonce" in data) ||
        data.nonce !== address.bridge_nonce ||
        event.ports.length !== 1
      )
        return;
      channel = event.ports[0]!;
      bridge.current = channel;
      channel.onmessage = receive;
      channel.start();
      channel.postMessage({ method: "agenticos/bridge-ready", origin: window.location.origin });
    };
    window.addEventListener("message", bootstrap);
    return () => {
      window.removeEventListener("message", bootstrap);
      bridge.current = null;
      if (channel) {
        channel.onmessage = null;
        channel.close();
      }
    };
  }, [address, conversationId, messageId, call.id, asking, leave]);

  useEffect(() => {
    if (shown || failed) return;
    const deadline = setTimeout(leave, INITIALIZATION_TIMEOUT_MS);
    return () => clearTimeout(deadline);
  }, [shown, failed, leave]);

  useEffect(() => {
    if (!shown) return;
    bridge.current?.postMessage({
      jsonrpc: "2.0",
      method: "ui/notifications/host-context-changed",
      params: hostContext(context),
    });
  }, [shown, context]);

  if (failed) {
    return <p className="text-muted-foreground text-xs">{t("unavailable")}</p>;
  }
  return (
    <div className="space-y-2">
      <p data-tour="chat-mcp-app" className="text-muted-foreground text-xs">
        {title}
      </p>
      {relay.pending.map((request) => (
        <McpAppApproval key={request.id} request={request} />
      ))}
      <div className="relative w-full overflow-hidden rounded-md border" style={{ height }}>
        {address !== null && (
          <iframe
            ref={frame}
            src={address.url}
            onLoad={() => {
              loads.current += 1;
              if (loads.current > 1) leave();
            }}
            title={title}
            sandbox={MCP_APP_SANDBOX}
            referrerPolicy="no-referrer"
            style={{ colorScheme: theme }}
            className={cn(
              "block h-full w-full border-0 transition-opacity duration-300 motion-reduce:transition-none",
              shown ? "opacity-100" : "opacity-0",
            )}
          />
        )}
        {!shown && <PreviewSkeleton />}
      </div>
      <LinkRequestDialog
        pending={link}
        onDone={() => {
          asking.release("link");
          setLink(null);
        }}
      />
    </div>
  );
}

/** A turn's MCP Apps pages, each under the answer, once the turn is saved to read them from. */
export function TurnMcpApps({
  calls,
  saved,
  messageId,
  mcpServers = [],
}: {
  calls: ToolCall[];
  messageId?: string;
  /** The turn has ended and is stored: a page is read through its stored call. */
  saved: boolean;
  mcpServers?: readonly McpServerRef[];
}) {
  const shown = calls.filter(
    (call): call is AppToolCall => call.mcp_app != null && call.status === "completed",
  );
  if (!saved || !messageId || shown.length === 0) return null;
  return <McpAppPages calls={shown} messageId={messageId} mcpServers={mcpServers} />;
}

/** The pages themselves, read through the conversation on screen. */
function McpAppPages({
  calls,
  messageId,
  mcpServers,
}: {
  calls: AppToolCall[];
  messageId: string;
  mcpServers: readonly McpServerRef[];
}) {
  // Null on a surface that cannot read a stored call - a hosted page, the widget.
  const conversationId = useConversationOnScreen();
  if (conversationId === null) return null;
  return (
    <div className="flex w-full min-w-0 flex-col gap-4 py-2.5">
      {calls.map((call) => (
        <McpAppFrame
          key={`${messageId}:${call.id}`}
          conversationId={conversationId}
          messageId={messageId}
          call={call}
          mcpServers={mcpServers}
        />
      ))}
    </div>
  );
}

/** Reuse the console's approval controls without resuming the completed source run. */
function McpAppApproval({ request }: { request: ActionRequest }) {
  const decision = useDecideApproval();
  return (
    <ToolApprovalDialog
      actionRequests={[request]}
      reviewConfigs={[]}
      disabled={decision.isPending}
      onDecisions={(decisions) => {
        const answer = decisions[0];
        if (answer)
          decision.mutate({
            id: request.id,
            approved: answer.type === "approve",
            note: answer.note,
          });
      }}
    />
  );
}
