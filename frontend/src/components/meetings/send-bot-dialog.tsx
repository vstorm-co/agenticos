"use client";

import { useRef, useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  FormField,
  Input,
} from "@/components/ui";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useSendBot } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { AgentSelect } from "./agent-select";

/** Send a bot to a Google Meet or Teams link, then open the meeting it makes. */
export function SendBotDialog({ onClose }: { onClose: () => void }) {
  const t = useTranslations("meetings.send");
  const tErrors = useTranslations("errors");
  const router = useRouter();
  const send = useSendBot();
  const [url, setUrl] = useState("");
  const [agentId, setAgentId] = useState<string | null>(null);
  // One key per send: clicking again with the same link and agent returns the meeting
  // the first click made, and another link or agent is a new request with a key of its own.
  const intent = useRef<{ sent: string; key: string } | null>(null);
  const keyFor = (sent: string) => {
    if (intent.current?.sent !== sent) intent.current = { sent, key: crypto.randomUUID() };
    return intent.current.key;
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const link = url.trim();
    try {
      const meeting = await send.mutateAsync({
        url: link,
        agent_id: agentId,
        request_key: keyFor(JSON.stringify([link, agentId])),
      });
      toast.success(t("sent"));
      onClose();
      router.push(`${ROUTES.MEETINGS}/${meeting.id}`);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };

  return (
    // While it sends, the content is not dismissible: Escape and outside clicks never reach here.
    <Dialog open onOpenChange={onClose}>
      <DialogContent className={DIALOG_CONFIRM} dismissible={!send.isPending}>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("description")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-5">
          <FormField label={t("url")} htmlFor="meeting-url" required>
            <Input
              id="meeting-url"
              type="url"
              value={url}
              onChange={(event) => setUrl(event.target.value)}
              // i18n-exempt: an example address, the same in every language
              placeholder="https://meet.google.com/abc-defg-hij"
            />
          </FormField>
          <FormField label={t("agent")} htmlFor="meeting-agent" description={t("behaviour")}>
            <AgentSelect id="meeting-agent" value={agentId} onChange={setAgentId} />
          </FormField>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={send.isPending} onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" loading={send.isPending} disabled={!url.trim()}>
              {t("submit")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
