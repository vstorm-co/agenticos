"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { ExternalLink, LogOut, MessageSquare, Trash2, VideoOff } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { PageHeader } from "@/components/dashboard/page-header";
import { ShareButton } from "@/components/sharing/share-resource-button";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import {
  Alert,
  AlertDescription,
  Button,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useMeeting, useMeetingActions, useMeetingOwner } from "@/hooks/use-meetings";
import { useUrlState } from "@/hooks/use-url-state";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type { MeetingDetail, Participant } from "@/lib/meetings-api";
import { formatDate } from "@/lib/utils";
import { DeleteMeetingDialog } from "./delete-meeting-dialog";
import { FileRemovalNotice } from "./file-removal";
import { MeetingChat } from "./meeting-chat";
import { MeetingAccess, MeetingContext, type MeetingOwnerActions } from "./meeting-context";
import { MeetingFiles } from "./meeting-files";
import { MeetingHistory } from "./meeting-history";
import { PlatformMark } from "./meeting-list";
import { MeetingPeople } from "./meeting-people";
import { MeetingStatusBadge, useMeetingName } from "./meeting-status";
import { MeetingSummary } from "./meeting-summary";
import { SendBotDialog } from "./send-bot-dialog";
import { MeetingTranscript, type TranscriptFocus } from "./meeting-transcript";

type Loaded = ReturnType<typeof useMeeting>;

const TABS = ["summary", "transcript", "chat", "files", "history"] as const;
type Tab = (typeof TABS)[number];

/**
 * One meeting (#2093), in one column: what it belongs to under its title, then its
 * summary, transcript, chat, files and history as tabs. A bot still in the call opens
 * on the transcript, and a link to a line opens the transcript on it.
 */
export function MeetingPage({ id }: { id: string }) {
  const tc = useTranslations("common");
  const loaded = useMeeting(id);
  const { meeting } = loaded;

  if (meeting.error) {
    return <ErrorState cta={{ label: tc("retry"), onClick: () => void meeting.refetch() }} />;
  }
  if (!meeting.data) return <LoadingState variant="skeleton-list" rows={4} className="p-5" />;
  return meeting.data.owned ? (
    <OwnedMeeting meeting={meeting.data} loaded={loaded} />
  ) : (
    <MeetingView meeting={meeting.data} loaded={loaded} owner={null} />
  );
}

/** What only the owner may read and change about the meeting, asked for only for them. */
function OwnedMeeting({ meeting, loaded }: { meeting: MeetingDetail; loaded: Loaded }) {
  const owner = useMeetingOwner(meeting);
  return <MeetingView meeting={meeting} loaded={loaded} owner={owner} />;
}

function MeetingView({
  meeting,
  loaded,
  owner,
}: {
  meeting: MeetingDetail;
  loaded: Loaded;
  owner: MeetingOwnerActions | null;
}) {
  const t = useTranslations("meetings.page");
  const { transcript, chat, participants, summary, live } = loaded;
  const focus = useFocus();
  const [param, setTab] = useUrlState("tab");
  const offered: readonly Tab[] = owner ? TABS : TABS.filter((tab) => tab !== "files");
  const tab: Tab =
    offered.find((value) => value === param) ?? (focus || live ? "transcript" : "summary");
  const messages = chat.data ?? [];
  const [retrying, setRetrying] = useState(false);
  const failedBeforeJoin =
    meeting.status === "failed" &&
    !meeting.joined_at &&
    meeting.transcript_lines === 0 &&
    meeting.current_summary === null;
  const noCall =
    failedBeforeJoin &&
    (tab === "summary" || tab === "transcript" || (tab === "chat" && !messages.length));
  const reason =
    meeting.leave_reason === "lobby_timeout"
      ? t("unanswered")
      : meeting.leave_reason === "denied"
        ? t("denied")
        : (meeting.error ?? undefined);

  return (
    <div className="flex min-w-0 flex-1 flex-col gap-4">
      <MeetingHeader
        owner={owner}
        meeting={meeting}
        live={live}
        participants={participants.data ?? []}
      />
      {meeting.file_removal && <FileRemovalNotice removal={meeting.file_removal} />}
      {meeting.error && !noCall && (
        <Alert variant="destructive">
          <AlertDescription>{meeting.error}</AlertDescription>
        </Alert>
      )}
      <Tabs value={tab} onValueChange={setTab} className="flex flex-col gap-4">
        <div className="flex min-w-0 flex-col-reverse gap-3 md:flex-row md:items-center">
          <TabsList className="md:flex-1">
            <TabsTrigger value="summary">{t("tabs.summary")}</TabsTrigger>
            <TabsTrigger value="transcript">
              {t("tabs.transcript")}
              <Count value={meeting.transcript_lines} />
            </TabsTrigger>
            <TabsTrigger value="chat">
              {t("tabs.chat")}
              <Count value={messages.length} />
            </TabsTrigger>
            {owner && (
              <TabsTrigger value="files">
                {t("tabs.files")}
                <Count value={owner.attachments.data?.length ?? 0} />
              </TabsTrigger>
            )}
            <TabsTrigger value="history">{t("tabs.history")}</TabsTrigger>
          </TabsList>
          <MeetingContext
            meeting={meeting}
            owner={owner}
            proposedProjectId={summary.data?.proposed_project_id ?? null}
          />
        </div>
        {noCall ? (
          <TabsContent value={tab}>
            <EmptyState
              icon={VideoOff}
              title={t("notJoined")}
              description={reason}
              cta={owner ? { label: t("resend"), onClick: () => setRetrying(true) } : undefined}
            />
          </TabsContent>
        ) : (
          <>
            <TabsContent value="summary">
              <MeetingSummary
                meeting={meeting}
                summary={summary.data}
                live={live}
                transcript={transcript.data}
                owner={owner}
              />
            </TabsContent>
            <TabsContent value="transcript">
              <MeetingTranscript
                // A link to another line opens the transcript on it afresh.
                key={focus ? `${focus.version}:${focus.line}` : "read"}
                meeting={meeting}
                transcript={transcript.data}
                focus={focus}
              />
            </TabsContent>
            <TabsContent value="chat">
              <MeetingChat messages={messages} />
            </TabsContent>
          </>
        )}
        {owner && (
          <TabsContent value="files">
            <MeetingFiles owner={owner} />
          </TabsContent>
        )}
        <TabsContent value="history">
          <MeetingHistory meeting={meeting} />
        </TabsContent>
      </Tabs>
      {retrying && owner && <SendBotDialog initial={meeting} onClose={() => setRetrying(false)} />}
    </div>
  );
}

