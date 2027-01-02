"use client";

import { RowActions } from "@/components/ui/row-actions";
import { PhoneResourceRow } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import Link from "next/link";
import type { ReactNode } from "react";
import {
  ArchiveRestore,
  ArrowUp,
  CircleAlert,
  Archive,
  Building2,
  Copy,
  Lock,
  Pencil,
  Trash2,
  Users,
  type LucideIcon,
} from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { AGENT_LABEL, AGENT_RING } from "@/components/agents/status-badge";
import { SystemAgentBadge } from "@/components/agents/system-agent-badge";
import {
  Badge,
  Button,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
  ResourceCard,
  ResourceCardHeader,
  ResourceCardDescription,
  ResourceCardFooter,
} from "@/components/ui";
import { PreviewBand, PreviewChip } from "@/components/ui/preview-band";
import { StatusRing } from "@/components/ui/status-ring";
import { ROUTES } from "@/lib/constants";
import { cn, formatDate } from "@/lib/utils";
import { blobLook } from "@/lib/avatar-blob";
import { isSystemAgent } from "@/lib/system-agents";
import type { Agent } from "@/types/agents";
import { useLocale, useTranslations } from "next-intl";

import { AccessLabel } from "@/components/sharing/access-label";
import { groupsLabel } from "@/components/sharing/audience-chip";
import { attentionParts } from "@/lib/attention";
import type { AgentAttention } from "@/types/stats";

/** Chip labels for the surfaces an agent answers on. Unknown values pass through. */
/**
 * Who can reach this agent, as one chip.
 *
 * Visibility answers for the broad settings; the grant count only matters for a
 * private agent, where "Private" and "Shared with 3" are different facts.
 */
export function accessSummary(
  agent: Agent,
  t: (key: string, values?: Record<string, number>) => string,
  tAudience: (key: string, values: Record<string, string | number>) => string,
): { icon: LucideIcon; label: string } {
  if (agent.visibility === "org") return { icon: Building2, label: t("visibilityOrg") };
  if (agent.visibility === "team") return { icon: Users, label: t("visibilityTeam") };
  // Its departments by name, which is what a person deciding whether to use it
  // wants to know (#2072).
  if (agent.shared_groups?.length) {
    return { icon: Users, label: groupsLabel(agent.shared_groups, tAudience) };
  }
  const count = agent.shared_user_count ?? 0;
  if (count > 0) return { icon: Users, label: t("sharedWithCount", { count }) };
  return { icon: Lock, label: t("visibilityPrivate") };
}

export interface AgentCardActions {
  onDuplicate: () => void;
  onArchive: () => void;
  onRestore: () => void;
  onDelete: () => void;
}

/**
 * One agent in the gallery.
 *
 * The whole card links to the agent profile, and the menu sits outside it -
 * nesting a button inside an anchor produces an element that navigates when you
 * meant to open a menu, and a nested interactive is invalid to a screen reader
 * besides.
 */
