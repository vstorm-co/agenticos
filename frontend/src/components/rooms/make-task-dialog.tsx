"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";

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
} from "@/components/ui";
import { NativeSelect } from "@/components/ui/native-select";
import { useAgents } from "@/hooks/use-agents";
import { useRoomActivityActions } from "@/hooks/use-room-activity";
import { useRoomMembers } from "@/hooks/use-rooms";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { useAuthStore } from "@/stores/auth-store";

const TITLE_MAX = 160;

/**
 * A message handed to somebody in the room or to an agent. An agent starts at once,
 * with the access of whoever hands it over, and its result comes back to them.
 */
export function MakeTaskDialog({
  roomId,
  messageId,
  said,
  onClose,
}: {
  roomId: string;
  messageId: string;
  said: string;
  onClose: () => void;
}) {
  const t = useTranslations("rooms.task");
  const common = useTranslations("common");
  const me = useAuthStore((state) => state.user?.id);
  const { members } = useRoomMembers(roomId);
  const { agents } = useAgents();
  const runnable = agents.filter((agent) => agent.status === "published");
  const { makeTask } = useRoomActivityActions(roomId);
  const [title, setTitle] = useState((said.trim().split("\n")[0] ?? "").slice(0, TITLE_MAX));
  const [who, setWho] = useState(`person:${me}`);
  const [kind, id] = who.split(":") as ["person" | "agent", string];

  function submit(event: FormEvent) {
    event.preventDefault();
    // The dialog is drawn over the chat's own form.
    event.stopPropagation();
    makeTask.mutate(
      {
        id: messageId,
        task: {
          title: title.trim(),
          ...(kind === "agent" ? { assignee_agent_id: id } : { assignee_user_id: id }),
        },
      },
      { onSuccess: onClose },
    );
  }

  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent className={DIALOG_CONFIRM}>
        <form onSubmit={submit} className="space-y-4">
          <DialogHeader>
            <DialogTitle>{t("title")}</DialogTitle>
            <DialogDescription>{t(kind === "agent" ? "agentHint" : "hint")}</DialogDescription>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="room-task-title">{t("what")}</Label>
            <Input
              id="room-task-title"
              value={title}
              maxLength={TITLE_MAX}
              required
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="room-task-who">{t("who")}</Label>
            <NativeSelect
              id="room-task-who"
              value={who}
              onChange={(event) => setWho(event.target.value)}
            >
              <optgroup label={t("people")}>
                {members.map(({ person }) => (
                  <option key={person.user_id} value={`person:${person.user_id}`}>
                    {person.name}
                  </option>
                ))}
              </optgroup>
              {runnable.length > 0 && (
                <optgroup label={t("agents")}>
                  {runnable.map((agent) => (
                    <option key={agent.id} value={`agent:${agent.id}`}>
                      {agent.name}
                    </option>
                  ))}
                </optgroup>
              )}
            </NativeSelect>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              {common("cancel")}
            </Button>
            <Button type="submit" disabled={!title.trim() || makeTask.isPending}>
              {t("make")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
