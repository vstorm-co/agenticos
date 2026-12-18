"use client";

import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { NATIVE_CHOICE } from "@/components/ui/control-styles";

import { NativeSelect } from "@/components/ui/native-select";
import { MobileConversationNotifications } from "@/components/mobile/notification-preferences";
import { ConversationNotificationToggle } from "@/components/desktop/notification-settings";
import { useId } from "react";
import { useMutation } from "@tanstack/react-query";
import { ChevronDown, Cloud, FolderOpen, Laptop, X } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  useDeviceLink,
  useDeviceStatus,
  useExternalAgents,
  useLocalFolders,
  useLocalServices,
} from "@/hooks/use-desktop";
import { isDesktopShell, isMobileShell } from "@/lib/desktop/shell";
import { useShell } from "@/hooks/use-shell";
import { allowWholeComputer, revokeWholeComputer, type LocalMode } from "@/lib/desktop/commands";
import { reportShellFailure } from "@/lib/desktop/shell";
import { toast } from "sonner";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { ContextHelp } from "@/components/ui/context-help";
import { useAgentSelectionStore, useConversationStore, useInChatScope } from "@/stores";
import { useAgents } from "@/hooks/use-agents";
import { worksOnThisComputer } from "@/hooks/use-local-access-gate";
import { useWorkOnStore, type LocalTarget } from "@/stores/work-on-store";
import { ProjectExecutionControl } from "./project-execution-control";
import { LocalSkillsControl } from "./local-skills-control";
import { FolderInstructionsChoice } from "./folder-instructions-choice";
import { LocalCodingControl } from "./local-coding-control";
import { useProviderCatalog } from "@/hooks/use-model-providers";
import {
  conversationRegistrations,
  NativeConversationControl,
} from "./native-conversation-control";

/** The last part of a path, which is what a person recognises a folder by. */
function folderName(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).at(-1) ?? path;
}

/**
 * "Work on: Cloud / This computer" - where this conversation's runs work (#2305).
 *
 * Project execution is available in every console. Only the desktop app can
 * select a local folder. Cloud execution has its own workspace selection; a folder
 * the person picks in the native dialog, with the mode they allow there. The
 * choice is remembered per conversation; new chats inherit the last preferences.
 */
export function WorkOn({
  agentCapabilities = null,
}: {
  agentCapabilities?: readonly string[] | null;
}) {
  const shell = useShell();
  const scoped = useInChatScope();
  return (
    <>
      {!scoped &&
        agentCapabilities?.some(
          (capability) => capability === "sandbox" || capability === "projects",
        ) && <ProjectExecutionControl agentCapabilities={agentCapabilities} />}
      {isDesktopShell(shell) && (
        <>
          <LocalCodingControl />
          <ComputerWorkOn agentEnabled={agentCapabilities?.includes("sandbox") === true} />
          <LocalToolControl
            tool="browser"
            agentEnabled={agentCapabilities?.includes("browser_use") === true}
          />
          <LocalToolControl
            tool="computer"
            agentEnabled={agentCapabilities?.includes("computer_use") === true}
          />
          <LocalSkillsControl />
        </>
      )}
    </>
  );
}

export function ConversationNotifications() {
  const shell = useShell();
  const id = useConversationStore((state) => state.currentConversationId);
  return isDesktopShell(shell) ? (
    <ConversationNotificationToggle conversationId={id} />
  ) : isMobileShell(shell) ? (
    <MobileConversationNotifications conversationId={id} />
  ) : null;
}