export function AgentCard({
  agent,
  canCreate,
  actions,
  busy,
  footer,
  attention,
  start,
}: {
  agent: Agent;
  canCreate?: boolean;
  /** The card's menu - duplicate, archive, delete. Absent for an agent the platform owns. */
  actions?: AgentCardActions;
  busy?: boolean;
  /** A line under the labels, such as the datasets a judge grades. */
  footer?: ReactNode;
  /** What makes the agent need a look lately, for a reader who may see runs. */
  attention?: AgentAttention;
  /**
   * For somebody who came to use the agent rather than run it: the card opens a
   * chat with it, and closes with one of its own first messages, ready to send.
   */
  start?: { href: string; question?: string; onAsk: (question: string) => void };
}) {
  const t = useTranslations("agents");
  const tc = useTranslations("common");
  const locale = useLocale();
  const archived = agent.status === "archived";
  const editable = !start && agent.can_edit === true;
  const canDuplicate = canCreate === true && agent.can_view_configuration === true;
  const labelled = isSystemAgent(agent.kind) || footer !== undefined;
  const tAudience = useTranslations("audience");
  const access = accessSummary(agent, t, tAudience);
  const href = start?.href ?? ROUTES.AGENT_DETAIL(agent.id);
  const opens = start ? t("chatWith", { name: agent.name }) : tc("openNamed", { name: agent.name });
  const portrait = (className: string) => (
    <AgentAvatar
      agentId={agent.id}
      slug={agent.slug}
      hasAvatar={agent.has_avatar}
      colorSlot={agent.avatar_color}
      size="lg"
      className={className}
    />
  );
  if (usePhoneLayout()) {
    return (
      <PhoneResourceRow
        name={agent.name}
        subtitle={start ? (agent.description ?? undefined) : undefined}
        href={href}
        label={opens}
        data-agent-id={agent.id}
        data-tour={editable ? "agent-card-edit" : undefined}
        busy={busy}
        avatar={
          <StatusRing
            quietLive
            tone={AGENT_RING[agent.status]}
            label={t(AGENT_LABEL[agent.status])}
          >
            {portrait("size-10")}
          </StatusRing>
        }
        access={access}
        actions={attention ? <AttentionBadge attention={attention} /> : undefined}
        trailing={
          start && (
            <Button asChild variant="secondary" size="sm" className="h-10 rounded-full px-4">
              <Link href={start.href} aria-label={t("chatWith", { name: agent.name })}>
                {t("chatShort")}
              </Link>
            </Button>
          )
        }
      />
    );
  }

  return (
    <div className="h-full">
      <ResourceCard className={cn(busy && "pointer-events-none opacity-50")}>
        <Link
          href={href}
          data-tour={editable ? "agent-card-edit" : undefined}
          data-agent-id={agent.id}
          className="focus-visible:ring-ring absolute inset-0 rounded-[inherit] outline-none focus-visible:ring-2"
          aria-label={opens}
        />

        <PreviewBand
          tint={blobLook(agent.slug, agent.avatar_color).body}
          chip={
            <PreviewChip tone={AGENT_RING[agent.status]}>
              {t(AGENT_LABEL[agent.status])}
            </PreviewChip>
          }
        >
          {portrait("absolute -bottom-5.5 left-1/2 size-31 -translate-x-1/2")}
        </PreviewBand>
        <ResourceCardHeader className="pointer-events-none">
          <div className="min-w-0 flex-1 space-y-2">
            <h3
              className={cn(
                "text-foreground line-clamp-2 text-base font-semibold break-words",
                archived && "text-muted-foreground",
              )}
            >
              {agent.name}
            </h3>
            {/* Beside who may use it, so a warning changes no card's height. */}
            <div className="flex min-w-0 items-center gap-2">
              <AccessLabel icon={access.icon} label={access.label} />
              {attention && <AttentionBadge attention={attention} />}
            </div>
          </div>
        </ResourceCardHeader>
        <ResourceCardDescription className="pointer-events-none my-4">
          {agent.description || t("noDescription")}
        </ResourceCardDescription>
        {labelled && (
          <ResourceCardFooter className="pointer-events-none">
            {isSystemAgent(agent.kind) &&
              (agent.system_key ? (
                <Badge
                  variant="secondary"
                  className="font-normal"
                  title={t(`defaultBadge.${agent.kind}Hint`)}
                >
                  {t(`defaultBadge.${agent.kind}`)}
                </Badge>
              ) : (
                <SystemAgentBadge kind={agent.kind} />
              ))}
            {footer !== undefined && <div className="w-full text-xs">{footer}</div>}
          </ResourceCardFooter>
        )}

        {start ? (
          <ReadyQuestion start={start} fallback={t("startChat")} />
        ) : (
          <div
            className={cn(
              "relative flex items-center justify-between gap-2 pt-2 sm:items-start sm:pt-3",
              // Without labels above it, this row closes the card itself.
              !labelled && "mt-auto border-t",
            )}
          >
            <span
              className="text-muted-foreground pointer-events-none py-2 text-xs"
              title={`@${agent.slug}`}
            >
              {agent.updated_at
                ? t("editedWhen", { when: formatDate(agent.updated_at, locale) })
                : t("neverEdited")}
            </span>

            {actions && (
              <RowActions
                name={agent.name}
                actions={[
                  editable && {
                    key: "edit",
                    label: tc("edit"),
                    icon: Pencil,
                    href: ROUTES.AGENT_DETAIL(agent.id),
                  },
                  canDuplicate && {
                    key: "duplicate",
                    label: t("duplicate"),
                    icon: Copy,
                    onSelect: actions.onDuplicate,
                  },
                  editable &&
                    (archived
                      ? {
                          key: "restore",
                          label: t("restore"),
                          icon: ArchiveRestore,
                          onSelect: actions.onRestore,
                        }
                      : {
                          key: "archive",
                          label: t("archive"),
                          icon: Archive,
                          onSelect: actions.onArchive,
                        }),
                  editable && {
                    key: "delete",
                    label: t("deletePermanently"),
                    icon: Trash2,
                    destructive: true,
                    onSelect: actions.onDelete,
                  },
                ]}
              />
            )}
          </div>
        )}
      </ResourceCard>
    </div>
  );
}

/** One of the agent's own first messages: it opens the chat with the words already written. */
function ReadyQuestion({
  start,
  fallback,
}: {
  start: { href: string; question?: string; onAsk: (question: string) => void };
  fallback: string;
}) {
  const { question } = start;
  const className =
    "bg-control hover:bg-accent focus-visible:ring-ring relative mt-auto flex min-h-10 w-full items-center justify-between gap-3 rounded-lg px-3 text-start text-sm transition-colors outline-none focus-visible:ring-2";
  const content = (
    <>
      <span className="truncate">{question ?? fallback}</span>
      <ArrowUp className="text-muted-foreground size-4 shrink-0" aria-hidden />
    </>
  );
  return question ? (
    <button type="button" className={className} onClick={() => start.onAsk(question)}>
      {content}
    </button>
  ) : (
    <Link href={start.href} className={className}>
      {content}
    </Link>
  );
}

/** A small, keyboard- and touch-readable signal with the concrete reasons. */
function AttentionBadge({ attention }: { attention: AgentAttention }) {
  const tAttention = useTranslations("attention");
  const reasons = attentionParts(attention, tAttention).join(" · ");
  const label = `${tAttention("badge")}: ${reasons}`;
  const content = (
    <>
      <p className="font-medium">{tAttention("badge")}</p>
      <p>{reasons}</p>
    </>
  );
  return (
    <TooltipProvider delayDuration={150}>
      <Popover>
        <Tooltip>
          <TooltipTrigger asChild>
            <PopoverTrigger asChild>
              <button
                type="button"
                aria-label={label}
                title={reasons}
                className="text-warning-ink focus-visible:outline-ring hover:bg-warning/10 pointer-events-auto relative -my-1 inline-flex size-6 shrink-0 items-center justify-center rounded-full focus-visible:outline-2 focus-visible:outline-offset-2 max-md:size-11"
              >
                <CircleAlert className="size-4" aria-hidden />
              </button>
            </PopoverTrigger>
          </TooltipTrigger>
          <TooltipContent className="max-w-xs space-y-1">{content}</TooltipContent>
        </Tooltip>
        <PopoverContent
          className="max-w-[calc(100vw-2rem)] space-y-1 text-sm"
          onOpenAutoFocus={(event) => event.preventDefault()}
        >
          {content}
        </PopoverContent>
      </Popover>
    </TooltipProvider>
  );
}
