"use client";

import { useTranslations } from "next-intl";
import { Building2, EyeOff, Users } from "lucide-react";

import { GroupIcon } from "@/components/groups/group-icon";
import { levelOptions, subjectLabel, subjectOf } from "@/components/sharing/grants";
import { ShareResourceButton } from "@/components/sharing/share-resource-button";
import { Badge, EntityAvatar } from "@/components/ui";
import { useAgent, useMembers, useSharing, useSkill, useTable, useWorkflow } from "@/hooks";
import { useGroups } from "@/hooks/use-groups";
import type { SharedResource } from "@/lib/shared-resources";
import { useOrgStore } from "@/stores";
import type { GrantLevel, ResourceSharing } from "@/types/sharing";
import {
  ResultCard,
  ResultFooter,
  ResultHeader,
  ResultMark,
  ResultRow,
  ResultRows,
} from "./result-card";
import { ResultGate } from "./result-gate";

const SHOWN = 6;

/** What the resource is called and whether this reader may change its access. */
export function useShared(resource: Pick<SharedResource, "type" | "id"> | null): {
  name: string | null;
  canManage: boolean;
} {
  const type = resource?.type;
  const id = resource?.id ?? null;
  const { agent } = useAgent(type === "agent" ? id : null);
  const { table } = useTable(type === "table" ? id : null);
  const { workflow } = useWorkflow(type === "workflow" ? id : null);
  const { skill } = useSkill(type === "skill" ? id : null);
  if (agent) return { name: agent.name, canManage: agent.can_edit === true };
  if (table) return { name: table.name, canManage: table.can_manage };
  if (workflow) return { name: workflow.name, canManage: workflow.can_edit };
  if (skill) return { name: skill.name, canManage: skill.can_edit === true };
  return { name: null, canManage: false };
}

/** Who can reach something after the turn changed its access, with whoever is new marked. */
export function AccessResult({ resource }: { resource: SharedResource }) {
  const { sharing, isLoading, error, refetch } = useSharing(resource.type, resource.id);
  const { name, canManage } = useShared(resource);
  return (
    <ResultGate data={sharing} isLoading={isLoading} error={error} retry={refetch} title={name}>
      {(loaded) => (
        <AccessCard resource={resource} sharing={loaded} name={name} canManage={canManage} />
      )}
    </ResultGate>
  );
}

function AccessCard({
  resource,
  sharing,
  name,
  canManage,
}: {
  resource: SharedResource;
  sharing: ResourceSharing;
  name: string | null;
  canManage: boolean;
}) {
  const t = useTranslations("chat.resultCards");
  const words = useTranslations("sharing");
  const orgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const { members } = useMembers(orgId);
  const { groups } = useGroups(orgId);
  const title = name ? t("access.title", { name }) : t("access.untitled");
  const person = (id: string) => members.find((member) => member.user_id === id);
  const owner = sharing.owner_user_id ? person(sharing.owner_user_id) : undefined;
  const isNew = (id: string) => resource.subjects.includes(id);
  // The turn's own change first: past six rows it would otherwise be the one cut.
  const grants = [...sharing.grants].sort(
    (a, b) => Number(isNew(subjectOf(b).id)) - Number(isNew(subjectOf(a).id)),
  );
  const levelWord = (level: GrantLevel) => {
    const option = levelOptions(resource.type, level).find(({ value }) => value === level);
    return words(option?.words ?? "levelRead");
  };
  const Reach = sharing.visibility === "private" ? EyeOff : Building2;

  return (
    <ResultCard label={title}>
      <ResultHeader
        mark={<ResultMark icon={Users} />}
        title={title}
        subtitle={t("access.count", { count: sharing.grants.length + (owner ? 1 : 0) })}
        action={
          canManage && name ? (
            <ShareResourceButton
              resourceType={resource.type}
              resourceId={resource.id}
              name={name}
              canManage
              className="h-8.5 text-[13px]"
            />
          ) : undefined
        }
      />
      <ResultRows>
        {owner && (
          <ResultRow>
            <EntityAvatar
              seed={owner.user_id}
              name={owner.full_name || owner.email}
              imageSrc={`/api/users/avatar/${owner.user_id}`}
              className="size-7"
              ariaHidden
            />
            <span className="min-w-0 flex-1 truncate">{owner.full_name || owner.email}</span>
            <span className="text-muted-foreground text-[13px]">{words("owner")}</span>
          </ResultRow>
        )}
        {grants.slice(0, SHOWN).map((grant) => {
          const subject = subjectOf(grant);
          const member = subject.kind === "user" ? person(subject.id) : undefined;
          const group =
            subject.kind === "group"
              ? groups.find((candidate) => candidate.id === subject.id)
              : undefined;
          const label = member?.full_name || subjectLabel(grant);
          return (
            <ResultRow key={grant.id}>
              {subject.kind === "group" ? (
                <GroupIcon icon={group?.icon ?? null} className="size-7 rounded-full" />
              ) : (
                <EntityAvatar
                  seed={subject.id}
                  name={label}
                  imageSrc={`/api/users/avatar/${subject.id}`}
                  className="size-7"
                  ariaHidden
                />
              )}
              <span className="flex min-w-0 flex-1 items-center gap-2">
                <span className="truncate">{label}</span>
                {isNew(subject.id) && <Badge variant="success">{t("access.new")}</Badge>}
              </span>
              <span className="text-muted-foreground text-[13px] whitespace-nowrap">
                {levelWord(grant.level)}
              </span>
            </ResultRow>
          );
        })}
      </ResultRows>
      <ResultFooter>
        <Reach className="text-muted-foreground size-4 shrink-0" aria-hidden />
        <span className="text-muted-foreground min-w-0 flex-1 text-[13px]">
          {grants.length > SHOWN && `${t("access.more", { count: grants.length - SHOWN })} `}
          {t(`audience.${sharing.visibility}`)}
        </span>
      </ResultFooter>
    </ResultCard>
  );
}