function LocalToolControl({
  tool,
  agentEnabled,
}: {
  tool: "browser" | "computer";
  agentEnabled: boolean;
}) {
  const computer = tool === "computer";
  const t = useTranslations("chat.controls.workOn");
  const conversationId = useConversationStore((state) => state.currentConversationId);
  const local = useWorkOnStore((state) =>
    computer ? state.computerFor(conversationId) : state.browserFor(conversationId),
  );
  const setLocal = useWorkOnStore((state) => (computer ? state.setComputer : state.setBrowser));
  const { data: device } = useDeviceStatus();
  const { link } = useDeviceLink();
  const selection = useMutation({
    mutationFn: async (choice: { conversationId: string | null; linked: boolean }) =>
      choice.linked || (await link.mutateAsync()).linked,
    onSuccess: (linked, choice) => {
      if (linked) setLocal(choice.conversationId, true);
    },
  });
  return (
    <div className="border-foreground/8 flex flex-wrap items-center justify-between gap-2 border-b py-3">
      <div className="flex items-center gap-1">
        <p className="text-foreground/85 text-[13px] font-medium">
          {t(computer ? "computerUseTitle" : "browserTitle")}
        </p>
        <ContextHelp>{t(computer ? "computerUseIndependent" : "browserIndependent")}</ContextHelp>
      </div>
      <div
        role="radiogroup"
        aria-label={t(computer ? "computerUseTitle" : "browserTitle")}
        className="bg-foreground/4 grid w-[218px] grid-cols-2 gap-0.5 rounded-lg p-0.5"
      >
        <button
          type="button"
          role="radio"
          aria-checked={!local}
          disabled={selection.isPending}
          onClick={() => setLocal(conversationId, false)}
          className={cn(
            "flex min-h-8 items-center justify-center gap-2 rounded-lg px-2 text-xs disabled:cursor-not-allowed disabled:opacity-40",
            !local && "bg-background shadow-sm",
          )}
        >
          {t(agentEnabled ? "agentBrowser" : "off")}
        </button>
        <button
          type="button"
          role="radio"
          aria-checked={local}
          disabled={device === undefined || selection.isPending}
          onClick={() => {
            if (local) setLocal(conversationId, false);
            else selection.mutate({ conversationId, linked: device?.linked === true });
          }}
          className={cn(
            "flex min-h-8 items-center justify-center gap-2 rounded-lg px-2 text-xs disabled:cursor-not-allowed disabled:opacity-40",
            local && "bg-background shadow-sm",
          )}
        >
          {t(computer ? "computerUseLocal" : "computerBrowser")}
        </button>
      </div>
      {local && device?.connected === false && (
        <p role="status" className="text-muted-foreground mt-2 text-xs">
          {t("offline")}
        </p>
      )}
    </div>
  );
}

