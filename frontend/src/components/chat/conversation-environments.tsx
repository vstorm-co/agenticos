"use client";

import { useEffect, useEffectEvent, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { FolderOpen } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui";
import { useConversationEnvironments } from "@/hooks/use-conversation-environments";
import type { EnvironmentExecutionTarget } from "@/lib/conversation-environments-api";
import { workspaceActivityScope, type WorkspaceActivity } from "@/lib/workspace-activity";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { useBrowserPanelStore } from "@/stores/browser-panel-store";
import { isRunning, type Browse } from "@/lib/browse";
import { useSourcesPanelStore } from "@/stores/sources-panel-store";
import { useRequiredChatWorkspace, type WorkspaceEnvironment } from "./chat-workspace-context";
import { ChatWorkspaceFrame } from "./chat-workspace-frame";
import { ConversationEnvironmentView } from "./conversation-environment-view";
import { LocalDesktopView } from "./local-desktop-view";

interface Props {
  conversationId: string | null;
  hasMessages: boolean;
  agentId: string;
  panels: readonly WorkspaceEnvironment[];
  browses: readonly Browse[];
  activity?: WorkspaceActivity | null;
  target: EnvironmentExecutionTarget;
  buttonSlot: HTMLElement | null;
  localDesktop?: boolean;
  localUnavailable?: string | null;
}

/** One click restores the last available workspace pane; viewing never provisions a provider. */
export function ConversationEnvironments({
  conversationId,
  hasMessages,
  agentId,
  panels,
  browses,
  activity,
  target,
  buttonSlot,
  localDesktop = false,
  localUnavailable = null,
}: Props) {
  const t = useTranslations("chat.workspace");
  const status = useTranslations("chat.environmentView");
  const common = useTranslations("common");
  const controls = useTranslations("chat.controls");
  const workspace = useRequiredChatWorkspace();
  const trigger = useRef<HTMLButtonElement>(null);
  const [opening, setOpening] = useState(false);
  const [failed, setFailed] = useState(false);
  const selected = workspace.environment;
  const visible =
    selected !== null && workspace.activePanel === selected && panels.includes(selected);
  const browserActive =
    workspace.browserId !== null &&
    workspace.activePanel === "browser" &&
    panels.includes("browser");
  const environments = useConversationEnvironments(
    conversationId,
    agentId,
    opening || visible || browserActive,
    target,
  );
  const { refresh } = environments;
  const owner = useAuthStore((state) => state.sessionOwnerId ?? state.user?.id ?? null);
  const actor = useAuthStore((state) => state.user?.id ?? null);
  const org = useOrgStore((state) => state.activeOrgId);
  const activityScope = workspaceActivityScope(owner, actor, org, conversationId, agentId, target);
  const openedActivity = useRef<string | null>(null);
  const openedDesktopRun = useRef<string | null>(null);
  const routedLegacyActivity = useRef<string | null>(null);
  const browserPanel = useBrowserPanelStore.useApi();
  const latestDesktop = browses.findLast(
    (browse) =>
      !browse.navigable && !browse.nativeId && (browse.localDesktop || browse.environmentId),
  );
  const localBrowse = latestDesktop?.localDesktop ? latestDesktop : null;
  const localDesktopRunId = localBrowse?.runId ?? null;
  const localDesktopCallId = localBrowse?.callId ?? null;
  // The selected workspace can route an auto backend to this screen without the toggle.
  const showLocalPane = localDesktop || localBrowse !== null;
  const showActivity = useEffectEvent((panel: WorkspaceEnvironment) => {
    if (workspace.activePanel === "desktop" && workspace.desktopPinned) return false;
    workspace.openEnvironment(panel);
    return true;
  });
  const routeLegacyActivity = useEffectEvent((key: string, callId: string, openingNow: boolean) => {
    const request = JSON.stringify([key, callId]);
    if (routedLegacyActivity.current === request) return;
    routedLegacyActivity.current = request;
    if (openingNow || workspace.activePanel === "browser") browserPanel.getState().open(callId);
  });
  useEffect(() => {
    if (!activity || activity.scope !== activityScope || !panels.includes(activity.panel)) return;
    const key = JSON.stringify([activity.scope, activity.id]);
    // tool_call frames usually carry run_id; fall back to the desktop window so a
    // missing id cannot treat the next call in the same run as a new open.
    const desktopRunId = activity.runId ?? localDesktopRunId ?? localDesktopCallId;
    const desktopRun =
      activity.panel === "desktop" && desktopRunId
        ? JSON.stringify([activity.scope, desktopRunId])
        : activity.panel === "desktop"
          ? openedDesktopRun.current
          : null;
    let openingNow = false;
    if (openedActivity.current !== key) {
      openedActivity.current = key;
      // Open immediately, but give each desktop run only one chance to open the pane.
      if (desktopRun === null || openedDesktopRun.current !== desktopRun) {
        if (activity.panel === "desktop")
          openedDesktopRun.current =
            desktopRun ?? JSON.stringify([activity.scope, desktopRunId ?? activity.id]);
        openingNow = showActivity(activity.panel);
      }
    }
    if (activity.legacyBrowserCallId)
      routeLegacyActivity(key, activity.legacyBrowserCallId, openingNow);
    // The first read can precede tool admission. A result refreshes readiness without reopening.
    void refresh();
  }, [activity, activityScope, localDesktopRunId, localDesktopCallId, panels, refresh]);
  const activityEnvironmentId = browses.find(
    (browse) => browse.callId === workspace.browserId,
  )?.environmentId;
  const selectOwnedBrowser = useEffectEvent(() => {
    if (workspace.activePanel === "browser" && workspace.environment === null)
      workspace.openEnvironment("browser");
  });
  useEffect(() => {
    if (!browserActive || conversationId === null) return;
    let current = true;
    void refresh().then((result) => {
      if (result === null) return;
      const owned = result.data?.items.find((item) => item.kind === "browser");
      if (
        current &&
        !result.error &&
        owned !== undefined &&
        owned.id !== null &&
        owned.id === activityEnvironmentId &&
        (owned.state === "ready" || owned.state === "starting")
      )
        selectOwnedBrowser();
    });
    return () => {
      current = false;
    };
  }, [
    browserActive,
    conversationId,
    agentId,
    target,
    workspace.browserId,
    activityEnvironmentId,
    refresh,
  ]);

  const desktopActivity = browses.findLast(
    (browse) => browse.environmentId && !browse.navigable && !browse.nativeId && isRunning(browse),
  );
  const desktopEnvironmentId = desktopActivity?.environmentId;
  const desktopCallId = desktopActivity?.callId;
  const openedDesktop = useRef(new Set<string>());
  const showDesktop = useEffectEvent(() => {
    if (workspace.activePanel === null && !useSourcesPanelStore.getState().isOpen)
      workspace.openEnvironment("desktop");
  });
  useEffect(() => {
    if (
      activity != null ||
      conversationId === null ||
      !panels.includes("desktop") ||
      !desktopEnvironmentId ||
      openedDesktop.current.has(desktopEnvironmentId)
    )
      return;
    let current = true;
    void refresh().then((result) => {
      const owned = result?.data?.items.find((item) => item.kind === "desktop");
      if (
        current &&
        result &&
        !result.error &&
        owned?.id === desktopEnvironmentId &&
        (owned.state === "ready" || owned.state === "starting")
      ) {
        openedDesktop.current.add(desktopEnvironmentId);
        showDesktop();
      }
    });
    return () => {
      current = false;
    };
  }, [
    activity,
    conversationId,
    agentId,
    target,
    panels,
    desktopEnvironmentId,
    desktopCallId,
    refresh,
  ]);
  const openedLocal = useRef<string | null>(null);
  const showLocalDesktop = useEffectEvent((newRun: boolean) => {
    if (useSourcesPanelStore.getState().isOpen) return;
    if (workspace.activePanel !== null) return;
    // A pin can restore a later run, while collapse still holds for the current run.
    if (workspace.lastPanel === "desktop" && !(workspace.desktopPinned && newRun)) return;
    workspace.openEnvironment("desktop");
  });
  useEffect(() => {
    if (!panels.includes("desktop") || conversationId === null) return;
    if (localBrowse === null || !isRunning(localBrowse)) return;
    const key = JSON.stringify([activityScope, localBrowse.runId ?? localBrowse.callId]);
    if (openedLocal.current === key) return;
    const newRun = openedLocal.current !== null;
    openedLocal.current = key;
    if (openedDesktopRun.current === key) return;
    if (localBrowse.runId) openedDesktopRun.current = key;
    showLocalDesktop(newRun);
  }, [activityScope, localBrowse, panels, conversationId]);

  async function openWorkspace() {
    if (workspace.activePanel !== null) {
      workspace.close();
      return;
    }
    const last = workspace.activePanel ?? workspace.lastPanel;
    if (
      last === "files" ||
      (last === "apps" && !!workspace.selectedApp) ||
      (last === "visuals" && workspace.selection !== null) ||
      ((last === "browser" || last === "desktop") &&
        (panels.includes(last) || (last === "browser" && workspace.browserId !== null)))
    ) {
      workspace.openPanel(last, trigger.current);
      return;
    }
    if (workspace.browserId !== null) {
      workspace.openPanel("browser", trigger.current);
      return;
    }
    if (panels.includes("desktop") && showLocalPane) {
      workspace.openEnvironment("desktop", trigger.current);
      return;
    }
    setOpening(true);
    setFailed(false);
    try {
      const result = await refresh();
      if (result === null) return; // The query's actor/organization/selection fence changed.
      if (result.error) throw result.error;
      const ready = result.data?.items.find(
        (item) =>
          panels.includes(item.kind) && (item.state === "ready" || item.state === "starting"),
      );
      if (ready) workspace.openEnvironment(ready.kind, trigger.current);
      else workspace.openPanel("files", trigger.current);
    } catch {
      setFailed(true);
      const fallback = panels[0];
      if (fallback) workspace.openEnvironment(fallback, trigger.current);
      else workspace.openPanel("files", trigger.current);
    } finally {
      setOpening(false);
    }
  }

  return (
    <>
      {buttonSlot &&
        createPortal(
          <span data-tour="chat-environments" className="inline-flex">
            <Button
              ref={trigger}
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t(workspace.activePanel === null ? "open" : "close")}
              title={
                conversationId === null || !hasMessages
                  ? controls("afterFirstMessage")
                  : t(workspace.activePanel === null ? "open" : "close")
              }
              data-tour="chat-workspace-open"
              className="touch-hit size-8 shrink-0"
              disabled={conversationId === null || !hasMessages || opening}
              loading={opening}
              aria-busy={opening}
              aria-expanded={workspace.activePanel !== null}
              onClick={() => {
                if (conversationId !== null && hasMessages) void openWorkspace();
              }}
            >
              <FolderOpen className="size-4" aria-hidden />
            </Button>
          </span>,
          buttonSlot,
        )}
      {panels.map((kind) => {
        const environment = environments.items?.find((item) => item.kind === kind);
        const active = visible && selected === kind;
        const needsPairedDevice =
          kind === "desktop" &&
          localBrowse === null &&
          !localUnavailable &&
          environment?.refusal?.code === "local_device_required";
        const localPane = kind === "desktop" && showLocalPane && !needsPairedDevice;
        return (
          <ChatWorkspaceFrame key={kind} panel={kind} environment>
            {localPane ? (
              <LocalDesktopView
                browse={localBrowse}
                visible={active}
                unavailable={localUnavailable}
              />
            ) : failed || environments.error ? (
              <div role="alert" className="space-y-3 p-4 text-sm">
                <p>{status("loadFailed")}</p>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setFailed(false);
                    void environments.refresh();
                  }}
                >
                  {common("retry")}
                </Button>
              </div>
            ) : environment && conversationId !== null ? (
              <ConversationEnvironmentView
                conversationId={conversationId}
                environment={environment}
                visible={active}
                workspaceOpen={workspace.activePanel !== null}
                onState={environments.remember}
                onStart={async () => {
                  return await environments.start({
                    conversation: conversationId,
                    agent: agentId,
                    kind,
                  });
                }}
                onEnd={() =>
                  environments.end({ conversation: conversationId, agent: agentId, kind })
                }
                onRefresh={async () => {
                  const result = await environments.refresh();
                  if (result?.error) throw result.error;
                }}
                isStarting={environments.isStarting}
                isEnding={environments.isEnding}
              />
            ) : (
              <div role="status" className="text-muted-foreground p-4 text-sm">
                {status("loading")}
              </div>
            )}
          </ChatWorkspaceFrame>
        );
      })}
    </>
  );
}
