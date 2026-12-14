"use client";

import { useState } from "react";
import { SlidersHorizontal } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Button,
  Textarea,
  Dialog,
  DialogTrigger,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
  FormField,
} from "@/components/ui";
import { DIALOG_FORM } from "@/lib/dialog-sizes";
import type { MeetingAssistant } from "@/lib/meetings-api";
import { useAct, type MeetingOwnerActions } from "./meeting-context";

/**
 * The owner's instructions for the meeting's summary, at the top of it, with how many
 * its project and series add: all of them apply, the widest first.
 */
export function MeetingInstructions({ owner }: { owner: MeetingOwnerActions }) {
  const assistant = owner.assistant.data;
  if (!assistant) return null;
  // Saved settings come back as the form's new starting point.
  return (
    <Instructions key={assistant.own.instructions ?? ""} assistant={assistant} owner={owner} />
  );
}

function Instructions({
  assistant,
  owner,
}: {
  assistant: MeetingAssistant;
  owner: MeetingOwnerActions;
}) {
  const t = useTranslations("meetings.owner");
  const act = useAct();
  const saved = assistant.own.instructions?.trim() ?? "";
  const [editing, setEditing] = useState(false);
  const [own, setOwn] = useState(saved);
  // What applies besides this meeting's own: its project's and its series'.
  const inherited = assistant.effective.instructions.filter((text) => text !== saved);
  const save = async () => {
    const done = await act(
      () => owner.configure.mutateAsync({ instructions: own.trim() || null }),
      t("saved"),
    );
    if (done) setEditing(false);
  };

  const busy = owner.configure.isPending;
  return (
    <Dialog
      open={editing}
      onOpenChange={(open) => {
        setEditing(open);
        if (!open) setOwn(saved);
      }}
    >
      <DialogTrigger asChild>
        <Button size="sm" variant="outline">
          <SlidersHorizontal className="size-4" aria-hidden />
          {saved ? t("assistant") : t("add")}
        </Button>
      </DialogTrigger>
      <DialogContent dismissible={!busy} className={DIALOG_FORM}>
        <DialogHeader>
          <DialogTitle>{t("assistant")}</DialogTitle>
          <DialogDescription>
            {inherited.length > 0
              ? t("alsoFollowing", { count: inherited.length })
              : t("instructionsHint")}
          </DialogDescription>
        </DialogHeader>
        <FormField label={t("instructions")} htmlFor="edit-meeting-instructions">
          <Textarea
            id="edit-meeting-instructions"
            rows={5}
            maxLength={4000}
            value={own}
            onChange={(event) => setOwn(event.target.value)}
          />
        </FormField>
        {inherited.length > 0 && (
          <div className="bg-muted text-muted-foreground space-y-2 rounded-xl p-3 text-sm">
            <p>{t("inherited")}</p>
            <ul className="max-h-48 list-disc space-y-1 overflow-y-auto ps-5">
              {inherited.map((text) => (
                <li key={text} className="wrap-anywhere whitespace-pre-wrap">
                  {text}
                </li>
              ))}
            </ul>
          </div>
        )}
        <DialogFooter>
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => {
              setOwn(saved);
              setEditing(false);
            }}
          >
            {t("cancel")}
          </Button>
          <Button loading={busy} onClick={() => void save()}>
            {t("save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
