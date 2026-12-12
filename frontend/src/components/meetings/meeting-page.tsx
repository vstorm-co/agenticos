"use client";

import { useState } from "react";
import { ExternalLink, LogOut, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { PageHeader } from "@/components/dashboard/page-header";
import { ErrorState, LoadingState } from "@/components/states";
import { Button, ConfirmDialog } from "@/components/ui";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useMeeting, useMeetingActions } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type { MeetingDetail } from "@/lib/meetings-api";
import { MeetingChat } from "./meeting-chat";
import { MeetingSide } from "./meeting-side";
import { MeetingStatusBadge, useMeetingName } from "./meeting-status";
import { MeetingSummary } from "./meeting-summary";
import { MeetingTranscript } from "./meeting-transcript";

/** One meeting (#2093): its summary and action items, transcript, chat, bot and people. */
export function MeetingPage({ id }: { id: string }) {
  const tc = useTranslations("common");
  const { meeting, transcript, chat, participants, summary, live } = useMeeting(id);

  if (meeting.error) {
    return <ErrorState cta={{ label: tc("retry"), onClick: () => void meeting.refetch() }} />;
  }
  if (!meeting.data) return <LoadingState variant="skeleton-list" rows={4} className="p-5" />;
  return (
    <div className="flex flex-1 flex-col space-y-4">
      <MeetingHeader meeting={meeting.data} live={live} />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-4">
          <MeetingSummary meeting={meeting.data} summary={summary.data} live={live} />
          <MeetingChat messages={chat.data ?? []} />
          <MeetingTranscript transcript={transcript.data} />
        </div>
        <MeetingSide meeting={meeting.data} participants={participants.data ?? []} />
      </div>
    </div>
  );
}

function MeetingHeader({ meeting, live }: { meeting: MeetingDetail; live: boolean }) {
  const t = useTranslations("meetings.page");
  const tm = useTranslations("meetings");
  const tErrors = useTranslations("errors");
  const router = useRouter();
  const name = useMeetingName();
  const { leave, remove } = useMeetingActions(meeting);
  const [deleting, setDeleting] = useState(false);
  const act = async (work: () => Promise<unknown>, done: string) => {
    try {
      await work();
      toast.success(done);
      return true;
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
      return false;
    }
  };

  return (
    <>
      <PageHeader
        title={name(meeting)}
        breadcrumbs={[{ label: tm("title"), href: ROUTES.MEETINGS }, { label: name(meeting) }]}
        badges={<MeetingStatusBadge status={meeting.status} />}
        secondaryActions={
          <Button asChild variant="outline">
            <a href={meeting.url} target="_blank" rel="noreferrer">
              <ExternalLink className="h-4 w-4" />
              {t("openCall")}
            </a>
          </Button>
        }
        actions={
          meeting.owned &&
          (live ? (
            <Button
              variant="outline"
              loading={leave.isPending}
              disabled={meeting.stop_requested_at !== null}
              onClick={() => void act(() => leave.mutateAsync(), t("left"))}
            >
              <LogOut className="h-4 w-4" />
              {t("leave")}
            </Button>
          ) : (
            <Button variant="outline" onClick={() => setDeleting(true)}>
              <Trash2 className="h-4 w-4" />
              {t("delete")}
            </Button>
          ))
        }
      />
      {deleting && (
        <ConfirmDialog
          open
          onOpenChange={() => setDeleting(false)}
          title={t("deleteTitle")}
          description={t("deleteBody")}
          confirmLabel={t("delete")}
          destructive
          loading={remove.isPending}
          onConfirm={async () => {
            if (await act(() => remove.mutateAsync(), t("deleted"))) router.push(ROUTES.MEETINGS);
          }}
        />
      )}
    </>
  );
}