function Count({ value }: { value: number }) {
  if (value === 0) return null;
  return <span className="text-muted-foreground ms-1.5 tabular-nums">{value}</span>;
}

/** The transcript line a link points at, as `?version=&line=` name it. */
function useFocus(): TranscriptFocus | null {
  const params = useSearchParams();
  const line = Number.parseInt(params.get("line") ?? "", 10);
  if (!Number.isInteger(line) || line < 0) return null;
  const version = Number.parseInt(params.get("version") ?? "", 10);
  return { line, version: Number.isInteger(version) && version > 0 ? version : null };
}

/** When the call was: its day, and the minutes the bot was in it, or since when it is. */
function useCallTime() {
  const t = useTranslations("meetings.page");
  const locale = useLocale();
  const time = (value: string) =>
    new Date(value).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
  return (meeting: MeetingDetail, live: boolean) => {
    const start = meeting.joined_at ?? meeting.created_at;
    const day = formatDate(start, locale);
    if (live) return t("since", { day, time: time(start) });
    return meeting.joined_at && meeting.ended_at
      ? `${day} · ${time(meeting.joined_at)}–${time(meeting.ended_at)}`
      : day;
  };
}

function MeetingHeader({
  meeting,
  live,
  participants,
  owner,
}: {
  owner: MeetingOwnerActions | null;
  meeting: MeetingDetail;
  live: boolean;
  participants: Participant[];
}) {
  const t = useTranslations("meetings.page");
  const tm = useTranslations("meetings");
  const tErrors = useTranslations("errors");
  const name = useMeetingName();
  const callTime = useCallTime();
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
  const platform =
    meeting.platform === "google_meet" || meeting.platform === "teams"
      ? tm(`platform.${meeting.platform}`)
      : null;

  return (
    <>
      <PageHeader
        title={name(meeting)}
        icon={<PlatformMark platform={meeting.platform} />}
        breadcrumbs={[{ label: tm("title"), href: ROUTES.MEETINGS }, { label: name(meeting) }]}
        badges={<MeetingStatusBadge status={meeting.status} />}
        descriptionMode="summary"
        description={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span>{[platform, callTime(meeting, live)].filter(Boolean).join(" · ")}</span>
            <MeetingPeople participants={participants} />
          </span>
        }
        secondaryActions={
          <>
            <Button loading={ask.isPending} onClick={() => void askAgent()}>
              <MessageSquare className="h-4 w-4" />
              {t("ask")}
            </Button>
            {owner && meeting.url && (
              <Button asChild variant="outline">
                <a href={meeting.url} target="_blank" rel="noreferrer">
                  <ExternalLink className="h-4 w-4" />
                  {t("openCall")}
                </a>
              </Button>
            )}
          </>
        }
        actions={
          owner && (
            <ShareButton name={name(meeting)} compact>
              <MeetingAccess owner={owner} id={meeting.id} />
            </ShareButton>
          )
        }
        menu={[
          owner &&
            live && {
              kind: "item",
              icon: LogOut,
              label: t("leave"),
              destructive: true,
              disabled: meeting.stop_requested_at !== null || leave.isPending,
              onSelect: () => void leaveCall(),
            },
          owner &&
            !live && {
              kind: "item",
              icon: Trash2,
              label: t("delete"),
              destructive: true,
              onSelect: () => setDeleting(true),
            },
        ]}
      />
      {deleting && <DeleteMeetingDialog meeting={meeting} onClose={() => setDeleting(false)} />}
    </>
  );
}
