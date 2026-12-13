"use client";

import { useState } from "react";
import { Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button, Textarea } from "@/components/ui";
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

  return (
    <section
      aria-label={t("assistant")}
      className="flex items-start gap-3 rounded-xl border border-violet-200 bg-violet-50 px-4 py-3 dark:border-violet-900 dark:bg-violet-950/40"
    >
      <Sparkles
        className="mt-0.5 size-4 shrink-0 text-violet-600 dark:text-violet-300"
        aria-hidden
      />
      <div className="min-w-0 flex-1 space-y-2">
        <p className="text-xs font-semibold text-violet-800 dark:text-violet-200">{t("yours")}</p>
        {editing ? (
          <>
            <Textarea
              aria-label={t("instructions")}
              rows={3}
              maxLength={4000}
              value={own}
              placeholder={t("instructionsHint")}
              onChange={(event) => setOwn(event.target.value)}
              className="bg-background"
            />
            {inherited.length > 0 && (
              <div className="space-y-1 text-xs text-violet-800 dark:text-violet-200">
                <p>{t("inherited")}</p>
                <ul className="list-disc space-y-1 pl-5">
                  {inherited.map((text) => (
                    <li key={text} className="whitespace-pre-wrap">
                      {text}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <div className="flex gap-2">
              <Button size="sm" loading={owner.configure.isPending} onClick={() => void save()}>
                {t("save")}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  setOwn(saved);
                  setEditing(false);
                }}
              >
                {t("cancel")}
              </Button>
            </div>
          </>
        ) : (
          <>
            <p
              className={
                saved
                  ? "text-sm whitespace-pre-wrap text-violet-950 dark:text-violet-50"
                  : "text-sm text-violet-800/80 dark:text-violet-200/80"
              }
            >
              {saved || t("none")}
            </p>
            {inherited.length > 0 && (
              <p className="text-xs text-violet-700 dark:text-violet-300">
                {t("alsoFollowing", { count: inherited.length })}
              </p>
            )}
          </>
        )}
      </div>
      {!editing && (
        <Button
          size="sm"
          variant="outline"
          className="border-violet-200 bg-transparent text-violet-800 hover:bg-violet-100 dark:border-violet-800 dark:text-violet-200 dark:hover:bg-violet-900/50"
          onClick={() => setEditing(true)}
        >
          {saved ? t("edit") : t("add")}
        </Button>
      )}
    </section>
  );
}
