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
import { useMeetingReadiness, useSendBot } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { platformOf, type MeetingReadiness } from "@/lib/meetings-api";
import { cn } from "@/lib/utils";
import { AgentSelect } from "./agent-select";

/** Send a bot to a Google Meet or Teams link, then open the meeting it makes. */
export function SendBotDialog({ onClose }: { onClose: () => void }) {
  const t = useTranslations("meetings.send");
  const tErrors = useTranslations("errors");
  const router = useRouter();
  const send = useSendBot();
  const [url, setUrl] = useState("");
  const [agentId, setAgentId] = useState<string | null>(null);
  const readiness = useMeetingReadiness(agentId, platformOf(url));
  const blocked = readiness.data?.ready === false;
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
          {readiness.data && <Readiness readiness={readiness.data} />}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={send.isPending} onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" loading={send.isPending} disabled={!url.trim() || blocked}>
              {t("submit")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** The checks a person is told about; one that stands as it should, besides `join`, is not. */
type ReadinessMessage =
  | "sandbox.browser_disabled"
  | "sandbox.no_host"
  | "sandbox.not_sandboxd"
  | "workers.none"
  | "capacity.organization_full"
  | "capacity.deployment_full"
  | "agent.not_published"
  | "agent.invalid_settings"
  | "agent.transcribes_only"
  | "speech_to_text.none"
  | "join.guest"
  | "join.guest_with_google_sign_in"
  | "join.teams_guest";

/**
 * What would stop the bot, what it would miss, and how it joins: each with what to do.
 * What stands as it should is left out, except how the bot joins.
 */
function Readiness({ readiness }: { readiness: MeetingReadiness }) {
  const t = useTranslations("meetings.send.readiness");
  const shown = readiness.checks.filter((check) => check.status !== "ok" || check.key === "join");
  return (
    <ul className="space-y-1.5" aria-label={t("title")}>
      {shown.map((check) => (
        <li
          key={check.key}
          className={cn(
            "rounded-lg px-3 py-2 text-sm",
            check.status === "blocked"
              ? "bg-destructive/10 text-destructive-ink"
              : check.status === "warning"
                ? "bg-warning/12 text-warning-ink"
                : "bg-muted text-muted-foreground",
          )}
        >
          {t(`${check.key}.${check.code}` as ReadinessMessage, {
            limit: check.limit ?? 0,
          })}
        </li>
      ))}
    </ul>
  );
}
