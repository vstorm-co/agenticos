"use client";

import { useState, type ReactNode } from "react";
import { ChevronDown, Folder, Repeat } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  Button,
  Label,
  NativeSelect,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Switch,
} from "@/components/ui";
import { useMembers } from "@/hooks";
import { useAuthStore, useOrgStore } from "@/stores";
import { MemberIdentity, displayName } from "@/components/orgs/member-identity";
import { PeopleAccess } from "@/components/sharing/people-access";
import { ShareLinkField } from "@/components/sharing/share-link-field";
import { ROUTES } from "@/lib/constants";
import { useMeetingOwner } from "@/hooks/use-meetings";
import { useProjects } from "@/hooks/use-projects";
import { getErrorMessage } from "@/lib/api-error";
import type { MeetingDetail } from "@/lib/meetings-api";

export type MeetingOwnerActions = ReturnType<typeof useMeetingOwner>;

/** Run an owner's change, saying why it was refused when it was. */
export function useAct() {
  const tErrors = useTranslations("errors");
  return async (action: () => Promise<unknown>, done?: string) => {
    try {
      await action();
      if (done) toast.success(done);
      return true;
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
      return false;
    }
  };
}

/**
 * What the meeting belongs to, under its title: its project and its series. Each is a chip; for the meeting's owner the chip opens what changes it.
 */
export function MeetingContext({
  meeting,
  owner,
  proposedProjectId,
}: {
  meeting: MeetingDetail;
  owner: MeetingOwnerActions | null;
  proposedProjectId: string | null;
}) {
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2 empty:hidden md:max-w-[42%] md:justify-end">
      <ProjectChip meeting={meeting} owner={owner} proposedProjectId={proposedProjectId} />
      {meeting.series_id && <SeriesChip owner={owner} />}
    </div>
  );
}

function Chip({
  icon: Icon,
  label,
  value,
  open,
}: {
  icon: typeof Folder;
  label: string;
  value: ReactNode;
  /** What the chip opens; a chip without it only says. */
  open?: ReactNode;
}) {
  const face = (
    <>
      <Icon className="text-muted-foreground size-4" aria-hidden />
      <span className="sr-only">{label} </span>
      <span className="truncate">{value}</span>
    </>
  );
  if (!open)
    return (
      <span className="text-muted-foreground inline-flex max-w-full items-center gap-1.5 text-sm">
        {face}
      </span>
    );
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button type="button" variant="outline" size="sm" className="max-w-full">
          {face}
          <ChevronDown className="text-muted-foreground size-3.5" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 space-y-3 text-sm">
        {open}
      </PopoverContent>
    </Popover>
  );
}

function ProjectChip({
  meeting,
  owner,
  proposedProjectId,
}: {
  meeting: MeetingDetail;
  owner: MeetingOwnerActions | null;
  proposedProjectId: string | null;
}) {
  const t = useTranslations("meetings.owner");
  const act = useAct();
  const { projects } = useProjects({ limit: 100 });
  const [remember, setRemember] = useState(false);
  const current = projects.find((project) => project.id === meeting.project_id);
  const suggested =
    proposedProjectId && proposedProjectId !== meeting.project_id
      ? projects.find((project) => project.id === proposedProjectId)
      : undefined;
  const name = current?.name ?? (meeting.project_id ? t("currentProject") : t("noProject"));
  if (!owner) {
    return meeting.project_id ? <Chip icon={Folder} label={t("project")} value={name} /> : null;
  }
  const busy = owner.change.isPending;
  const move = (projectId: string | null) =>
    act(() =>
      owner.change.mutateAsync({
        project_id: projectId,
        remember_project_for_series: remember && meeting.series_id !== null,
      }),
    );

  return (
    <Chip
      icon={Folder}
      label={t("project")}
      value={name}
      open={
        <>
          <NativeSelect
            aria-label={t("project")}
            value={meeting.project_id ?? ""}
            disabled={busy}
            onChange={(event) => void move(event.target.value || null)}
          >
            <option value="">{t("noProject")}</option>
            {meeting.project_id && !current && (
              <option value={meeting.project_id}>{t("currentProject")}</option>
            )}
            {projects.map((project) => (
              <option key={project.id} value={project.id}>
                {project.name}
              </option>
            ))}
          </NativeSelect>
          {suggested && (
            <div className="flex items-center gap-2">
              <p className="min-w-0 flex-1">{t("suggested", { name: suggested.name })}</p>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => void move(suggested.id)}
              >
                {t("accept")}
              </Button>
            </div>
          )}
          {meeting.series_id && (
            <div className="flex items-center gap-2">
              <Switch id="meeting-remember" checked={remember} onCheckedChange={setRemember} />
              <Label htmlFor="meeting-remember" className="font-normal">
                {t("rememberForSeries")}
              </Label>
            </div>
          )}
        </>
      }
    />
  );
}

