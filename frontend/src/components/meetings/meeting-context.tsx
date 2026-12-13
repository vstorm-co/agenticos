"use client";

import { useState, type ReactNode } from "react";
import { ChevronDown, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  Button,
  IconButton,
  Label,
  NativeSelect,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Switch,
} from "@/components/ui";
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
 * What the meeting belongs to, under its title: its project, its series and who reads
 * it. Each is a chip; for the meeting's owner the chip opens what changes it.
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
    <div className="flex flex-wrap gap-2">
      <ProjectChip meeting={meeting} owner={owner} proposedProjectId={proposedProjectId} />
      {meeting.series_id && <SeriesChip owner={owner} />}
      {owner && <SharingChip owner={owner} />}
    </div>
  );
}

function Chip({
  label,
  value,
  open,
  children,
}: {
  label: string;
  value: ReactNode;
  /** What the chip opens; a chip without it only says. */
  open?: ReactNode;
}) {
  const face = (
    <>
      <span className="text-muted-foreground">{label}</span>
      <span className="font-medium">{value}</span>
    </>
  );
  const style =
    "border-border bg-card inline-flex h-8 max-w-full items-center gap-1.5 rounded-full border px-3 text-sm";
  if (!open) return <span className={style}>{face}</span>;
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button type="button" className={`${style} hover:bg-muted transition-colors`}>
          {face}
          <ChevronDown className="text-muted-foreground size-3.5" aria-hidden />
        </button>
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
    return meeting.project_id ? <Chip label={t("project")} value={name} /> : null;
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

function SharingChip({ owner }: { owner: MeetingOwnerActions }) {
  const t = useTranslations("meetings.owner");
  const act = useAct();
  const shares = owner.shares.data ?? [];
  const proposal = owner.proposal.data ?? [];
  const busy = owner.share.isPending || owner.unshare.isPending;
  const names = shares.map((share) => share.full_name ?? share.email);

  return (
    <Chip
      label={t("sharing")}
      value={
        names.length === 0
          ? t("nobody")
          : names.length <= 2
            ? names.join(", ")
            : t("people", { count: names.length })
      }
      open={
        <>
          {shares.length === 0 ? (
            <p className="text-muted-foreground">{t("notShared")}</p>
          ) : (
            <ul className="space-y-1">
              {shares.map((share) => (
                <li key={share.user_id} className="flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate">{share.full_name ?? share.email}</span>
                  <IconButton
                    size="icon-sm"
                    aria-label={t("unshare", { name: share.full_name ?? share.email })}
                    disabled={busy}
                    onClick={() => void act(() => owner.unshare.mutateAsync(share.user_id))}
                  >
                    <X />
                  </IconButton>
                </li>
              ))}
            </ul>
          )}
          {proposal.length > 0 && (
            <section className="space-y-1">
              <h3 className="text-muted-foreground text-xs">{t("recognized")}</h3>
              <ul className="space-y-1">
                {proposal.map((person) => (
                  <li key={person.user_id} className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate">
                      {person.full_name ?? person.email}
                    </span>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy}
                      onClick={() => void act(() => owner.share.mutateAsync(person.user_id))}
                    >
                      {t("share")}
                    </Button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      }
    />
  );
}
