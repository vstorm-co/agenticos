"use client";

import { useMemo, useState, type ReactNode } from "react";
import { GitCompare, Rocket, ShieldAlert } from "lucide-react";
import { stringify } from "yaml";

import {
  Badge,
  Button,
  PaginationBar,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { EntityAvatar, LineDiff } from "@/components/ui";
import { CodeArea } from "@/components/ui/code-area";
import { DisclosureContent } from "@/components/ui/disclosure-content";
import { RowActions, type RowAction } from "@/components/ui/row-actions";
import { ChangeList, useChangeSentence } from "@/components/agents/spec-change-list";
import { displayName, type IdentifiedMember } from "@/components/orgs/member-identity";
import { LoadingState } from "@/components/states";
import {
  useAgentVersion,
  useAgentVersions,
  useAllAgentVersions,
  useMembers,
  VERSIONS_PAGE_SIZE,
} from "@/hooks";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";
import { useOrgStore } from "@/stores";
import { specChanges } from "@/lib/spec-changes";
import { getErrorMessage } from "@/lib/api-error";
import { cn, formatDate, timeAgo } from "@/lib/utils";
import type { AgentEnvironment, AgentSpec, AgentVersion } from "@/types/agents";
import type { PromotionOverride } from "@/types/promotion-gate";
import { useLocale, useTranslations } from "next-intl";

interface VersionHistoryProps {
  agentId: string;
  /** The version that is live, so the list can say which one that is. */
  currentVersionId: string | null;
  /** The spec being edited, so a version can be compared against it. */
  draftSpec: AgentSpec;
  canRestore: boolean;
  onRestore: (versionId: string) => void;
  restoring?: boolean;
  /** Named environments, so each row can say where it is serving. */
  environments?: AgentEnvironment[];
  /** Repoint one environment at this row's version - promotion. */
  onPromote?: (environmentId: string, versionId: string) => void;
  promoting?: boolean;
  /**
   * The comparison to open on, by version number - an eval run's "what
   * changed" link names the two sides it measured.
   */
  compareFrom?: number | null;
  compareTo?: number | "draft" | "tested";
  /**
   * A spec an eval run tested, offered as a side of the comparison - the draft
   * as it was then, which the draft may no longer be.
   */
  testedSpec?: { spec: AgentSpec; label: string } | null;
  /** Why the spec an eval run tested could not be read, when a link asked to compare with it. */
  testedSpecError?: Error | null;
}

/** The draft is a comparison target with no version id of its own. */
const DRAFT = "__draft__";
/** The spec an eval run tested, when one was handed over. */
const TESTED = "__tested__";

/**
 * A directory name can load after the history. Use the address returned with
 * the version until then, and a neutral label when neither is available.
 */
function Publisher({
  userId,
  email,
  membersById,
}: {
  userId: string | null;
  email: string | null | undefined;
  membersById: Map<string, IdentifiedMember>;
}) {
  const t = useTranslations("agents");
  const member = userId === null ? undefined : membersById.get(userId);

  if (member === undefined) {
    return <span className="min-w-0 truncate">{email ?? t("unknownAuthor")}</span>;
  }

  return (
    <span className="inline-flex min-w-0 items-center gap-1.5" title={member.email}>
      <EntityAvatar
        seed={member.user_id}
        colorSlot={member.avatar_color}
        name={member.full_name || member.email}
        imageSrc={`/api/users/avatar/${member.user_id}`}
        hasImage={member.avatar_url !== null}
        className="h-5 w-5 shrink-0 text-[9px]"
        ariaHidden
      />
      <span className="truncate">{displayName(member)}</span>
    </span>
  );
}

/**
 * A promotion made past eval suites that had not passed, on the version it put
 * in front of users - who did it and why, one hover away.
 */
function OverrideBadge({
  override,
  canViewMembers,
}: {
  override: PromotionOverride;
  canViewMembers: boolean;
}) {
  const tAgents = useTranslations("agents");
  const t = useTranslations("promotionGate");
  const locale = useLocale();
  const suites = new Intl.ListFormat(locale, { type: "conjunction" }).format(
    override.guards.filter((guard) => guard.state !== "passed").map((guard) => guard.suite_name),
  );
  return (
    <Badge
      variant="warning"
      className="max-w-full gap-1 wrap-anywhere whitespace-normal"
      title={t("overrideDetail", {
        who: canViewMembers
          ? (override.user_email ?? t("someoneWhoLeft"))
          : tAgents("unknownAuthor"),
        suites,
        reason: override.reason,
      })}
    >
      <ShieldAlert className="h-3 w-3" aria-hidden />
      {t("overriddenOn", { name: override.environment_name })}
    </Badge>
  );
}

/** A dot on the line that joins the entries, and the entry beside it. */
function Entry({
  dot,
  open,
  children,
}: {
  dot: "draft" | "live" | "past";
  open: boolean;
  children: ReactNode;
}) {
  return (
    <li
      className={cn(
        "group/entry relative rounded-2xl py-3 pr-2 pl-9 sm:pr-3",
        open && "bg-foreground/[0.03]",
      )}
    >
      <span
        aria-hidden
        className="bg-border absolute top-0 bottom-0 left-[1.05rem] w-px group-first/entry:top-6 group-last/entry:bottom-auto group-last/entry:h-6"
      />
      <span
        aria-hidden
        className={cn(
          "ring-background absolute top-5 left-[0.8rem] size-2.5 rounded-full ring-4",
          dot === "live" && "bg-foreground",
          dot === "past" && "bg-muted-foreground/60",
          dot === "draft" && "border-muted-foreground bg-background border border-dashed",
        )}
      />
      {children}
    </li>
  );
}

/** One version: what changed in it as a sentence, and the details under it. */
function VersionEntry({
  agentId,
  version,
  previousId,
  live,
  open,
  onOpen,
  publisher,
  badges,
  actions,
  menu,
}: {
  agentId: string;
  version: AgentVersion;
  /** The version before it; null on the first, undefined when it is not known. */
  previousId: string | null | undefined;
  live: boolean;
  open: boolean;
  onOpen: () => void;
  publisher: ReactNode;
  badges: ReactNode;
  actions: ReactNode;
  menu: readonly (RowAction | false)[];
}) {
  const t = useTranslations("agents");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const say = useChangeSentence();
  // A note is the sentence already; the specs are read for one without it, or to open it.
  const wanted = open || !version.note;
  const now = useAgentVersion(agentId, wanted ? version.id : null);
  const before = useAgentVersion(agentId, wanted ? (previousId ?? null) : null);
  const changes = useMemo(
    () =>
      now.version && before.version ? specChanges(before.version.spec, now.version.spec) : null,
    [now.version, before.version],
  );
  const title =
    version.note ||
    (previousId === null
      ? t("firstVersion")
      : changes && changes[0]
        ? say(changes[0]) +
          (changes.length > 1 ? ` ${t("andMore", { count: changes.length - 1 })}` : "")
        : changes
          ? t("identicalNothingChanged")
          : t("agentVersion", { version: version.version }));
  return (
    <Entry dot={live ? "live" : "past"} open={open}>
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
        <button
          type="button"
          aria-expanded={open}
          onClick={onOpen}
          className="min-w-0 flex-1 basis-56 cursor-pointer rounded-lg text-left"
        >
          <span className="block text-sm font-medium wrap-anywhere">{title}</span>
          <span className="text-muted-foreground mt-0.5 flex min-w-0 flex-wrap items-center gap-x-1.5 text-xs">
            v{version.version} · {publisher}
            {version.created_at && (
              <span title={formatDate(version.created_at, locale)}>
                · {timeAgo(version.created_at, tTime, locale)}
              </span>
            )}
          </span>
        </button>
        <div className="ml-auto flex max-w-full flex-wrap items-center justify-end gap-1.5">
          {badges}
          {actions}
          <RowActions name={`v${version.version}`} actions={menu} />
        </div>
      </div>
      <DisclosureContent open={open}>
        <div className="pt-3">
          {previousId === null ? (
            <p className="text-muted-foreground text-sm">{t("firstVersionHint")}</p>
          ) : now.isLoading || before.isLoading ? (
            <LoadingState variant="skeleton-list" rows={2} />
          ) : changes ? (
            <ChangeList changes={changes} />
          ) : (
            <p className="text-muted-foreground text-sm">{t("changesUnread")}</p>
          )}
        </div>
      </DisclosureContent>
    </Entry>
  );
}

/**
 * What changed in each version of an agent, and the way back to any of them.
 *
 * A line of sentences: the note somebody wrote, or what the specs themselves
 * say changed. The full comparison opens under it, and its diff is over the spec's YAML rather than over fields, and deliberately:
 * a spec is instructions, capability bindings, tool renames, tool descriptions,
 * budgets and model settings, and a per-field comparison would be a list of
 * every field somebody remembered to add to it. The text is the whole
 * configuration, so the diff is the whole change - including the tool
 * description somebody reworded, which is exactly the edit a field-by-field
 * view would have omitted.
 */
export function VersionHistory({
  agentId,
  currentVersionId,
  draftSpec,
  canRestore,
  onRestore,
  restoring,
  environments = [],
  onPromote,
  promoting,
  compareFrom = null,
  compareTo = "draft",
  testedSpec = null,
  testedSpecError = null,
}: VersionHistoryProps) {
  const t = useTranslations("agents");
  const tErrors = useTranslations("errors");
  // A previous role may have cached both the member list and the timeline.
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const canViewMembers = usePermissions().can(Perm.membersView);
  const { members } = useMembers(canViewMembers ? (activeOrgId ?? "") : "");
  const membersById = useMemo(
    () => new Map(members.map((member) => [member.user_id, member])),
    [members],
  );
  const [page, setPage] = useState(0);
  // The newest is open until somebody opens or closes one.
  const [chosen, setChosen] = useState<string | null | undefined>(undefined);
  const [comparison, setComparison] = useState(compareFrom !== null);
  const { versions, total, isLoading } = useAgentVersions(agentId, {
    skip: page * VERSIONS_PAGE_SIZE,
    limit: VERSIONS_PAGE_SIZE,
  });
  // Newest against the one before it: the comparison somebody opening a history
  // almost always wants, and the one that needs no explaining. Adopted from the
  // first page once it arrives, and only while nothing else has been picked -
  // paging must not silently re-aim a comparison the reader set up.
  const [rightId, setRightId] = useState<string>(DRAFT);
  const [leftId, setLeftId] = useState<string | null>(null);
  // The comparison must not depend on which page is on screen: picking v12 and
  // then turning the page left the trigger blank and the version unpickable.
  // Asked for only when the history is longer than a page - below that this
  // page *is* every version, and a second request would fetch what is already
  // here.
  const paged = total > VERSIONS_PAGE_SIZE;
  const { versions: allVersions } = useAllAgentVersions(paged ? agentId : null);
  const pickable = paged ? allVersions : versions;
  const newestId = versions[0]?.id ?? null;
  // The comparison a link asked for, adopted once both of its versions are
  // known - they may sit past the first page.
  const [askedAdopted, setAskedAdopted] = useState(false);
  const askedFrom = pickable.find((version) => version.version === compareFrom);
  const askedTo =
    compareTo === "draft"
      ? DRAFT
      : compareTo === "tested"
        ? testedSpec
          ? TESTED
          : undefined
        : pickable.find((version) => version.version === compareTo)?.id;
  const asked = !askedAdopted && askedFrom !== undefined && askedTo !== undefined;
  if (asked) {
    setAskedAdopted(true);
    setLeftId(askedFrom.id);
    setRightId(askedTo);
    setComparison(true);
  }
  const [seenNewest, setSeenNewest] = useState<string | null>(null);
  if (page === 0 && newestId !== null && newestId !== seenNewest) {
    setSeenNewest(newestId);
    if (leftId === null && !asked) setLeftId(newestId);
  }

  const left = useAgentVersion(agentId, leftId);
  const pinned = rightId === DRAFT || rightId === TESTED;
  const right = useAgentVersion(agentId, pinned ? null : rightId);

  const rightSpec =
    rightId === DRAFT ? draftSpec : rightId === TESTED ? testedSpec?.spec : right.version?.spec;
  const comparing = leftId !== null && (pinned || right.version !== undefined);

  if (isLoading && versions.length === 0) return <LoadingState variant="skeleton-list" rows={3} />;
  if (total === 0) {
    return <p className="text-muted-foreground text-sm">{t("neverPublished")}</p>;
  }

  const openId = chosen === undefined ? newestId : chosen;
  const compare = (from: string, to: string) => {
    setLeftId(from);
    setRightId(to);
    setComparison(true);
  };

  return (
    <div className="space-y-4">
      <ol>
        {page === 0 && newestId !== null && (
          <DraftEntry
            agentId={agentId}
            newestId={newestId}
            draftSpec={draftSpec}
            open={openId === DRAFT}
            onOpen={() => setChosen(openId === DRAFT ? null : DRAFT)}
          />
        )}
        {versions.map((version) => {
          const live = version.id === currentVersionId;
          const serving = environments.filter((entry) => entry.version_id === version.id);
          const previous = pickable.find((entry) => entry.version < version.version);
          return (
            <VersionEntry
              key={version.id}
              agentId={agentId}
              version={version}
              previousId={previous?.id ?? (version.version === 1 ? null : undefined)}
              live={live}
              open={openId === version.id}
              onOpen={() => setChosen(openId === version.id ? null : version.id)}
              publisher={
                <Publisher
                  userId={canViewMembers ? version.published_by_user_id : null}
                  email={canViewMembers ? version.published_by_email : null}
                  membersById={membersById}
                />
              }
              badges={
                <>
                  {version.overrides?.map((override) => (
                    <OverrideBadge
                      key={override.id}
                      override={override}
                      canViewMembers={canViewMembers}
                    />
                  ))}
                  {serving.map((environment) => (
                    <Badge
                      key={environment.id}
                      variant="secondary"
                      className="max-w-full gap-1.5 wrap-anywhere whitespace-normal"
                    >
                      <span
                        aria-hidden
                        className={cn(
                          "size-1.5 shrink-0 rounded-full",
                          environment.is_default ? "bg-success" : "bg-warning",
                        )}
                      />
                      {environment.name}
                    </Badge>
                  ))}
                  {live && serving.length === 0 && <Badge variant="secondary">{t("live")}</Badge>}
                </>
              }
              actions={
                canRestore &&
                !live && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="text-muted-foreground"
                    disabled={restoring}
                    onClick={() => onRestore(version.id)}
                    aria-label={t("restoreVersion", { version: version.version })}
                  >
                    {t("restore2")}
                  </Button>
                )
              }
              menu={[
                {
                  key: "compare",
                  icon: GitCompare,
                  label: t("compareVersion", { version: version.version }),
                  onSelect: () => compare(version.id, DRAFT),
                },
                ...(onPromote && canRestore
                  ? environments
                      .filter((environment) => environment.version_id !== version.id)
                      .map((environment) => ({
                        key: environment.id,
                        icon: Rocket,
                        label: t("promoteEnvironment", {
                          name: environment.name,
                          from: environment.version,
                          to: version.version,
                        }),
                        disabled: promoting,
                        onSelect: () => onPromote(environment.id, version.id),
                      }))
                  : []),
              ]}
            />
          );
        })}
      </ol>

      {/* Only when there is more than one page of it. A history of four
          versions is not a paged list, and a pager under it is furniture. */}
      {total > VERSIONS_PAGE_SIZE && (
        <PaginationBar
          page={page}
          pageSize={VERSIONS_PAGE_SIZE}
          total={total}
          isLoading={isLoading}
          onPage={setPage}
        />
      )}

      <Button
        variant="ghost"
        size="sm"
        className="text-muted-foreground"
        aria-expanded={comparison}
        onClick={() => setComparison(!comparison)}
      >
        <GitCompare className="size-4" aria-hidden />
        {t("compareVersions")}
      </Button>
      {comparison && (
        <div className="bg-foreground/[0.03] space-y-3 rounded-2xl p-4">
          {compareTo === "tested" && testedSpecError && (
            <p role="alert" className="text-destructive-ink text-sm">
              {t("testedSpecUnread", { reason: getErrorMessage(testedSpecError, tErrors) })}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">{t("comparing")}</span>
            <Select value={leftId ?? ""} onValueChange={setLeftId}>
              <SelectTrigger className="w-32" aria-label={t("compareFrom")}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {pickable.map((version) => (
                  <SelectItem key={version.id} value={version.id}>
                    v{version.version}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <span className="text-muted-foreground">{t("with")}</span>
            <Select value={rightId} onValueChange={setRightId}>
              <SelectTrigger className="w-32" aria-label={t("compare")}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {/* The draft is what most comparisons are against: "what have I
                  changed since the version that is running". */}
                <SelectItem value={DRAFT}>{t("draft")}</SelectItem>
                {testedSpec && <SelectItem value={TESTED}>{testedSpec.label}</SelectItem>}
                {pickable.map((version) => (
                  <SelectItem key={version.id} value={version.id}>
                    v{version.version}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {left.isLoading || right.isLoading ? (
            <LoadingState variant="skeleton-list" rows={4} />
          ) : leftId !== null && leftId === rightId && left.version ? (
            <CodeArea
              name="agent.yaml"
              aria-label={t("publishedSpec")}
              readOnly
              value={specText(left.version.spec)}
            />
          ) : comparing && left.version && rightSpec ? (
            <SpecDiff before={left.version.spec} after={rightSpec} />
          ) : (
            <p className="text-muted-foreground text-sm">{t("pickTwoVersionsCompare")}</p>
          )}
        </div>
      )}
    </div>
  );
}

/** What waits in the draft, over the versions: nothing when it is the newest one. */
function DraftEntry({
  agentId,
  newestId,
  draftSpec,
  open,
  onOpen,
}: {
  agentId: string;
  newestId: string;
  draftSpec: AgentSpec;
  open: boolean;
  onOpen: () => void;
}) {
  const t = useTranslations("agents");
  const { version } = useAgentVersion(agentId, newestId);
  const changes = useMemo(
    () => (version ? specChanges(version.spec, draftSpec) : []),
    [version, draftSpec],
  );
  if (changes.length === 0) return null;
  return (
    <Entry dot="draft" open={open}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <p className="min-w-0 flex-1 basis-56 text-sm">
          <span className="font-medium">{t("draft")}</span>{" "}
          <span className="text-muted-foreground">
            {t("unpublishedChanges", { count: changes.length })}
          </span>
        </p>
        <Button size="sm" variant="outline" aria-expanded={open} onClick={onOpen}>
          {t("seeChanges")}
        </Button>
      </div>
      <DisclosureContent open={open}>
        <div className="pt-3">
          <ChangeList changes={changes} />
        </div>
      </DisclosureContent>
    </Entry>
  );
}

/**
 * Two specs as a unified diff.
 *
 * Diffed over YAML rather than JSON, because the diff is read, not parsed:
 * YAML drops the braces, quotes and commas, and it renders a multi-line
 * instruction as its actual lines - so editing one paragraph shows as that
 * paragraph, not as one endless string with `\n` in it. Keys are sorted at
 * serialization, so key order that moves between two dumps cannot show as a
 * change nobody made.
 */
export function SpecDiff({ before, after }: { before: AgentSpec; after: AgentSpec }) {
  const t = useTranslations("agents");
  return (
    <LineDiff
      before={specText(before)}
      after={specText(after)}
      identicalLabel={t("identicalNothingChanged")}
      unchangedLabel={(count) => t("unchangedLines", { count })}
      tooLongLabel={t("diffTooLong")}
    />
  );
}

/**
 * A spec as diffable text: YAML with its keys sorted, so a re-serialization is
 * not a diff, and with folding off, so a long line cannot reflow its neighbours
 * into changes.
 */
export function specText(value: unknown): string {
  return stringify(value, { sortMapEntries: true, lineWidth: 0 });
}
