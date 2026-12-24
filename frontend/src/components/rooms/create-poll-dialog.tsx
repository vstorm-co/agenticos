"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { Plus } from "lucide-react";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Label,
  Switch,
} from "@/components/ui";
import { useRoomActivityActions } from "@/hooks/use-room-activity";
import { DIALOG_CONFIRM, DIALOG_SCROLL } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";

const OPTIONS_MAX = 10;

/** A question and the answers to choose from. An answer left empty is left out. */
export function CreatePollDialog({ roomId, onClose }: { roomId: string; onClose: () => void }) {
  const t = useTranslations("rooms.poll");
  const common = useTranslations("common");
  const { startPoll } = useRoomActivityActions(roomId);
  const [question, setQuestion] = useState("");
  const [options, setOptions] = useState(["", ""]);
  const [multiple, setMultiple] = useState(false);
  const given = options.map((option) => option.trim()).filter(Boolean);
  const repeated = new Set(given.map((option) => option.toLocaleLowerCase())).size < given.length;

  function submit(event: FormEvent) {
    event.preventDefault();
    event.stopPropagation();
    startPoll.mutate(
      { question: question.trim(), options: given, multiple },
      { onSuccess: onClose },
    );
  }

  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent className={cn(DIALOG_CONFIRM, DIALOG_SCROLL)}>
        <form onSubmit={submit} className="space-y-4">
          <DialogHeader>
            <DialogTitle>{t("title")}</DialogTitle>
            <DialogDescription>{t("hint")}</DialogDescription>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="room-poll-question">{t("question")}</Label>
            <Input
              id="room-poll-question"
              value={question}
              maxLength={300}
              required
              onChange={(event) => setQuestion(event.target.value)}
            />
          </div>
          <fieldset className="space-y-2">
            <legend className="mb-1.5 text-sm font-medium">{t("answers")}</legend>
            {options.map((option, index) => (
              <Input
                key={index}
                aria-label={t("answer", { number: index + 1 })}
                value={option}
                maxLength={200}
                onChange={(event) =>
                  setOptions(
                    options.map((other, at) => (at === index ? event.target.value : other)),
                  )
                }
              />
            ))}
            {repeated && (
              <p role="alert" className="text-destructive-ink text-xs">
                {t("repeated")}
              </p>
            )}
            {options.length < OPTIONS_MAX && (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => setOptions([...options, ""])}
              >
                <Plus className="size-4" aria-hidden />
                {t("addAnswer")}
              </Button>
            )}
          </fieldset>
          <Label className="flex items-center gap-2.5">
            <Switch checked={multiple} onCheckedChange={setMultiple} />
            {t("allowSeveral")}
          </Label>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              {common("cancel")}
            </Button>
            <Button
              type="submit"
              disabled={!question.trim() || given.length < 2 || repeated || startPoll.isPending}
            >
              {t("ask")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
