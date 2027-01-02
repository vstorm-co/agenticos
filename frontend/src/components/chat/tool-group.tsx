"use client";

import { Spinner } from "@/components/ui/spinner";
import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { toolLookupName } from "@/lib/tool-identity";

import { useToolStep } from "@/hooks/use-tool-step";
import { createElement, type ReactNode } from "react";
import { useTranslations } from "next-intl";

import { toolIcon } from "@/lib/step-icons";
import type { McpServerRef } from "@/lib/tool-steps";
import type { ToolCall } from "@/types";
import { ServiceMark } from "./service-mark";

/** Consecutive calls share one quiet row; agent messages delimit the groups. */
export function ToolGroup({
  calls,
  mcpServers,
  children,
  collapsible = true,
}: {
  calls: readonly ToolCall[];
  mcpServers: McpServerRef[];
  children: ReactNode;
  collapsible?: boolean;
}) {
  const t = useTranslations("chat.steps");
  const stepOf = useToolStep(mcpServers);
  const runText = useTranslations("pages.runs");
  if (!collapsible || calls.length < 2) return children;
  const finished = calls.every((call) => call.status === "completed");
  const steps = calls.map((call) => stepOf(call, finished));
  const labels = [...new Set(steps.map((step) => step.label))];
  const Icon = toolIcon(
    steps[0]!.kind === "mcp" ? calls[0]!.name : toolLookupName(calls[0]!),
    steps[0]!.kind,
  );
  const running = calls.some((call) => call.status === "running" || call.status === "pending");
  const status = calls.some((call) => call.status === "awaiting_answer")
    ? "awaiting_answer"
    : calls.some((call) => call.status === "awaiting_approval")
      ? "awaiting_approval"
      : calls.some((call) => call.status === "error")
        ? "error"
        : undefined;
  return (
    <NativeDisclosure className="group/tool-group min-w-0 text-sm">
      <summary className="text-muted-foreground hover:text-foreground flex min-h-8 cursor-pointer items-center gap-2 rounded-md py-1 focus-visible:outline-2 focus-visible:outline-offset-2">
        <span className="flex size-5 shrink-0 items-center justify-center" aria-hidden>
          {running ? (
            <Spinner className="text-foreground size-3.5 motion-safe:animate-spin" />
          ) : (
            <ServiceMark
              step={steps[0]!}
              fallback={createElement(Icon, { className: "size-3.5" })}
            />
          )}
        </span>
        <span className="min-w-0 truncate" title={labels.join(", ")}>
          {labels.slice(0, 3).join(", ")}
          {labels.length > 3 && "…"}
        </span>
        <span className="shrink-0 text-xs tabular-nums">
          {t("activityCount", { count: calls.length })}
        </span>
        {status && <span className="text-xs">{runText("toolState", { status })}</span>}
        {running && <span className="sr-only">{t("running")}</span>}
      </summary>
      <div className="mt-1 pl-2">{children}</div>
    </NativeDisclosure>
  );
}
