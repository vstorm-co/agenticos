"use client";

import { ArrowRight, Building2, Workflow } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { AgentFace } from "@/components/dashboard/agent-face";
import { GroupIcon } from "@/components/groups/group-icon";
import { levelOptions } from "@/components/sharing/grants";
import { Badge, EntityAvatar } from "@/components/ui";
import { useMembers, useWorkflow } from "@/hooks";
import { useGroups } from "@/hooks/use-groups";
import { useRoleLabel } from "@/hooks/use-permissions";
import type { ApprovalKind } from "@/lib/approval-card";
import { writtenOut } from "@/lib/hidden-characters";
import { SHARED_TYPES } from "@/lib/shared-resources";
import { useOrgStore } from "@/stores";
import type { ActionRequest } from "@/types";
import type { GrantLevel } from "@/types/sharing";

import { useShared } from "./result-cards/access-result";

function text(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/** One person or thing the call is about, with what it gets on the right. */
function SubjectRow({
  mark,
  name,
  detail,
  outcome,
}: {
  mark: ReactNode;
  name: ReactNode;
  detail?: ReactNode;
  outcome?: ReactNode;
}) {
  return (
    <div className="flex min-w-0 items-center gap-3 py-2">
      {mark}
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium wrap-anywhere">{name}</p>
        {detail && <p className="text-muted-foreground text-[13px] wrap-anywhere">{detail}</p>}
      </div>
      {outcome && (
        <Badge variant="secondary" className="capitalize">
          {outcome}
        </Badge>
      )}
    </div>
  );
}

function PersonMark({ id, name, known }: { id: string; name: string; known: boolean }) {
  return (
    <EntityAvatar
      seed={id}
      name={name}
      imageSrc={known ? `/api/users/avatar/${id}` : undefined}
      className="size-9"
      ariaHidden
    />
  );
}

function useMember(id: string | null) {
  const orgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const { members } = useMembers(orgId);
  return members.find((member) => member.user_id === id);
}

/** An invitation as one question, for a list where several stand under each other. */
export function InviteQuestion({ args }: { args: Record<string, unknown> }) {
  const t = useTranslations("chat.approvals");
  const roleLabel = useRoleLabel();
  return t("invite.askNamed", {
    email: writtenOut(String(args.email)),
    role: roleLabel(invitedRole(args)),
  });
}

/** The tool's own default: an invitation without a role is a member's. */
function invitedRole(args: Record<string, unknown>): string {
  return text(args.role) ?? "member";
}

function Invited({ args }: { args: Record<string, unknown> }) {
  const roleLabel = useRoleLabel();
  const email = writtenOut(String(args.email));
  return (
    <SubjectRow
      mark={<PersonMark id={email} name={email} known={false} />}
      // A narrow card breaks the address at its @, not inside a word.
      name={
        <bdi>
          {email.slice(0, email.indexOf("@") + 1)}
          <wbr />
          {email.slice(email.indexOf("@") + 1)}
        </bdi>
      }
      outcome={roleLabel(invitedRole(args))}
    />
  );
}

function RoleChange({ args, fallback }: { args: Record<string, unknown>; fallback: ReactNode }) {
  const roleLabel = useRoleLabel();
  const member = useMember(text(args.user_id));
  if (!member) return fallback;
  const name = member.full_name || member.email;
  return (
    <SubjectRow
      mark={<PersonMark id={member.user_id} name={name} known />}
      name={name}
      detail={member.full_name ? member.email : undefined}
      outcome={
        <span className="flex items-center gap-1.5">
          {roleLabel(member.role)}
          <ArrowRight className="size-3.5" aria-hidden />
          {roleLabel(String(args.role))}
        </span>
      }
    />
  );
}

/** Who gets into what, once both the resource and the person are ones this reader can name. */
function Shared({ args, fallback }: { args: Record<string, unknown>; fallback: ReactNode }) {
  const t = useTranslations("chat.approvals");
  const words = useTranslations("sharing");
  const orgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const type = SHARED_TYPES[String(args.kind)];
  const { name } = useShared(type ? { type, id: String(args.resource_id) } : null);
  const member = useMember(text(args.user_id));
  const { groups } = useGroups(orgId);
  const group = groups.find((candidate) => candidate.id === args.group_id);
  const who = member ? member.full_name || member.email : group?.name;
  if (!type || !name || !who) return fallback;
  const level = (text(args.level) ?? "read") as GrantLevel;
  const option = levelOptions(type, level).find(({ value }) => value === level);
  return (
    <SubjectRow
      mark={
        member ? (
          <PersonMark id={member.user_id} name={who} known />
        ) : (
          <GroupIcon icon={group?.icon ?? null} className="size-9 rounded-full" />
        )
      }
      name={who}
      detail={t("reaches", { name })}
      outcome={option ? words(option.words) : level}
    />
  );
}

function Visibility({ args, fallback }: { args: Record<string, unknown>; fallback: ReactNode }) {
  const words = useTranslations("chat.resultCards.audience");
  const type = SHARED_TYPES[String(args.kind)];
  const { name } = useShared(type ? { type, id: String(args.resource_id) } : null);
  const reach = args.visibility;
  if (!type || !name || (reach !== "private" && reach !== "team" && reach !== "org"))
    return fallback;
  return (
    <SubjectRow
      mark={
        <span className="bg-muted text-foreground/70 grid size-9 shrink-0 place-items-center rounded-lg">
          <Building2 className="size-4.5" aria-hidden />
        </span>
      }
      name={name}
      detail={words(reach)}
    />
  );
}

function PublishedWorkflow({
  args,
  fallback,
}: {
  args: Record<string, unknown>;
  fallback: ReactNode;
}) {
  const { workflow } = useWorkflow(String(args.workflow_id));
  if (!workflow) return fallback;
  return (
    <SubjectRow
      mark={
        <span className="bg-muted text-foreground/70 grid size-9 shrink-0 place-items-center rounded-lg">
          <Workflow className="size-4.5" aria-hidden />
        </span>
      }
      name={workflow.name}
      detail={text(args.release_note) && writtenOut(String(args.release_note))}
    />
  );
}

/**
 * What a platform call is about, in names: the people an invitation goes to, who
 * gets into what, the agent that would go live.
 *
 * Every name is read as the person looking, never taken from the call. Where one
 * cannot be read, `fallback` shows the call as it was sent, so a card never asks
 * about "an agent" nobody can identify.
 */
export function ApprovalSubject({
  kind,
  action,
  fallback,
}: {
  kind: ApprovalKind;
  action: ActionRequest;
  fallback: ReactNode;
}) {
  const args = action.args ?? {};
  switch (kind) {
    case "invite":
      return <Invited args={args} />;
    case "role":
      return <RoleChange args={args} fallback={fallback} />;
    case "share":
      return <Shared args={args} fallback={fallback} />;
    case "visibility":
      return <Visibility args={args} fallback={fallback} />;
    case "publishWorkflow":
      return <PublishedWorkflow args={args} fallback={fallback} />;
    case "publishAgent":
      // The name the server resolved when it parked the call, as the run's person.
      return action.context?.agent ? (
        <SubjectRow
          mark={<AgentFace agentId={String(args.agent_id)} className="size-9 shrink-0" />}
          name={action.context.agent}
          detail={text(args.note) && writtenOut(String(args.note))}
        />
      ) : (
        fallback
      );
    case "publicLink":
      return fallback;
  }
}
