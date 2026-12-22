"use client";
import { useAuth } from "./use-auth";
import { useAgents } from "./use-agents";
import { useAssistant } from "./use-assistant";
import { useDesktopState, useDeviceStatus, useDeviceLink } from "./use-desktop";
import { useDesktopReadiness } from "./use-desktop-readiness";
import { usePermissions } from "./use-permissions";
import { useTenantId } from "./use-organizations";
import { useAuthStore } from "@/stores";
import { desktopScope } from "@/stores/desktop-preferences-store";
import type { DeviceStatus } from "@/lib/desktop/commands";
import { SYSTEM_PERMISSIONS, type SystemPermission } from "@/lib/desktop/readiness";
import { Perm } from "@/types/permissions";

export type SetupState = "ready" | "missing" | "checking" | "error" | "unsupported";
export type SetupKey = SystemPermission | "account" | "device" | "agent" | "model" | "shortcuts";
export interface SetupItem {
  key: SetupKey;
  state: SetupState;
  href?: string;
}

/**
 * Where linking this computer stands.
 *
 * A linked computer whose socket dropped is reconnecting on its own, so it reads
 * as checking rather than missing: linking again would replace its session and
 * clear the access granted for it.
 */
export function deviceSetupState(device: { data?: DeviceStatus; error: unknown }): SetupState {
  if (device.error) return "error";
  if (!device.data) return "checking";
  if (!device.data.linked) return "missing";
  return device.data.connected ? "ready" : "checking";
}

/** Shared live facts for first connection, existing accounts and contextual repairs. */
export function useDesktopSetup() {
  const auth = useAuth();
  const userId = useAuthStore((s) => s.user?.id);
  const tenant = useTenantId();
  const scope = desktopScope(userId, tenant);
  const native = useDesktopReadiness();
  const device = useDeviceStatus();
  const link = useDeviceLink().link;
  const shell = useDesktopState();
  const agents = useAgents({ enabled: auth.isAuthenticated });
  const assistant = useAssistant({ enabled: auth.isAuthenticated });
  const { can } = usePermissions();
  const items: SetupItem[] = [
    {
      key: "account",
      state: auth.isLoading ? "checking" : auth.isAuthenticated ? "ready" : "missing",
      href: "/login",
    },
    { key: "device", state: deviceSetupState(device) },
    {
      key: "agent",
      state: !auth.isAuthenticated
        ? "checking"
        : agents.error
          ? "error"
          : agents.isLoading
            ? "checking"
            : agents.agents.some((a) => a.status === "published" && a.can_run)
              ? "ready"
              : "missing",
      href: "/agents",
    },
    modelItem(auth.isAuthenticated, agents, assistant, tenant),
    ...SYSTEM_PERMISSIONS.map((key): SetupItem => ({
      key,
      state: native.status.error
        ? "error"
        : !native.status.data
          ? "checking"
          : native.status.data[key] === "granted"
            ? "ready"
            : native.status.data[key] === "unsupported"
              ? "unsupported"
              : "missing",
    })),
    {
      key: "shortcuts",
      state: shell.error
        ? "error"
        : !shell.data
          ? "checking"
          : shell.data.shortcuts.some((s) => s.problem) ||
              !shell.data.shortcuts.some((s) => s.action === "quick_ask" && s.accelerator)
            ? "missing"
            : "ready",
      href: "/settings/shortcuts",
    },
  ];
  return {
    items,
    scope,
    revision: native.status.data?.connection_revision ?? shell.data?.connection_revision,
    native,
    link,
    canManageAgents: can(Perm.agentsEdit),
    refresh: () => {
      void native.status.refetch();
      void device.refetch();
      void shell.refetch();
      if (auth.isAuthenticated) {
        void agents.refetch();
        assistant.retry();
      }
    },
  };
}

/**
 * Whether there is a model to answer with. Read from the Architect where an
 * organization switched it on; otherwise - the default since 2026-12-10 - from
 * AgenticOS, which publishes on the organization's first usable model.
 */
function modelItem(
  authenticated: boolean,
  agents: ReturnType<typeof useAgents>,
  assistant: ReturnType<typeof useAssistant>,
  tenant: string | null,
): SetupItem {
  if (!authenticated) return { key: "model", state: "checking" };
  if (assistant.error) return { key: "model", state: "error" };
  if (assistant.isLoading) return { key: "model", state: "checking" };
  const architect = assistant.assistant;
  if (architect?.agent_id) {
    return {
      key: "model",
      state:
        architect.status === "needs_model"
          ? "missing"
          : architect.status === "ready"
            ? "ready"
            : "unsupported",
      href: architect.can_configure && tenant ? `/orgs/${tenant}/members?tab=assistant` : undefined,
    };
  }
  if (agents.error) return { key: "model", state: "error" };
  if (agents.isLoading) return { key: "model", state: "checking" };
  const starter = agents.agents.find((agent) => agent.is_starter);
  if (!starter) return { key: "model", state: "unsupported" };
  return {
    key: "model",
    state: starter.status === "published" ? "ready" : "missing",
    href: starter.can_edit ? `/agents/${starter.id}` : undefined,
  };
}
