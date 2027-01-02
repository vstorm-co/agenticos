"use client";

import { useChatCostsVisible } from "@/components/settings/console-experience-provider";
import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";
import Link from "next/link";
import { ROUTES } from "@/lib/constants";
import { useLocale, useTranslations } from "next-intl";
import { useMoney } from "@/components/providers/currency-provider";

import { Sheet, SheetClose, SheetContent, SheetTitle } from "@/components/ui";
import type { DelegateRef } from "@/lib/delegations";
import { delegationStep } from "@/lib/tool-steps";
import { cn } from "@/lib/utils";
import type { DelegationStatus, DelegationStep } from "@/types";

import { AgentStep } from "./agent-step";
import { DelegateFace as Face } from "./delegate-face";
import { MarkdownContent } from "./markdown-content";

/** The catalog key for each status, translated at the point of use. */
export const STATUS_KEY: Record<DelegationStatus, string> = {
  running: "working",
  completed: "finished",
  failed: "failed",
  cancelled: "stopped",
  awaiting_approval: "awaiting",
};

/** One delegation as the sheet reads it, whether it is still out or long back. */
export interface SheetDelegation {
  key: string;
  delegate: DelegateRef;
  status: DelegationStatus;
  brief: string | null;
  answer: string;
  thinking?: string;
  inputTokens?: number | null;
  outputTokens?: number | null;
  runId?: string | null;
  costUsd?: number | null;
  /** What the delegate did, where it is known - live, from its frames. */
  steps?: DelegationStep[];
}

/**
 * One delegation, read at the side: who was asked, what they were asked, what
 * they did and what they said - with the rest of the team along the top to move
 * between them.
 *
 * At the side rather than under the answer, where a brief and a long reply
 * pushed the answer itself off the screen.
 */
export function DelegationSheet({
  items,
  opened,
  onOpen,
  onClose,
}: {
  items: SheetDelegation[];
  opened: string;
  onOpen: (key: string) => void;
  onClose: () => void;
}) {
  const { can } = usePermissions();
  const chat = useTranslations("chat");
  const t = useTranslations("chat.delegation");
  const costsVisible = useChatCostsVisible();
  const money = useMoney();
  const locale = useLocale();
  const tTools = useTranslations("chat.tools");
  const tNode = useTranslations("workflowNodes.node");
  // Live task frames can be replaced by saved tool calls while the sheet is
  // open. Their keys differ; keep the sheet usable when that transition lands.
  const item = items.find((each) => each.key === opened) ?? items[0]!;

  return (
    <Sheet open onOpenChange={onClose}>
      <SheetContent side="right" className="bg-background w-full sm:max-w-lg">
        <div className="flex items-center gap-2 border-b px-4 py-3">
          <div
            role="tablist"
            data-view-switch
            aria-label={t("teamOnThis")}
            className="flex min-w-0 flex-1 gap-1"
          >
            {items.map((each) => (
              <button
                key={each.key}
                type="button"
                role="tab"
                aria-selected={each.key === item.key}
                title={each.delegate.name}
                aria-label={each.delegate.name}
                onClick={() => onOpen(each.key)}
                className={cn(
                  "rounded-full p-0.5 transition-opacity",
                  each.key === item.key
                    ? "ring-foreground/30 ring-2"
                    : "opacity-55 hover:opacity-100",
                )}
              >
                <Face who={each.delegate} className="h-7 w-7" />
              </button>
            ))}
          </div>
          <SheetClose onClick={onClose} />
        </div>

        <div className="flex items-center gap-3 px-6 pt-6">
          <Face who={item.delegate} className="h-10 w-10" />
          <div className="min-w-0">
            <SheetTitle className="text-foreground truncate text-base font-semibold">
              {item.delegate.name}
            </SheetTitle>
            <p className="text-muted-foreground text-xs">
              {t(STATUS_KEY[item.status])}
              {costsVisible && item.costUsd != null && <> · {money.cost(item.costUsd, locale)}</>}
              {item.steps && item.steps.length > 0 && (
                <> · {t("actionCount", { count: item.steps.length })}</>
              )}
            </p>
          </div>
        </div>

        <div
          key={opened}
          data-state="active"
          className="tab-panel min-h-0 flex-1 scrollbar-thin space-y-6 overflow-y-auto px-6 py-6"
        >
          {(item.inputTokens != null || item.outputTokens != null) && (
            <p className="text-muted-foreground text-xs">
              {t("tokens", { input: item.inputTokens ?? 0, output: item.outputTokens ?? 0 })}
            </p>
          )}
          {item.runId && can(Perm.runsView) && (
            <Link className="text-sm underline" href={`${ROUTES.RUNS}?run=${item.runId}`}>
              {t("openInRunHistory")}
            </Link>
          )}
          {item.thinking && (
            <NativeDisclosure className="text-muted-foreground text-sm">
              <summary className="hover:text-foreground cursor-pointer">
                {chat("thoughtAboutIt")}
              </summary>
              <div className="border-foreground/10 mt-2 border-l pl-3">
                <MarkdownContent content={item.thinking} />
              </div>
            </NativeDisclosure>
          )}
          {item.brief && (
            <section className="space-y-2">
              <h3 className="text-muted-foreground text-xs font-medium tracking-wide uppercase">
                {tTools("delegationBrief")}
              </h3>
              <p className="text-foreground/75 border-foreground/15 border-l-2 pl-3 text-sm leading-relaxed whitespace-pre-line">
                {item.brief}
              </p>
            </section>
          )}
          {item.steps && item.steps.length > 0 && (
            <section className="space-y-2">
              <h3 className="text-muted-foreground text-xs font-medium tracking-wide uppercase">
                {t("actions")}
              </h3>
              <div>
                {item.steps.map((step) => {
                  // The frames carry no arguments and no result, so a step is a
                  // line and nothing opens under it.
                  const shown = delegationStep(step, tTools, tNode);
                  return (
                    <AgentStep
                      key={step.id}
                      label={shown.label}
                      detail={shown.detail}
                      kind={shown.kind}
                      brand={shown.brand}
                      state={step.ok === null ? "running" : step.ok ? "done" : "error"}
                      expanded={false}
                    />
                  );
                })}
              </div>
            </section>
          )}
          {item.answer && (
            <section className="space-y-2">
              <h3 className="text-muted-foreground text-xs font-medium tracking-wide uppercase">
                {tTools("delegationAnswer")}
              </h3>
              <div className="text-sm">
                <MarkdownContent content={item.answer} inertImages />
              </div>
            </section>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
