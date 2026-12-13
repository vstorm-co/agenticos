"use client";

import { useRef, useState, type FormEvent } from "react";
import Link from "next/link";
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
  NativeSelect,
  Textarea,
} from "@/components/ui";
import { AGENT_DICTATION_ANCHOR } from "@/components/agents/voice-card";
import { useAgents, usePermissions } from "@/hooks";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useProjects } from "@/hooks/use-projects";
import { useMeetingReadiness, useSendBot } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import { clientUuid } from "@/lib/ids";
import { ROUTES } from "@/lib/constants";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { platformOf, type MeetingReadiness } from "@/lib/meetings-api";
import { cn } from "@/lib/utils";
import { useOrgStore } from "@/stores/org-store";
import { Perm } from "@/types/permissions";
import { AgentSelect } from "./agent-select";

/** Send a bot to a Google Meet or Teams link, then open the meeting it makes. */
export function SendBotDialog({ onClose }: { onClose: () => void }) {
  const t = useTranslations("meetings.send");
  const tErrors = useTranslations("errors");
  const router = useRouter();
  const send = useSendBot();
  const [url, setUrl] = useState("");
  const [agentId, setAgentId] = useState<string | null>(null);
  const [projectId, setProjectId] = useState("");
  const [instructions, setInstructions] = useState("");
  const { projects } = useProjects({ limit: 100 });
  const readiness = useMeetingReadiness(agentId, platformOf(url));
  const blocked = readiness.data?.ready === false;
  // One key per send: clicking again with the same link and agent returns the meeting
  // the first click made, and another link or agent is a new request with a key of its own.
  const intent = useRef<{ sent: string; key: string } | null>(null);
  const keyFor = (sent: string) => {
    if (intent.current?.sent !== sent) intent.current = { sent, key: clientUuid() };
    return intent.current.key;
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const link = url.trim();
    try {
      const meeting = await send.mutateAsync({
        url: link,
        agent_id: agentId,
        project_id: projectId || null,
        instructions: instructions.trim() || null,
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
          <FormField label={t("project")} htmlFor="meeting-project" description={t("projectHint")}>
            <NativeSelect
              id="meeting-project"
              value={projectId}
              onChange={(event) => setProjectId(event.target.value)}
            >
              <option value="">{t("noProject")}</option>
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.name}
                </option>
              ))}
            </NativeSelect>
          </FormField>
          <FormField
            label={t("instructions")}
            htmlFor="meeting-instructions"
            description={t("instructionsHint")}
          >
            <Textarea
              id="meeting-instructions"
              rows={3}
              maxLength={4000}
              value={instructions}
              onChange={(event) => setInstructions(event.target.value)}
            />
          </FormField>
          {readiness.data && <Readiness readiness={readiness.data} agentId={agentId} />}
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

/** The checks a person is told about: one that stands as it should is not. */
type ReadinessMessage =
  | "sandbox.browser_disabled"
  | "sandbox.no_host"
  | "sandbox.not_sandboxd"
  | "workers.none"
  | "capacity.organization_full"
  | "capacity.deployment_full"
  | "agent.not_published"
  | "agent.invalid_settings"
  | "speech_to_text.none";

/** What would stop the bot and what it would miss, each with what to do about it. */
function Readiness({
  readiness,
  agentId,
}: {
  readiness: MeetingReadiness;
  agentId: string | null;
}) {
  const t = useTranslations("meetings.send.readiness");
  const shown = readiness.checks.filter((check) => check.status !== "ok");
  if (shown.length === 0) return null;
  return (
    <ul className="space-y-1.5" aria-label={t("title")}>
      {shown.map((check) => (
        <li
          key={check.key}
          className={cn(
            "space-y-2 rounded-lg px-3 py-2 text-sm",
            check.status === "blocked"
              ? "bg-destructive/10 text-destructive-ink"
              : "bg-warning/12 text-warning-ink",
          )}
        >
          <p>{t(`${check.key}.${check.code}` as ReadinessMessage, { limit: check.limit ?? 0 })}</p>
          {check.key === "speech_to_text" && <SpeechSettings agentId={agentId} />}
        </li>
      ))}
    </ul>
  );
}

/**
 * Where speech to text is set up: for the whole organization, or for the bot's agent
 * alone, which wins. Each is offered to whoever may change it; with no agent picked,
 * the bot's agent is the AgenticOS agent.
 */
function SpeechSettings({ agentId }: { agentId: string | null }) {
  const t = useTranslations("meetings.send.readiness");
  const { can } = usePermissions();
  const orgId = useOrgStore((state) => state.activeOrgId);
  const { agents } = useAgents();
  const agent = agentId ?? agents.find((each) => each.is_starter)?.id ?? null;
  const places = [
    orgId !== null && can(Perm.orgSettings)
      ? { label: t("organizationVoice"), href: `${ROUTES.ORG_MEMBERS(orgId)}?tab=voice` }
      : null,
    agent !== null && can(Perm.agentsEdit)
      ? { label: t("agentVoice"), href: `${ROUTES.AGENT_DETAIL(agent)}#${AGENT_DICTATION_ANCHOR}` }
      : null,
  ].filter((place) => place !== null);
  if (places.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {places.map((place) => (
        <Button key={place.href} asChild size="sm" variant="outline">
          <Link href={place.href}>{place.label}</Link>
        </Button>
      ))}
    </div>
  );
}
