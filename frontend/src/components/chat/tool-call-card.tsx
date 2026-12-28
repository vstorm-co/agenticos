"use client";

import { toolLookupName } from "@/lib/tool-identity";
import { memo, useMemo, useState, type ReactNode } from "react";
import { Code2 } from "lucide-react";
import { toolIcon } from "@/lib/step-icons";
import { REDACTED_RESULT, type ToolCall } from "@/types";
import { toolStep } from "@/lib/tool-steps";
import { toolEntry, type ToolRenderer } from "@/lib/tool-catalog";
import { isTableTool } from "@/lib/table-tool-calls";
import { cn } from "@/lib/utils";
import { RawToolView } from "./tool-results/generic";
import { ReadableToolResult } from "./tool-results/readable";
import { RunPythonResult } from "./tool-results/run-python";
import {
  DocumentTextResult,
  RAGSearchResults,
  drawsRAGResults,
  parseDocumentText,
} from "./tool-results/rag";
import { WebSearchResults, parseWebSearch } from "./tool-results/web-search";
import { MemoryToolResult } from "./tool-results/memory";
import { PlanToolResult } from "./tool-results/plan";
import { WorkspaceToolResult } from "./tool-results/workspace";
import { LoadSkillResult, LoadedSkillResult } from "./tool-results/skills";
import { ContextListResult, SkillListResult } from "./tool-results/catalogs";
import { TableToolResult } from "./tool-results/table-call";
import { AgentStep } from "./agent-step";
import { platformCallError } from "./tool-results/platform-objects";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { delegateNamed, type DelegateRef } from "@/lib/delegations";
import type { McpServerRef } from "@/lib/tool-steps";
import { useTranslations } from "next-intl";

interface ToolCallCardProps {
  toolCall: ToolCall;
  /**
   * The organization's MCP connections, for naming a call that came from one.
   *
   * Passed rather than fetched here, and that is what lets a public page render a
   * step at all: reading them off the API is two authenticated queries, and the
   * hosted route has neither a session nor a query client. A caller with none to
   * offer passes an empty list, which is what makes `linear_create_issue` read as
   * a humanized name instead of failing.
   */
  mcpServers: McpServerRef[];
  /**
   * The agents the reader can see, for naming the one a delegation asked.
   *
   * Passed like `mcpServers` and for the same reason; a surface with none still
   * names the delegate from its slug.
   */
  agents?: readonly DelegateRef[];
}

/**
 * One tool call as a step, opening onto what it did.
 *
 * Opened, a step reads its result: the view its tool has (a web search's sites, a
 * knowledge search's passages), or the input and output laid out as fields,
 * tables, links and text. The exact arguments and output are a toggle away. What
 * a call produced for the reader - an image, a file, a chart - is the
 * transcript's, shown once below the turn.
 */
export const ToolCallCard = memo(function ToolCallCard({
  toolCall,
  mcpServers,
  agents = [],
}: ToolCallCardProps) {
  const t = useTranslations("chat.tools");
  const renderer = toolEntry(toolLookupName(toolCall))?.render;
  const [expanded, setExpanded] = useState(false);
  const [raw, setRaw] = useState(false);
  const resultText = useMemo(() => {
    if (!expanded || toolCall.result === undefined) return "";
    return typeof toolCall.result === "string"
      ? toolCall.result
      : JSON.stringify(toolCall.result, null, 2);
  }, [expanded, toolCall.result]);

  const isRunning = toolCall.status === "running" || toolCall.status === "pending";
  // Its own state, not a kind of running: a parked call produces no result until
  // somebody decides, so a spinner here is a lie that never resolves.
  const isParked = toolCall.status === "awaiting_approval" || toolCall.status === "awaiting_answer";
  const platformError = platformCallError(toolCall);
  const isError = toolCall.status === "error" || platformError !== null;
  // The servers are what turn `linear_create_issue` into "Linear · Create issue".
  // Nothing on a tool call says where it came from, so the prefix is matched against
  // the connections this caller has - see `useMcpToolServers`.
  const step = toolStep(
    toolCall.name,
    toolCall.args,
    !isRunning && !isParked,
    t,
    mcpServers,
    toolCall,
  );

  const hidden = hiddenCallNote(toolCall);

  // One agent asking another reads as that, with the delegate's own face.
  const delegate =
    renderer === "delegation" && typeof toolCall.args?.subagent_type === "string"
      ? delegateNamed(toolCall.args.subagent_type, agents)
      : null;
  return (
    <AgentStep
      label={
        delegate === null
          ? step.label
          : t(
              isRunning
                ? "askingAgent"
                : toolCall.status === "unfinished"
                  ? "stoppedAskingAgent"
                  : "askedAgent",
              { name: delegate.name },
            )
      }
      // A failed call says why on its own line: the reason is what the reader
      // needs, and it used to wait behind a click on a red row.
      detail={
        delegate !== null
          ? null
          : isError
            ? (platformError ?? failureReason(toolCall.result) ?? step.detail)
            : step.detail
      }
      kind={step.kind}
      icon={toolIcon(step.kind === "mcp" ? toolCall.name : toolLookupName(toolCall), step.kind)}
      logoDomain={step.logoDomain}
      mark={
        delegate === null ? undefined : (
          <AgentAvatar
            agentId={delegate.id ?? delegate.slug}
            slug={delegate.slug}
            hasAvatar={delegate.has_avatar}
            colorSlot={delegate.avatar_color}
            size="sm"
            className="-my-1 h-5 w-5"
          />
        )
      }
      state={
        isParked
          ? "parked"
          : isRunning
            ? "running"
            : isError
              ? "error"
              : toolCall.status === "unfinished"
                ? "stopped"
                : "done"
      }
      parkedOn={toolCall.status === "awaiting_answer" ? "answer" : "approval"}
      hiddenNote={hidden === null ? null : t(hidden)}
      expanded={expanded}
      onToggle={() => {
        setExpanded(!expanded);
        setRaw(false);
      }}
      actions={
        <button
          type="button"
          onClick={() => setRaw(!raw)}
          aria-pressed={raw}
          data-view-switch="toggle"
          aria-label={raw ? t("showFormatted") : t("showRaw")}
          title={raw ? t("showFormatted") : t("showRaw")}
          className={cn(
            "hover:bg-muted/50 focus-visible:ring-ring touch:size-11 flex size-8 shrink-0 items-center justify-center rounded-md focus-visible:ring-2 focus-visible:outline-none",
            raw ? "text-foreground" : "text-muted-foreground hover:text-foreground",
          )}
        >
          <Code2 className="size-3.5" aria-hidden />
        </button>
      }
    >
      {expanded &&
        (raw ? (
          <RawToolView toolCall={toolCall} resultText={resultText} />
        ) : (
          <ToolResultBody
            toolCall={toolCall}
            resultText={resultText}
            renderer={renderer}
            error={isError ? (platformError ?? null) : null}
          />
        ))}
    </AgentStep>
  );
});

