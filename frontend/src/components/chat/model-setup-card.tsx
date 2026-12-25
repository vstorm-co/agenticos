"use client";

import { useContext } from "react";
import Link from "next/link";
import { Check, ChevronRight, Clock, HardDrive, KeyRound, UserRound } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";

import { ModelSource } from "@/components/model-source/model-source";
import { useAgents } from "@/hooks";
import { useAssistant } from "@/hooks/use-assistant";
import { usePermissions } from "@/hooks/use-permissions";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";

import { AskForModel } from "./ask-for-model";
import { ArchitectChatContext } from "./main-chat-context";
import { useChatModelConnected, useWaitingCommand } from "./waiting-command";

/**
 * Whether the reader can connect this agent's model themselves - the rule the
 * server words its setup reply by (`ShippedAgentService.may_connect_model`):
 * managing connections and editing the agent, and for the Architect, whose
 * model is the organization's assistant's, `org:settings` as well
 * (`canConfigure`, read from the assistant inside its window). `null` until
 * that is known.
 */
export function useConnectsModel(canConfigure?: boolean): boolean | null {
  const { can, isLoaded } = usePermissions();
  const architect = useContext(ArchitectChatContext);
  const asks = architect && canConfigure === undefined;
  const { assistant } = useAssistant({ enabled: asks });
  if (!isLoaded || (asks && !assistant)) return null;
  const configures = canConfigure ?? (asks ? assistant?.can_configure === true : true);
  return configures && can(Perm.modelsManage) && can(Perm.agentsEdit);
}

/**
 * Under a reply that kept the reader's command because there was no model: the
 * ways to connect one, or the administrator who can. The command starts by itself
 * once a model is there, and the card gives way to what came of it.
 */
export function ModelSetupCard({
  agentId,
  messageId,
}: {
  agentId?: string;
  /** The reply it stands under. */
  messageId: string;
}) {
  const t = useTranslations("chat.modelSetup");
  const command = useWaitingCommand();
  if (command.startedIds.has(messageId)) return <Started>{t("connected")}</Started>;
  // Asked again since, or a copy somebody else is reading: nothing waits here.
  if (command.messageId !== messageId || agentId === undefined) return null;
  if (command.starting !== null)
    return (
      <Started status>
        {command.starting === "" ? t("connected") : t("connectedNamed", { name: command.starting })}{" "}
        <span className="text-muted-foreground font-normal">{t("starting")}</span>
      </Started>
    );
  return <Setup agentId={agentId} waits />;
}

function Started({ children, status = false }: { children: React.ReactNode; status?: boolean }) {
  return (
    <p
      role={status ? "status" : undefined}
      className="mt-2 flex items-center gap-2 text-sm font-medium"
    >
      <Check className="text-success-ink size-4 shrink-0" aria-hidden />
      <span>{children}</span>
    </p>
  );
}

/** The card itself; the Architect's empty window draws it before anything is sent. */
export function Setup({
  agentId,
  canConfigure,
  waits = false,
}: {
  agentId: string;
  canConfigure?: boolean;
  /** Whether a command is kept until the model is there. */
  waits?: boolean;
}) {
  const connects = useConnectsModel(canConfigure);
  const { agents } = useAgents({ includeArchived: true });
  const command = useWaitingCommand();
  // Until it is known, nobody is told to connect something they may not.
  if (connects === null) return null;
  if (!connects) return <AskForModel agentId={agentId} command={command} />;
  // Only AgenticOS runs on a model chosen in the chat. The Architect's is part of
  // the agent, so it is set where that agent is built.
  const starts = agents.find((agent) => agent.id === agentId)?.is_starter === true;
  return (
    <div className="mt-3 w-full">
      {starts ? <ConnectHere waits={waits} /> : <SetupLinks agentId={agentId} />}
    </div>
  );
}

function ConnectHere({ waits }: { waits: boolean }) {
  const t = useTranslations("chat.modelSetup");
  const command = useWaitingCommand();
  const connected = useChatModelConnected();
  return (
    <>
      <ModelSource
        onReady={(profile, name) => void connected(profile).then(() => command.start(name))}
      />
      {waits && (
        <p className="text-muted-foreground mt-2.5 flex items-center gap-2 text-[13px]">
          <Clock className="size-3.5 shrink-0" aria-hidden />
          {t("waiting")}
        </p>
      )}
    </>
  );
}

function SetupLinks({ agentId }: { agentId: string }) {
  const t = useTranslations("modelSource");
  const builder = `/agents/${agentId}?highlight=agent-model-picker`;
  return (
    <ul
      aria-label={t("label")}
      className="bg-card divide-border/70 divide-y overflow-hidden rounded-[1.25rem] border"
    >
      <SetupLink
        href={ROUTES.SETTINGS_SUBSCRIPTIONS}
        icon={UserRound}
        title={t("subscription.title")}
        hint={t("subscription.hint")}
      />
      <SetupLink href={builder} icon={KeyRound} title={t("key.title")} hint={t("key.hint")} />
      <SetupLink href={builder} icon={HardDrive} title={t("local.title")} hint={t("local.hint")} />
    </ul>
  );
}

function SetupLink({
  href,
  icon: Icon,
  title,
  hint,
}: {
  href: string;
  icon: LucideIcon;
  title: string;
  hint: string;
}) {
  return (
    <li>
      <Link
        href={href}
        className="hover:bg-muted/50 focus-visible:ring-ring flex min-h-14 min-w-0 items-center gap-3 px-4 py-2.5 outline-none focus-visible:ring-2 focus-visible:ring-inset"
      >
        <span className="bg-muted text-foreground/80 grid size-9 shrink-0 place-items-center rounded-xl">
          <Icon className="size-4.5" aria-hidden />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold">{title}</span>
          <span className="text-muted-foreground block text-[13px] leading-[1.125rem]">{hint}</span>
        </span>
        <ChevronRight className="text-muted-foreground size-4 shrink-0" aria-hidden />
      </Link>
    </li>
  );
}