function ComputerWorkOn({ agentEnabled }: { agentEnabled: boolean }) {
  const t = useTranslations("chat.controls.workOn");
  // An agent whose workspace is this computer has no cloud to fall back to: its
  // choice is remembered for it, and whole-computer consent is the agent's own.
  const selectedAgentId = useAgentSelectionStore((store) => store.selectedAgentId);
  const { agents } = useAgents();
  const selected = agents.find((agent) => agent.id === selectedAgentId);
  const localAgent = worksOnThisComputer(selected) ? selected : null;
  const rememberForAgent = useWorkOnStore((store) => store.rememberForAgent);
  const modeHintId = useId();
  const { data: device } = useDeviceStatus();
  const { link } = useDeviceLink();
  const { state, pick, revoke } = useLocalFolders();
  const services = useLocalServices().state.data ?? [];
  const nativeRuntimes = useProviderCatalog().data?.native_runtimes;
  const registrations = conversationRegistrations(useExternalAgents().state.data ?? []);
  const conversationId = useConversationStore((store) => store.currentConversationId);
  const target = useWorkOnStore((store) => store.targetFor(conversationId));
  const setTarget = useWorkOnStore((store) => store.set);
  const coding = useWorkOnStore((store) => store.codingFor(conversationId));
  const setCoding = useWorkOnStore((store) => store.setCoding);
  const onComputer = target !== null;
  const wholeComputer = target?.computer_grant !== undefined;
  const fail = (error: Error) => {
    reportShellFailure("changing computer access", error);
    toast.error(t("computerFailed"));
  };
  const computer = useMutation({
    mutationFn: async (choice: {
      conversationId: string | null;
      linked: boolean;
      target: LocalTarget | null;
    }) => {
      if (!choice.linked && !(await link.mutateAsync()).linked) return null;
      return allowWholeComputer(
        choice.conversationId,
        localAgent ? { id: localAgent.id, name: localAgent.name } : undefined,
      );
    },
    onSuccess: (grant, choice) => {
      if (grant) {
        const target = { ...choice.target, ...grant };
        setTarget(choice.conversationId, target, localAgent === null);
        if (localAgent && (!target.computer_grant || target.computer_grant_agent === localAgent.id))
          rememberForAgent(localAgent.id, target);
      }
    },
    onError: fail,
  });
  const clearComputer = useMutation({
    mutationFn: async (choice: { conversationId: string | null; target: LocalTarget | null }) => {
      if (choice.target?.computer_grant) await revokeWholeComputer(choice.target.computer_grant);
    },
    onSuccess: (_, choice) => {
      setTarget(choice.conversationId, null);
      // Revoked in the app, so the agent no longer holds it either.
      if (localAgent) rememberForAgent(localAgent.id, null);
    },
    onError: fail,
  });

  const linked = device?.linked === true;
  const grants = (state.data?.grants ?? []).filter(
    (grant) => coding === null || grant.mode === "full_access",
  );
  const activeGrant = grants.find((grant) => grant.path === target?.folder);
  const modes = (state.data?.modes ?? []).filter(
    (mode) => coding === null || mode === "full_access",
  );
  const selectedMode =
    coding !== null
      ? "full_access"
      : (target?.mode ?? (modes.includes("workspace_write") ? "workspace_write" : "read_only"));

  // Mutation-level callbacks survive the popover unmounting while a native
  // dialog has focus. Per-call mutate callbacks are dropped on unmount.
  const selection = useMutation({
    mutationFn: async (choice: {
      mode: LocalMode;
      linked: boolean;
      conversationId: string | null;
      target: LocalTarget | null;
    }) => {
      if (!choice.linked) {
        const status = await link.mutateAsync();
        if (!status.linked) return null;
      }
      const grant = await pick.mutateAsync(choice.mode);
      if (grant && choice.target?.computer_grant)
        await revokeWholeComputer(choice.target.computer_grant);
      return grant;
    },
    onSuccess: (grant, choice) => {
      if (!grant) return;
      const target = {
        ...choice.target,
        folder: grant.path,
        mode: grant.mode,
        ...(choice.target?.conversation_runtime && grant.mode !== "full_access"
          ? { conversation_runtime: null }
          : {}),
        computer_grant: undefined,
      };
      setTarget(choice.conversationId, target, localAgent === null);
      if (localAgent && (!target.computer_grant || target.computer_grant_agent === localAgent.id))
        rememberForAgent(localAgent.id, target);
    },
  });
  const chooseFolder = (mode: LocalMode) =>
    selection.mutate({ mode, linked, conversationId, target });

  const chooseCloud = () => {
    if (wholeComputer) clearComputer.mutate({ conversationId, target });
    else {
      setCoding(conversationId, null);
      setTarget(conversationId, null);
    }
  };

  const chooseComputer = () => {
    if (onComputer) return;
    chooseFolder(selectedMode);
  };

  return (
    <NativeDisclosure className="group border-foreground/8 border-b py-3">
      <summary className="flex cursor-pointer list-none items-center gap-2 text-[13px] font-medium [&::-webkit-details-marker]:hidden">
        <FolderOpen className="text-muted-foreground size-4" aria-hidden />
        <span>{t("title")}</span>
        <span
          className="text-muted-foreground ml-auto max-w-44 truncate text-xs font-normal"
          title={target?.folder}
        >
          {target
            ? target.computer_grant
              ? t("wholeComputer")
              : folderName(target.folder)
            : t(localAgent ? "asksFirst" : agentEnabled ? "cloud" : "off")}
        </span>
      </summary>
      <div className="mt-3">
        <div className="mb-2 flex justify-end">
          <ContextHelp>{t("accessHint")}</ContextHelp>
        </div>
        <div
          role="radiogroup"
          aria-label={t("title")}
          className="bg-foreground/[0.04] grid grid-cols-2 gap-1 rounded-xl p-1"
        >
          {(
            [
              {
                key: "cloud",
                icon: Cloud,
                active: !onComputer,
                onClick: chooseCloud,
              },
              {
                key: "computer",
                icon: Laptop,
                active: onComputer,
                onClick: chooseComputer,
              },
            ] as const
          ).map(({ key, icon: Icon, active, onClick }) => (
            <button
              key={key}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={
                link.isPending ||
                pick.isPending ||
                selection.isPending ||
                (key === "cloud" && localAgent !== null) ||
                (key === "computer" && (device === undefined || modes.length === 0))
              }
              title={key === "cloud" && localAgent ? t("noCloud") : undefined}
              aria-busy={key === "computer" && link.isPending}
              onClick={onClick}
              className={cn(
                "focus-visible:ring-ring inline-flex min-h-9 min-w-0 items-center justify-center gap-2 rounded-lg px-2 py-2 text-xs font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none",
                active
                  ? "bg-background text-foreground shadow-sm"
                  : "text-foreground/70 hover:bg-foreground/[0.04]",
                "disabled:cursor-wait disabled:opacity-45",
              )}
            >
              <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden />
              {t(
                key === "computer" && link.isPending
                  ? "linking"
                  : key === "cloud" && !agentEnabled
                    ? "off"
                    : key,
              )}
            </button>
          ))}
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="mt-2 w-full"
          disabled={device === undefined || computer.isPending || clearComputer.isPending}
          onClick={() =>
            wholeComputer
              ? clearComputer.mutate({ conversationId, target })
              : computer.mutate({ conversationId, linked, target })
          }
        >
          <Laptop aria-hidden />
          {t(wholeComputer ? "revokeComputer" : "wholeComputer")}
        </Button>
        {wholeComputer && (
          <p role="status" className="text-muted-foreground mt-2 text-xs leading-relaxed">
            {localAgent && target.computer_grant_agent === localAgent.id
              ? t("agentComputerConsent", { agent: localAgent.name })
              : t("computerConsent")}
          </p>
        )}
        {localAgent && !onComputer && (
          <p className="text-muted-foreground mt-2 text-xs leading-relaxed">{t("noCloud")}</p>
        )}
        {!linked && <p className="text-muted-foreground mt-2 text-xs">{t("notLinked")}</p>}
        {linked && device?.connected === false && (
          <p className="text-muted-foreground mt-2 text-xs">{t("offline")}</p>
        )}

        {onComputer && linked && !wholeComputer && (
          <div className="mt-3 space-y-1">
            {grants.length > 0 && (
              <div role="radiogroup" aria-label={t("folders")} className="space-y-1">
                {grants.map((grant) => {
                  const active = target?.folder === grant.path;
                  return (
                    <div
                      key={grant.path}
                      className={cn(
                        "flex items-center gap-2 rounded-xl px-3 py-2 transition-colors",
                        active ? "bg-foreground/[0.06]" : "hover:bg-foreground/[0.04]",
                      )}
                    >
                      <button
                        type="button"
                        role="radio"
                        aria-checked={active}
                        onClick={() =>
                          setTarget(conversationId, {
                            ...target,
                            folder: grant.path,
                            mode: grant.mode,
                            ...(target?.conversation_runtime && grant.mode !== "full_access"
                              ? { conversation_runtime: null }
                              : {}),
                          })
                        }
                        className="min-w-0 flex-1 text-left"
                        title={grant.path}
                      >
                        <span className="text-foreground block truncate text-xs font-medium">
                          {folderName(grant.path)}
                        </span>
                        <span className="text-muted-foreground block text-xs">
                          {t(`mode.${grant.mode}`)}
                        </span>
                      </button>
                      <button
                        type="button"
                        aria-label={t("revoke", { folder: folderName(grant.path) })}
                        onClick={() => {
                          if (active) setTarget(conversationId, null);
                          useWorkOnStore.getState().forgetFolder(grant.path);
                          revoke.mutate(grant.path);
                        }}
                        className="text-muted-foreground hover:text-foreground rounded p-1"
                      >
                        <X className="h-3.5 w-3.5" aria-hidden />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
            {activeGrant && <FolderInstructionsChoice grant={activeGrant} />}
            {target !== null && (
              <NativeConversationControl
                codexEnabled={nativeRuntimes?.codex === true}
                claudeEnabled={nativeRuntimes?.claude_code === true}
                externalEnabled={nativeRuntimes?.external === true}
                registrations={registrations}
                target={target}
                onChange={(next) => setTarget(conversationId, next)}
              />
            )}
            {target !== null && services.length > 0 && (
              <div className="space-y-2 py-2">
                <label className="block text-xs">
                  {t("model")}
                  <NativeSelect
                    aria-label={t("model")}
                    value={target.model_service ?? ""}
                    className="mt-1 px-2"
                    onChange={(event) =>
                      setTarget(conversationId, {
                        ...target,
                        model_service: event.target.value || null,
                        ...(target.conversation_runtime ? { conversation_runtime: null } : {}),
                      })
                    }
                  >
                    <option value="">{t("agentModel")}</option>
                    {services
                      .filter((service) => service.kind === "model")
                      .map((service) => (
                        <option key={service.id} value={service.id}>
                          {service.name} · {service.model}
                        </option>
                      ))}
                  </NativeSelect>
                </label>
                {(target.mcp_services?.length ?? 0) >= 8 && (
                  <p className="text-muted-foreground text-xs">{t("mcpLimit")}</p>
                )}
                {services
                  .filter((service) => service.kind === "mcp")
                  .map((service) => (
                    <label key={service.id} className="flex min-h-10 items-center gap-2 text-xs">
                      <input
                        type="checkbox"
                        className={NATIVE_CHOICE}
                        checked={(target.mcp_services ?? []).includes(service.id)}
                        disabled={
                          (target.mcp_services?.length ?? 0) >= 8 &&
                          !(target.mcp_services ?? []).includes(service.id)
                        }
                        onChange={(event) =>
                          setTarget(conversationId, {
                            ...target,
                            mcp_services: event.target.checked
                              ? [...(target.mcp_services ?? []), service.id]
                              : (target.mcp_services ?? []).filter((id) => id !== service.id),
                          })
                        }
                      />
                      {service.name}
                    </label>
                  ))}
              </div>
            )}
            <div className="border-foreground/10 space-y-3 border-t pt-3">
              <label className="block space-y-1.5">
                <span className="text-muted-foreground text-xs font-medium">
                  {t("folderAccess")}
                </span>
                <span className="relative block">
                  <NativeSelect
                    value={selectedMode}
                    disabled={modes.length === 0 || pick.isPending}
                    onChange={(event) => {
                      const mode = modes.find((mode) => mode === event.target.value);
                      if (mode && mode !== target?.mode) chooseFolder(mode);
                    }}
                    className="h-9 appearance-none pr-8 text-xs"
                    aria-describedby={modeHintId}
                  >
                    {modes.map((mode) => (
                      <option key={mode} value={mode}>
                        {t(`mode.${mode}`)}
                      </option>
                    ))}
                  </NativeSelect>
                  <ChevronDown
                    className="text-muted-foreground pointer-events-none absolute top-1/2 right-3 h-3.5 w-3.5 -translate-y-1/2"
                    aria-hidden
                  />
                </span>
              </label>
              <p id={modeHintId} className="text-muted-foreground text-xs leading-relaxed">
                {t(`modeHint.${selectedMode}`)}
              </p>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={pick.isPending || modes.length === 0}
                onClick={() => chooseFolder(selectedMode)}
                className="w-full justify-center"
              >
                <FolderOpen aria-hidden />
                {t("pick")}
              </Button>
            </div>
          </div>
        )}
      </div>
    </NativeDisclosure>
  );
}
