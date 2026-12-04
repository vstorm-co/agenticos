"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  Button,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import type { MentionAnswer, UnreachedPerson } from "@/hooks/use-people-mentions";
import type { MentionShare } from "@/types/mention";
import { MentionMark } from "./mention-chip";

const LEVELS: readonly MentionShare[] = ["view", "edit"];

function toLevel(value: string): MentionShare {
  return value === "edit" ? "edit" : "view";
}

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
            <Select value={level} onValueChange={(value) => setLevel(toLevel(value))}>
              <SelectTrigger className="h-10 w-full" aria-label={t("level")}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {LEVELS.map((one) => (
                  <SelectItem key={one} value={one}>
                    {tChat(one)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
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
