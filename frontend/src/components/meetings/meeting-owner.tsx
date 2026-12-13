"use client";

import { useState } from "react";
import { X } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  FormField,
  IconButton,
  Input,
  Label,
  NativeSelect,
  Switch,
  Textarea,
} from "@/components/ui";
import { useMeetingOwner } from "@/hooks/use-meetings";
import { useProjects } from "@/hooks/use-projects";
import { getErrorMessage } from "@/lib/api-error";
import type { MeetingAssistant, MeetingDetail } from "@/lib/meetings-api";

type Owner = ReturnType<typeof useMeetingOwner>;

/**
 * What only the meeting's owner decides (#2093): its project and series, who reads
 * it, the notes the assistant reads with it, and the instructions it follows.
 */
export function MeetingOwner({
  meeting,
  proposedProjectId,
}: {
  meeting: MeetingDetail;
  proposedProjectId: string | null;
}) {
  const owner = useMeetingOwner(meeting);
  return (
    <>
      <ProjectCard meeting={meeting} owner={owner} proposedProjectId={proposedProjectId} />
      <SharingCard owner={owner} />
      <NotesCard owner={owner} />
      <AssistantCard owner={owner} />
    </>
  );
}

/** Run an owner's change, saying why it was refused when it was. */
function useAct() {
  const tErrors = useTranslations("errors");
  return async (action: () => Promise<unknown>, done?: string) => {
    try {
      await action();
      if (done) toast.success(done);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };
}

function ProjectCard({
  meeting,
  owner,
  proposedProjectId,
}: {
  meeting: MeetingDetail;
  owner: Owner;
  proposedProjectId: string | null;
}) {
  const t = useTranslations("meetings.owner");
  const act = useAct();
  const { projects } = useProjects({ limit: 100 });
  const [remember, setRemember] = useState(false);
  const busy = owner.change.isPending;
  const suggested =
    proposedProjectId && proposedProjectId !== meeting.project_id
      ? projects.find((project) => project.id === proposedProjectId)
      : undefined;
  const move = (projectId: string | null) =>
    act(() =>
      owner.change.mutateAsync({
        project_id: projectId,
        remember_project_for_series: remember && meeting.series_id !== null,
      }),
    );

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("project")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <NativeSelect
          aria-label={t("project")}
          value={meeting.project_id ?? ""}
          disabled={busy}
          onChange={(event) => void move(event.target.value || null)}
        >
          <option value="">{t("noProject")}</option>
          {meeting.project_id && !projects.some((project) => project.id === meeting.project_id) && (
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
          <>
            <div className="flex items-center gap-2">
              <Switch id="meeting-remember" checked={remember} onCheckedChange={setRemember} />
              <Label htmlFor="meeting-remember" className="font-normal">
                {t("rememberForSeries")}
              </Label>
            </div>
            <div className="flex items-center gap-2">
              <p className="text-muted-foreground min-w-0 flex-1 text-xs">{t("inSeries")}</p>
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => void act(() => owner.change.mutateAsync({ leave_series: true }))}
              >
                {t("leaveSeries")}
              </Button>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function SharingCard({ owner }: { owner: Owner }) {
  const t = useTranslations("meetings.owner");
  const act = useAct();
  const shares = owner.shares.data ?? [];
  const proposal = owner.proposal.data ?? [];
  const busy = owner.share.isPending || owner.unshare.isPending;

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("sharing")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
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
      </CardContent>
    </Card>
  );
}

function NotesCard({ owner }: { owner: Owner }) {
  const t = useTranslations("meetings.owner");
  const act = useAct();
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const attachments = owner.attachments.data ?? [];

  const add = () =>
    act(async () => {
      await owner.note.mutateAsync({ title: title.trim(), text: text.trim() });
      setTitle("");
      setText("");
    });

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("notes")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {attachments.length === 0 ? (
          <p className="text-muted-foreground">{t("noNotes")}</p>
        ) : (
          <ul className="space-y-1">
            {attachments.map((attachment) => (
              <li key={attachment.id} className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate">
                  {attachment.title}
                  <span className="text-muted-foreground block text-xs">
                    {t(`kinds.${attachment.kind}`)}
                  </span>
                </span>
                <IconButton
                  size="icon-sm"
                  aria-label={t("removeNote", { title: attachment.title })}
                  disabled={owner.detach.isPending}
                  onClick={() => void act(() => owner.detach.mutateAsync(attachment.id))}
                >
                  <X />
                </IconButton>
              </li>
            ))}
          </ul>
        )}
        <FormField label={t("noteTitle")} htmlFor="meeting-note-title">
          <Input value={title} maxLength={200} onChange={(event) => setTitle(event.target.value)} />
        </FormField>
        <FormField label={t("noteText")} htmlFor="meeting-note-text" description={t("noteHint")}>
          <Textarea
            rows={3}
            value={text}
            maxLength={50000}
            onChange={(event) => setText(event.target.value)}
          />
        </FormField>
        <Button
          size="sm"
          variant="outline"
          loading={owner.note.isPending}
          disabled={!title.trim() || !text.trim()}
          onClick={() => void add()}
        >
          {t("addNote")}
        </Button>
      </CardContent>
    </Card>
  );
}

function AssistantCard({ owner }: { owner: Owner }) {
  const t = useTranslations("meetings.owner");
  const assistant = owner.assistant.data;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("assistant")}</CardTitle>
      </CardHeader>
      <CardContent>
        {assistant && (
          // Saved settings come back as the form's new starting point.
          <AssistantForm key={JSON.stringify(assistant.own)} assistant={assistant} owner={owner} />
        )}
      </CardContent>
    </Card>
  );
}

/**
 * The meeting's own instructions for its summary, beside those its project and series
 * already give: all of them apply, the widest first.
 */
function AssistantForm({ assistant, owner }: { assistant: MeetingAssistant; owner: Owner }) {
  const t = useTranslations("meetings.owner");
  const act = useAct();
  const [own, setOwn] = useState(assistant.own.instructions ?? "");
  // What applies besides this meeting's own: its project's and its series'.
  const inherited = assistant.effective.instructions.filter(
    (text) => text !== assistant.own.instructions?.trim(),
  );

  return (
    <div className="space-y-3 text-sm">
      {inherited.length > 0 && (
        <div className="space-y-1">
          <p className="text-muted-foreground text-xs">{t("inherited")}</p>
          <ul className="list-disc space-y-1 pl-5">
            {inherited.map((text) => (
              <li key={text} className="whitespace-pre-wrap">
                {text}
              </li>
            ))}
          </ul>
        </div>
      )}
      <FormField
        label={t("instructions")}
        htmlFor="meeting-instructions"
        description={t("instructionsHint")}
      >
        <Textarea
          id="meeting-instructions"
          rows={4}
          maxLength={4000}
          value={own}
          onChange={(event) => setOwn(event.target.value)}
        />
      </FormField>
      <Button
        size="sm"
        loading={owner.configure.isPending}
        onClick={() =>
          void act(
            () => owner.configure.mutateAsync({ instructions: own.trim() || null }),
            t("saved"),
          )
        }
      >
        {t("save")}
      </Button>
    </div>
  );
}
