"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { ExternalLink, LogOut, MessageSquare, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { PageHeader } from "@/components/dashboard/page-header";
import { ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useMeeting, useMeetingActions } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type { MeetingDetail } from "@/lib/meetings-api";
import { DeleteMeetingDialog } from "./delete-meeting-dialog";
import { FileRemovalNotice } from "./file-removal";
import { MeetingChat } from "./meeting-chat";
import { MeetingSide } from "./meeting-side";
import { MeetingStatusBadge, useMeetingName } from "./meeting-status";
import { MeetingSummary } from "./meeting-summary";
import { MeetingHistory } from "./meeting-history";
import { MeetingOwner } from "./meeting-owner";
import { MeetingPreparation } from "./meeting-preparation";
import { MeetingTranscript, type TranscriptFocus } from "./meeting-transcript";

/** One meeting (#2093): its summary and action items, transcript, chat, bot and people. */
export function MeetingPage({ id }: { id: string }) {
  const tc = useTranslations("common");
  const { meeting, transcript, chat, participants, summary, live } = useMeeting(id);
  const focus = useFocus();

  if (meeting.error) {
    return <ErrorState cta={{ label: tc("retry"), onClick: () => void meeting.refetch() }} />;
  }
  if (!meeting.data) return <LoadingState variant="skeleton-list" rows={4} className="p-5" />;
  return (
    <div className="flex flex-1 flex-col space-y-4">
      <MeetingHeader meeting={meeting.data} live={live} />
      {meeting.data.file_removal && <FileRemovalNotice removal={meeting.data.file_removal} />}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-4">
          <MeetingSummary meeting={meeting.data} summary={summary.data} live={live} />
          <MeetingChat messages={chat.data ?? []} />
          <MeetingTranscript
            // A link to another line opens the transcript on it afresh.
            key={focus ? `${focus.version}:${focus.line}` : "read"}
            meeting={meeting.data}
            transcript={transcript.data}
            focus={focus}
          />
          <MeetingHistory meeting={meeting.data} />
        </div>
        <div className="min-w-0 space-y-4">
          <MeetingSide meeting={meeting.data} participants={participants.data ?? []} />
          <MeetingPreparation meeting={meeting.data} />
          {meeting.data.owned && (
            <MeetingOwner
              meeting={meeting.data}
              proposedProjectId={summary.data?.proposed_project_id ?? null}
            />
          )}
        </div>
      </div>
    </div>
  );
}

/** The transcript line a link points at, as `?version=&line=` name it. */
function useFocus(): TranscriptFocus | null {
  const params = useSearchParams();
  const line = Number.parseInt(params.get("line") ?? "", 10);
  if (!Number.isInteger(line) || line < 0) return null;
  const version = Number.parseInt(params.get("version") ?? "", 10);
  return { line, version: Number.isInteger(version) && version > 0 ? version : null };
}

function MeetingHeader({ meeting, live }: { meeting: MeetingDetail; live: boolean }) {
  const t = useTranslations("meetings.page");
  const tm = useTranslations("meetings");
  const tErrors = useTranslations("errors");
  const name = useMeetingName();
  const router = useRouter();
  const { leave, ask } = useMeetingActions(meeting);
  const [deleting, setDeleting] = useState(false);
  const askAgent = async () => {
    try {
      const { conversation_id, agent_id } = await ask.mutateAsync();
      const params = new URLSearchParams({ id: conversation_id });
      if (agent_id) params.set("answerer", agent_id);
      router.push(`${ROUTES.CHAT}?${params.toString()}`);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };
  const leaveCall = async () => {
    try {
      await leave.mutateAsync();
      toast.success(t("left"));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };

  return (
    <>
      <PageHeader
        title={name(meeting)}
        breadcrumbs={[{ label: tm("title"), href: ROUTES.MEETINGS }, { label: name(meeting) }]}
        badges={<MeetingStatusBadge status={meeting.status} />}
        secondaryActions={
          <>
            <Button variant="outline" loading={ask.isPending} onClick={() => void askAgent()}>
              <MessageSquare className="h-4 w-4" />
              {t("ask")}
            </Button>
            <Button asChild variant="outline">
              <a href={meeting.url} target="_blank" rel="noreferrer">
                <ExternalLink className="h-4 w-4" />
                {t("openCall")}
              </a>
            </Button>
          </>
        }
        actions={
          meeting.owned &&
          (live ? (
            <Button
              variant="outline"
              loading={leave.isPending}
              disabled={meeting.stop_requested_at !== null}
              onClick={() => void leaveCall()}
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
      {deleting && <DeleteMeetingDialog meeting={meeting} onClose={() => setDeleting(false)} />}
    </>
  );
}
