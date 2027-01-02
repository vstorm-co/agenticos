"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { AiConsentGate, useAiConsentRequired } from "@/components/chat/ai-consent-gate";
import { PersonFace } from "@/components/chat/person-face";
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
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { useAgents } from "@/hooks/use-agents";
import { useRoomActivityActions } from "@/hooks/use-room-activity";
import { useRoomMembers } from "@/hooks/use-rooms";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { useAuthStore } from "@/stores/auth-store";

const TITLE_MAX = 160;

/**
 * New work, or a message, handed to somebody in the room or to an agent. An agent starts at once,
 * with the access of whoever hands it over, and its result comes back to them.
 */
export function MakeTaskDialog({
  roomId,
  messageId,
  said = "",
  onClose,
}: {
  roomId: string;
  /** The message it is about; without one its title is posted as a message. */
  messageId?: string;
  said?: string;
  onClose: () => void;
}) {
  const t = useTranslations("rooms.task");
  const common = useTranslations("common");
  const me = useAuthStore((state) => state.user?.id);
  const { members } = useRoomMembers(roomId);
  const { agents } = useAgents();
  const runnable = agents.filter((agent) => agent.status === "published" && agent.can_run);
  const { makeTask } = useRoomActivityActions(roomId);
  const [title, setTitle] = useState((said.trim().split("\n")[0] ?? "").slice(0, TITLE_MAX));
  const [who, setWho] = useState(`person:${me}`);
  const [kind, id] = who.split(":") as ["person" | "agent", string];

  // An agent reads the message, so the phone app asks first, as before any question.
  const needsConsent = useAiConsentRequired() && kind === "agent";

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
            <DialogTitle>{t(messageId === undefined ? "new" : "title")}</DialogTitle>
            <DialogDescription>{t(kind === "agent" ? "agentHint" : "hint")}</DialogDescription>
          </DialogHeader>
          <div className="space-y-2">
            <Label htmlFor="room-task-title">{t("what")}</Label>
            <Input
              id="room-task-title"
              value={title}
              maxLength={TITLE_MAX}
              required
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="room-task-who">{t("who")}</Label>
            <Select value={who} onValueChange={setWho}>
              <SelectTrigger id="room-task-who">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectLabel>{t("people")}</SelectLabel>
                  {members.map(({ person }) => (
                    <SelectItem
                      key={person.user_id}
                      value={`person:${person.user_id}`}
                      textValue={person.name}
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <PersonFace person={person} className="size-6 shrink-0 text-[9px]" />
                        <span className="truncate">{person.name}</span>
                      </span>
                    </SelectItem>
                  ))}
                </SelectGroup>
                {runnable.length > 0 && (
                  <SelectGroup>
                    <SelectLabel>{t("agents")}</SelectLabel>
                    {runnable.map((agent) => (
                      <SelectItem key={agent.id} value={`agent:${agent.id}`} textValue={agent.name}>
                        <span className="flex min-w-0 items-center gap-2">
                          <AgentAvatar
                            agentId={agent.id}
                            slug={agent.slug}
                            hasAvatar={agent.has_avatar}
                            colorSlot={agent.avatar_color}
                            size="sm"
                            className="size-6 shrink-0 border-0"
                          />
                          <span className="truncate">{agent.name}</span>
                        </span>
                      </SelectItem>
                    ))}
                  </SelectGroup>
                )}
              </SelectContent>
            </Select>
          </div>
          {needsConsent && <AiConsentGate>{null}</AiConsentGate>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              {common("cancel")}
            </Button>
            <Button type="submit" disabled={!title.trim() || needsConsent || makeTask.isPending}>
              {t("make")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