/**
 * What the step says about readers it is hidden from: to a reader who may not
 * see the result, that it is withheld; to one who may, who else cannot.
 *
 * A redacted call with no result says nothing, since only the result
 * tells the two readers apart. Only a reader who may see a private call gets one.
 */
function hiddenCallNote(
  toolCall: ToolCall,
): "resultHidden" | "hiddenFromOthers" | "resultHiddenFromOthers" | null {
  if (!toolCall.ui_visibility) return null;
  if (toolCall.result === REDACTED_RESULT) return "resultHidden";
  if (toolCall.ui_visibility === "redacted" && toolCall.result == null) return null;
  return toolCall.ui_visibility === "private" ? "hiddenFromOthers" : "resultHiddenFromOthers";
}

/**
 * What an opened step shows: its tool's own view when the result is one that
 * view can draw, and the readable input and output otherwise - a failure, a
 * view's payload that turned out not to be one, and every other tool, MCP
 * servers' included.
 */
function ToolResultBody({
  toolCall,
  resultText,
  renderer,
  error,
}: {
  toolCall: ToolCall;
  resultText: string;
  renderer: ToolRenderer | undefined;
  error: string | null;
}) {
  if (toolCall.result === REDACTED_RESULT) {
    return <ReadableToolResult toolCall={toolCall} resultText={resultText} error={error} />;
  }
  if (renderer === "run-python") {
    return <RunPythonResult toolCall={toolCall} resultText={resultText} />;
  }
  if (error === null && toolCall.status === "completed") {
    const view = toolView(toolCall, resultText, renderer);
    if (view !== null) return view;
  }
  return <ReadableToolResult toolCall={toolCall} resultText={resultText} error={error} />;
}

function toolView(
  toolCall: ToolCall,
  resultText: string,
  renderer: ToolRenderer | undefined,
): ReactNode {
  switch (renderer) {
    case "rag":
      return drawsRAGResults(resultText) ? <RAGSearchResults result={resultText} /> : null;
    case "document-text":
      return parseDocumentText(resultText).length > 0 ? (
        <DocumentTextResult result={resultText} />
      ) : null;
    case "web-search": {
      const found = parseWebSearch(resultText);
      return found === null ? null : <WebSearchResults data={found} />;
    }
    case "memory":
      return <MemoryToolResult toolCall={toolCall} resultText={resultText} />;
    case "plan":
      return <PlanToolResult toolCall={toolCall} resultText={resultText} />;
    case "workspace":
      return <WorkspaceToolResult toolCall={toolCall} resultText={resultText} />;
    case "loaded-skill":
      return <LoadedSkillResult result={toolCall.result} status={toolCall.status} />;
    case "load-skill":
      return <LoadSkillResult resultText={resultText} status={toolCall.status} />;
    case "skill-list":
      return <SkillListResult result={toolCall.result} />;
    case "context-list":
      return <ContextListResult resultText={resultText} />;
    default: {
      const name = toolLookupName(toolCall);
      return isTableTool(name) ? (
        <TableToolResult toolCall={toolCall} toolName={name} resultText={resultText} />
      ) : null;
    }
  }
}

/**
 * The first line of a failed call's result, without the protocol's own preamble.
 *
 * `MCP error -32001: 401 Bad credentials` reads as *401 Bad credentials*: the code
 * is in the result the row opens, and the line is for the reason.
 */
export function failureReason(result: unknown): string | null {
  if (typeof result !== "string") return null;
  const line = result
    .trim()
    .split("\n", 1)[0]!
    .replace(/^(?:mcp\s+)?error(?:\s+-?\d+)?\s*:\s*/i, "")
    .trim();
  return line === "" ? null : line;
}
