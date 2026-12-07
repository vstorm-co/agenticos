"use client";

import { useId, useState } from "react";
import { Eye, PencilLine } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  Button,
  ChoiceGroup,
} from "@/components/ui";
import type { MentionAnswer, UnreachedPerson } from "@/hooks/use-people-mentions";
import type { MentionShare } from "@/types/mention";
import { MentionMark } from "./mention-chip";

const LEVEL_ICONS = { view: Eye, edit: PencilLine } as const satisfies Record<
  MentionShare,
  unknown
>;
const LEVELS: readonly MentionShare[] = ["view", "edit"];

/**
 * Asked before a message naming people who cannot open the chat goes out
 * (#3746): share it with them as it is sent, send it as written - they are
 * named and not told - or keep it in the box.
 */
export function MentionShareDialog({
  people,
  onAnswer,
}: {
  people: UnreachedPerson[] | null;
  onAnswer: (answer: MentionAnswer) => void;
}) {
  const t = useTranslations("chat.mentions.share");
  const tChat = useTranslations("chat");
  const [level, setLevel] = useState<MentionShare>("view");
  const levelLabel = useId();
  const shareable = people?.filter((one) => one.canShare) ?? [];
  const closed = people?.filter((one) => !one.canShare) ?? [];
  return (
    <AlertDialog
      open={people !== null}
      onOpenChange={(open) => {
        if (!open) onAnswer("cancel");
      }}
    >
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{t("title", { count: people?.length ?? 0 })}</AlertDialogTitle>
          <AlertDialogDescription>
            {shareable.length > 0 ? t("ask") : t("cannot")}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <ul className="space-y-2" aria-label={t("people")}>
          {people?.map(({ person, canShare }) => (
            <li key={person.id} className="flex min-w-0 items-center gap-2 text-sm">
              <MentionMark item={person} />
              <span className="min-w-0 flex-1 truncate">{person.name}</span>
              {!canShare && (
                <span className="text-muted-foreground shrink-0 text-xs">{t("notYours")}</span>
              )}
            </li>
          ))}
        </ul>
        {shareable.length > 0 && (
          <div className="space-y-1.5">
            <span id={levelLabel} className="sr-only">
              {t("level")}
            </span>
            <ChoiceGroup
              labelledBy={levelLabel}
              value={level}
              options={LEVELS.map((one) => ({
                value: one,
                label: tChat(one),
                icon: LEVEL_ICONS[one],
              }))}
              onChange={setLevel}
            />
            <p className="text-muted-foreground text-xs">
              {level === "edit" ? tChat("editMeans") : tChat("viewMeans")}
            </p>
          </div>
        )}
        {shareable.length > 0 && closed.length > 0 && (
          <p className="text-muted-foreground text-xs">{t("someNotTold")}</p>
        )}
        <AlertDialogFooter>
          <Button variant="ghost" onClick={() => onAnswer("cancel")}>
            {t("cancel")}
          </Button>
          <Button variant="outline" onClick={() => onAnswer("as-written")}>
            {t("withoutSharing")}
          </Button>
          {shareable.length > 0 && (
            <Button onClick={() => onAnswer({ share: level })}>{t("shareAndSend")}</Button>
          )}
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
