"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { EyeOff } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { typeHref } from "@/components/dashboard/widgets/housekeeping-links";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useHiddenAndKept, useHousekeepingDecisions } from "@/hooks/use-housekeeping-findings";
import { useTenantId } from "@/hooks/use-organizations";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type {
  HousekeepingFinding,
  HousekeepingKeep,
  HousekeepingMute,
  HousekeepingOwner,
} from "@/lib/housekeeping-api";
import { formatDate } from "@/lib/utils";
import { FindingBadge } from "../finding-badge";
import { KeptBadge } from "../kept-badge";
import { OwnerAvatar } from "./finding-row";
import { type IdentifiedResource, useResourceIdentity } from "./resource-identity";

/**
 * The Hidden and kept tab: the suggestions the reader snoozed, the resources they
 * chose never to be reminded about, and the keeps on what they may act on, each
 * with the action that undoes it. The page's Hidden and kept figure counts these.
 */
export function HiddenTab() {
  const t = useTranslations("housekeeping.page.hidden");
  const th = useTranslations("housekeeping");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const { snoozed, muted, kept, isLoading, error, refetch } = useHiddenAndKept();
  const { unsnooze, unmute } = useHousekeepingDecisions();

  async function remind(reminding: Promise<void>) {
    try {
      await reminding;
      toast.success(th("unmuted"));
    } catch (failure) {
      toast.error(getErrorMessage(failure, tErrors));
    }
  }

  if (isLoading) return <LoadingState variant="skeleton-list" rows={3} />;
  if (error)
    return (
      <ErrorState description={t("loadFailed")} cta={{ label: tc("retry"), onClick: refetch }} />
    );
  if (snoozed.length + muted.length + kept.length === 0)
    return <EmptyState icon={EyeOff} title={t("empty")} description={t("emptyHint")} />;
  return (
    <div className="flex flex-col gap-4">
      <Part title={t("snoozed")} rows={snoozed}>
        {(finding: HousekeepingFinding) => (
          <HiddenRow key={finding.id} resource={finding}>
            <FindingBadge finding={finding} />
            <span className="text-muted-foreground text-xs">
              {th("hidden.until", { date: formatDate(finding.snoozed_until, locale) })}
            </span>
            <Action onClick={() => void remind(unsnooze.mutateAsync(finding.id))}>
              {th("hidden.remindNow")}
            </Action>
          </HiddenRow>
        )}
      </Part>
      <Part title={t("muted")} rows={muted}>
        {(mute: HousekeepingMute) => (
          <HiddenRow key={`${mute.resource_type}:${mute.resource_id}`} resource={mute}>
            <span className="text-muted-foreground text-xs">{th("usage.muted")}</span>
            <Action
              onClick={() =>
                void remind(
                  unmute.mutateAsync({
                    resourceType: mute.resource_type,
                    resourceId: mute.resource_id,
                  }),
                )
              }
            >
              {th("usage.unmute")}
            </Action>
          </HiddenRow>
        )}
      </Part>
      <Part title={t("kept")} rows={kept}>
        {(keep: HousekeepingKeep) => (
          <HiddenRow key={keep.id} resource={{ ...keep, resource_name: keep.resource_name ?? "" }}>
            <span className="text-muted-foreground text-xs">
              {th(`keep.reasons.${keep.reason}`)}
            </span>
            {keep.note && (
              <span className="text-muted-foreground text-xs [overflow-wrap:anywhere] italic">
                {keep.note}
              </span>
            )}
            <KeptBadge keep={keep} />
          </HiddenRow>
        )}
      </Part>
    </div>
  );
}

function Part<T>({
  title,
  rows,
  children,
}: {
  title: string;
  rows: readonly T[];
  children: (row: T) => ReactNode;
}) {
  if (rows.length === 0) return null;
  return (
    <section aria-label={title}>
      <h2 className="text-muted-foreground mb-2 text-sm font-medium">{title}</h2>
      <Card className="gap-0 px-4 py-0">
        <ul className="divide-border divide-y">{rows.map(children)}</ul>
      </Card>
    </section>
  );
}

function Action({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <Button variant="outline" size="sm" className="h-8" onClick={onClick}>
      {children}
    </Button>
  );
}

/** What a mute or a keep names a resource by: enough to reach it, though not a suggestion. */
interface HiddenResource extends IdentifiedResource {
  parent_id?: string | null;
  owner?: HousekeepingOwner | null;
}

/**
 * Where a set-aside resource is looked after: its own page, or its whole list where it
 * has none. Never a list's To review filter, which leaves out what was snoozed, muted
 * or kept.
 */
function hiddenHref(resource: HiddenResource, orgId: string | null): string {
  switch (resource.resource_type) {
    case "agent":
      return ROUTES.AGENT_DETAIL(resource.resource_id);
    case "workflow":
      return ROUTES.WORKFLOW_DETAIL(resource.resource_id);
    case "routine":
      return `${ROUTES.ROUTINES}?routine=${resource.resource_id}`;
    case "watch":
      return `${ROUTES.ROUTINES}?watch=${resource.resource_id}`;
    case "knowledge_base":
      return ROUTES.RAG_DETAIL(resource.resource_id);
    case "skill":
      return `${ROUTES.SKILLS}?skill=${resource.resource_id}`;
    case "skill_fork":
      return resource.parent_id ? `${ROUTES.SKILLS}?skill=${resource.parent_id}` : ROUTES.SKILLS;
    case "eval_suite":
      return resource.parent_id
        ? `${ROUTES.AGENT_DETAIL(resource.parent_id)}?tab=evals`
        : ROUTES.EVALS_SUITES;
    case "api_key":
      return ROUTES.SETTINGS_API_KEYS;
    case "channel_bot":
      return ROUTES.CHANNELS;
    case "secret":
      return ROUTES.VAULT;
    case "mcp_connection":
      return ROUTES.MCP_SERVERS;
    default:
      return typeHref(resource.resource_type, orgId);
  }
}

function HiddenRow({ resource, children }: { resource: HiddenResource; children: ReactNode }) {
  const t = useTranslations("housekeeping.page.review");
  const orgId = useTenantId();
  const { mark, tag } = useResourceIdentity(resource);
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2.5">
      {mark}
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
        <Link
          href={hiddenHref(resource, orgId)}
          className="min-w-0 truncate font-medium hover:underline"
        >
          {resource.resource_name || t("unnamed")}
        </Link>
        {tag !== null && <span className="text-muted-foreground text-xs">{tag}</span>}
        {children}
      </div>
      <OwnerAvatar owner={resource.owner ?? null} />
    </li>
  );
}
