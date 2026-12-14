"use client";

import { useState } from "react";
import { Building2, Lock, UserX } from "lucide-react";
import { useTranslations } from "next-intl";

import { Skeleton } from "@/components/ui/skeleton";
import {
  Button,
  EntityAvatar,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { useGroups, useMembers, useSharing } from "@/hooks";
import { useOrgStore } from "@/stores";
import type { SharingResourceType, Visibility } from "@/types/sharing";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { isShareableOwnedKind } from "@/lib/ownership";
import { AddShare } from "./add-share";
import { GrantRow } from "./grant-row";
import { TransferOwnerDialog } from "./transfer-owner-dialog";

interface SharingPanelProps {
  resourceType: SharingResourceType;
  resourceId: string;
  /**
   * Sharing is an edit: the server refuses it from anyone who could not change
   * the resource itself. The caller passes that decision in because which
   * permission it is depends on the resource type.
   */
  canManage: boolean;
  /**
   * Whether the caller may give "including data", a page's level above edit: the
   * server's answer for the page, so it is offered only to its owner or an Owner or Admin.
   */
  mayGrantEditData?: boolean;
  /** A page's data has no owner consent that would let it be shared; see `useSharing`. */
  onConsentRequired?: () => void;
}

/**
 * The two answers this product actually has.
 *
 * `team` is a third value the column accepts and the access rules understand,
 * and it means "anyone whose role reaches team resources" - a role scope with
 * no team behind it, because there is no such thing as a team here. Offering it
 * asked people to choose between a concept the product does not have and one it
 * does. It stays in the database and in `resolve_access` (rows already set to it
 * keep working, and the option below appears for them) but nothing new can be
 * set to it from here.
 */
const VISIBILITY_OPTIONS: {
  value: Visibility;
  /** Catalog key for this visibility's name; `<key>Reaches` says who it reaches. */
  words: string;
}[] = [
  { value: "private", words: "visibilityPrivate" },
  { value: "org", words: "visibilityOrg" },
];

/** Shown only for a row already set to it, so it can be seen and moved off. */
const LEGACY_TEAM = { value: "team" as Visibility, words: "visibilityTeam" };

/**
 * What a share actually reaches, per resource type.
 *
 * Sharing decides who can *pick* a resource in the Builder and who can change
 * it. It does not decide who benefits from it: an agent runs its bindings for
 * everyone who can run the agent, so a key or a collection bound into one is
 * used on behalf of people who cannot see it here. That is deliberate - an
 * agent is an artifact whose author decided what it may reach, and re-checking
 * per caller would make the same agent quietly answer worse for some people
 * than for others. It is also the single thing about this panel somebody would
 * get wrong, so it is written down where the decision is made.
 */
const RUNTIME_NOTE: Partial<Record<SharingResourceType, string>> = {
  secret: "secretRuntimeNote",
  collection: "collectionRuntimeNote",
  workflow: "workflowRuntimeNote",
  event_source: "eventSourceRuntimeNote",
};

/**
 * Who reaches one agent, skill, collection or vault secret - drawn the way a
 * document's share box is, because that is the one permission screen most
 * people have already learned.
 *
 * Three parts, top to bottom: add somebody, the people and groups who have
 * access (the owner first, then each share at its level), and the general
 * access that reaches everybody else. It used to be two cards of radio buttons
 * and paragraphs, which asked a reader to understand the model before they
 * could share one agent with one colleague.
 *
 * Parameterised by resource type rather than built for agents: the backend
 * generates the same endpoints per type, and a second copy of this panel would
 * drift from the first the day either one is fixed.
 */
export function SharingPanel({
  resourceType,
  resourceId,
  canManage,
  mayGrantEditData = false,
  onConsentRequired,
}: SharingPanelProps) {
  const t = useTranslations("sharing");
  const ts = useTranslations("states");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const tOwner = useTranslations("ownership");
  const [transferring, setTransferring] = useState(false);
  const activeOrgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const { members } = useMembers(activeOrgId);
  const { groups } = useGroups(activeOrgId);
  const { sharing, isLoading, error, refetch, share, revoke, setVisibility } = useSharing(
    resourceType,
    resourceId,
    { onConsentRequired },
  );

  const readFailure = error ? (
    <div role="alert" className="border-destructive/25 space-y-2 rounded-xl border p-3 text-sm">
      <p>{getErrorMessage(error, tErrors, t("failedLoadShares"))}</p>
      <Button type="button" variant="outline" onClick={() => void refetch()}>
        {tc("retry")}
      </Button>
    </div>
  ) : null;
  const accessRefused = error instanceof ApiError && [401, 403, 404].includes(error.status);
  if (error && (!sharing || accessRefused)) return readFailure;

  if (isLoading || !sharing)
    return (
      <div className="space-y-5" role="status" aria-label={ts("loading")}>
        {canManage && <Skeleton className="h-10 w-full" />}
        <section className="space-y-2" aria-hidden>
          <Skeleton className="h-5 w-32" />
          <ul className="divide-border divide-y rounded-xl border">
            {[0, 1, 2].map((person) => (
              <li key={person} className="flex items-center gap-3 px-3 py-2.5">
                <Skeleton className="size-8 shrink-0 rounded-full" />
                <Skeleton className="h-5 flex-1" />
                <Skeleton className="h-5 w-16" />
              </li>
            ))}
          </ul>
        </section>
        <section className="space-y-2" aria-hidden>
          <Skeleton className="h-5 w-32" />
          <Skeleton className="h-12 w-full" />
        </section>
      </div>
    );

  const shared = new Set(
    sharing.grants.map((grant) => grant.subject_user_id ?? grant.subject_group_id),
  );
  // The owner already has full access, and a grant to someone who is not a
  // member is refused by the server - so neither belongs in the picker.
  const memberCandidates = members.filter(
    (member) => !shared.has(member.user_id) && member.user_id !== sharing.owner_user_id,
  );
  const groupCandidates = groups.filter((group) => !shared.has(group.id));
  const owner = members.find((member) => member.user_id === sharing.owner_user_id);
  const runtimeNote = RUNTIME_NOTE[resourceType];
  const payloadNotice = resourceType === "workflow" || resourceType === "event_source";
  const audienceNotice = runtimeNote && (
    <p className="text-muted-foreground text-xs">{t(runtimeNote)}</p>
  );
  const options = [...VISIBILITY_OPTIONS, ...(sharing.visibility === "team" ? [LEGACY_TEAM] : [])];
  const current = options.find((option) => option.value === sharing.visibility) ?? options[0]!;
  const AccessIcon = sharing.visibility === "private" ? Lock : Building2;
  const transferable = sharing.may_change_owner === true && isShareableOwnedKind(resourceType);

  return (
    <div className="space-y-5">
      {readFailure}
      {payloadNotice && audienceNotice}
      {canManage && (
        <AddShare
          resourceType={resourceType}
          mayGrantEditData={mayGrantEditData}
          members={memberCandidates}
          groups={groupCandidates}
          pending={share.isPending}
          onShare={(input) => share.mutate(input)}
        />
      )}

      <section className="space-y-2">
        <h3 className="text-sm font-medium">{t("peopleWithAccess")}</h3>
        <ul className="divide-border divide-y rounded-xl border">
          {(owner || transferable) && (
            <li className="flex items-center gap-3 px-3 py-2.5">
              {owner ? (
                <EntityAvatar
                  seed={owner.user_id}
                  name={owner.full_name || owner.email}
                  imageSrc={`/api/users/avatar/${owner.user_id}`}
                  className="size-8 shrink-0"
                  ariaHidden
                />
              ) : (
                <span className="bg-muted flex size-8 shrink-0 items-center justify-center rounded-full">
                  <UserX className="size-4" aria-hidden />
                </span>
              )}
              <span className="min-w-0 flex-1 truncate text-sm">
                {owner ? owner.full_name || owner.email : tOwner("noOwner")}
              </span>
              <span className="text-muted-foreground px-2.5 text-sm">{t("owner")}</span>
              {transferable && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  aria-label={tOwner("transferAria")}
                  onClick={() => setTransferring(true)}
                >
                  {tOwner("transfer")}
                </Button>
              )}
            </li>
          )}
          {sharing.grants.map((grant) => (
            <GrantRow
              key={grant.id}
              resourceType={resourceType}
              grant={grant}
              mayGrantEditData={mayGrantEditData}
              fullName={
                members.find((member) => member.user_id === grant.subject_user_id)?.full_name
              }
              groupIcon={groups.find((group) => group.id === grant.subject_group_id)?.icon ?? null}
              canManage={canManage}
              revoking={revoke.isPending}
              onShare={(input) => share.mutate(input)}
              onRevoke={(subject) => revoke.mutate(subject)}
            />
          ))}
          {!owner && !transferable && sharing.grants.length === 0 && (
            <li className="text-muted-foreground px-3 py-2.5 text-sm">
              {t("notSharedWithAnyone")}
            </li>
          )}
        </ul>
      </section>

      <section className="space-y-2">
        <h3 className="text-sm font-medium">{t("generalAccess")}</h3>
        <div className="flex items-start gap-3 rounded-xl border px-3 py-2.5">
          <span className="bg-muted flex size-8 shrink-0 items-center justify-center rounded-full">
            <AccessIcon className="size-4" aria-hidden />
          </span>
          <div className="min-w-0 flex-1">
            <Select
              value={sharing.visibility}
              disabled={!canManage || setVisibility.isPending}
              onValueChange={(value) => setVisibility.mutate(value as Visibility)}
            >
              <SelectTrigger
                aria-label={t("generalAccess")}
                className="touch-hit -ml-2.5 h-10 w-auto gap-1.5 border-transparent bg-transparent px-2.5 font-medium shadow-none"
              >
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {options.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {t(option.words)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="text-muted-foreground text-xs">
              {resourceType === "workflow" && sharing.visibility === "private"
                ? t("workflowPrivateReaches")
                : t(`${current.words}Reaches`, { resource: resourceType })}
            </p>
          </div>
        </div>
      </section>

      {!payloadNotice && audienceNotice}
      {transferable && transferring && (
        <TransferOwnerDialog
          target={{ kind: resourceType, id: resourceId }}
          ownerId={sharing.owner_user_id}
          open
          onOpenChange={setTransferring}
        />
      )}
    </div>
  );
}
