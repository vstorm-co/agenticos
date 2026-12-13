"use client";

import { useState } from "react";
import { X } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button, Card, CardContent, FormField, IconButton, Input, Textarea } from "@/components/ui";
import { useAct, type MeetingOwnerActions } from "./meeting-context";

/** The notes and files the assistant reads with the meeting, and a note to add. Owner only. */
export function MeetingFiles({ owner }: { owner: MeetingOwnerActions }) {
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
      <CardContent className="space-y-4 pt-6 text-sm">
        {attachments.length === 0 ? (
          <p className="text-muted-foreground">{t("noNotes")}</p>
        ) : (
          <ul className="divide-border divide-y rounded-lg border">
            {attachments.map((attachment) => (
              <li key={attachment.id} className="flex items-center gap-2 px-3 py-2">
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
        <div className="space-y-3">
          <FormField label={t("noteTitle")} htmlFor="meeting-note-title">
            <Input
              value={title}
              maxLength={200}
              onChange={(event) => setTitle(event.target.value)}
            />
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
        </div>
      </CardContent>
    </Card>
  );
}