function SeriesChip({ owner }: { owner: MeetingOwnerActions | null }) {
  const t = useTranslations("meetings.owner");
  const act = useAct();
  return (
    <Chip
      icon={Repeat}
      label={t("series")}
      value={t("recurring")}
      open={
        owner && (
          <>
            <p className="text-muted-foreground">{t("inSeries")}</p>
            <Button
              size="sm"
              variant="outline"
              disabled={owner.change.isPending}
              onClick={() => void act(() => owner.change.mutateAsync({ leave_series: true }))}
            >
              {t("leaveSeries")}
            </Button>
          </>
        )
      }
    />
  );
}

/** Direct, read-only shares. The internal URL grants no access of its own. */
export function MeetingAccess({ owner, id }: { owner: MeetingOwnerActions; id: string }) {
  const t = useTranslations("meetings.owner");
  const tc = useTranslations("common");
  const chat = useTranslations("chat");
  const ts = useTranslations("sharing");
  const orgId = useOrgStore((s) => s.activeOrgId);
  const self = useAuthStore((s) => s.user?.id);
  const { members, error, fetchMembers } = useMembers(orgId ?? "");
  const act = useAct();
  const shared = owner.shares.data ?? [];
  const excluded = new Set([self, ...shared.map((person) => person.user_id)]);
  const candidates = members.filter((person) => !excluded.has(person.user_id));
  const recognized = (owner.proposal.data ?? []).filter((person) => !excluded.has(person.user_id));
  const busy = owner.share.isPending || owner.unshare.isPending;
  const share = (id: string) => act(() => owner.share.mutateAsync(id));
  const link = new URL(`${ROUTES.MEETINGS}/${id}`, window.location.origin);
  if (orgId) link.searchParams.set("org", orgId);
  const view = <span className="text-muted-foreground px-2 text-sm">{chat("view")}</span>;
  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <ShareLinkField label={chat("copyShareLink")} url={link.toString()} />
        <p className="text-muted-foreground text-sm">{t("restrictedLink")}</p>
      </div>
      <PeopleAccess
        scope={ts("share")}
        level={view}
        candidates={candidates}
        isSharing={busy}
        busy={busy}
        onAdd={share}
        isLoading={owner.shares.isLoading}
        membersError={Boolean(error)}
        retryMembers={() => void fetchMembers()}
        error={
          owner.shares.error && (
            <div role="alert" className="text-destructive text-sm">
              {ts("failedLoadShares")}{" "}
              <Button variant="ghost" size="sm" onClick={() => void owner.shares.refetch()}>
                {tc("retry")}
              </Button>
            </div>
          )
        }
        people={shared.map((person) => ({
          id: person.user_id,
          person: members.find((m) => m.user_id === person.user_id) ?? person,
          access: view,
          revokeLabel: t("unshare", { name: displayName(person) }),
          revoke: () => void act(() => owner.unshare.mutateAsync(person.user_id)),
          revoking: owner.unshare.isPending && owner.unshare.variables === person.user_id,
        }))}
      >
        {recognized.length > 0 && owner.shares.data && !owner.shares.error && (
          <section className="space-y-2">
            <h3 className="text-sm font-medium">{t("recognized")}</h3>
            <ul className="divide-border max-h-52 divide-y overflow-y-auto rounded-xl border">
              {recognized.map((person) => (
                <li key={person.user_id} className="flex items-center gap-3 px-3 py-2">
                  <MemberIdentity member={person} className="flex-1" />
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    onClick={() => void share(person.user_id)}
                  >
                    {ts("share")}
                  </Button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </PeopleAccess>
    </div>
  );
}
