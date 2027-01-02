"use client";

import { useTranslations } from "next-intl";
import { usePermissions } from "@/hooks/use-permissions";
import { useSandboxConnections, useSandboxPolicy } from "@/hooks/use-sandbox-connections";
import type { CapabilityBindingSpec, CapabilityCatalogEntry } from "@/types/agents";

/** Host readiness is read-only: it neither starts a GUI nor attaches another person's session. */
export function EnvironmentConnectionStatus({
  binding,
  definition,
  bindings,
}: {
  binding: CapabilityBindingSpec;
  definition: CapabilityCatalogEntry;
  bindings: readonly CapabilityBindingSpec[];
}) {
  const t = useTranslations("environmentConnection");
  const { can } = usePermissions();
  const browser = binding.id === "browser_use";
  const managed =
    browser &&
    definition.config_schema?.properties?.cdp_url?.["x-managed-browser"] === true &&
    (binding.config.connection ?? "built_in") === "built_in" &&
    !(typeof binding.config.cdp_url === "string" && binding.config.cdp_url.trim());
  const desktop =
    binding.id === "computer_use" &&
    (binding.config.desktop === "sandbox" ||
      ((binding.config.desktop ?? "auto") === "auto" && binding.secret_id === null));
  const relevant = binding.enabled && (managed || desktop);
  const sandbox = bindings.find((item) => item.id === "sandbox" && item.enabled);
  const service = sandbox?.config.backend === "service";
  const retainedProfile = !["run", "channel"].includes(
    String(sandbox?.config.session_scope ?? "conversation"),
  );
  const selectedId = service ? sandbox.config.connection_id : null;
  const readable = relevant && can("connections:view");
  const { connections, isLoading, error } = useSandboxConnections(readable);
  const connection =
    typeof selectedId === "string"
      ? connections.find((item) => item.id === selectedId)
      : connections.find((item) => item.is_default);
  const {
    policy,
    isLoading: checking,
    error: policyError,
  } = useSandboxPolicy(
    readable && connection?.is_active && connection.kind === "docker" ? connection.id : null,
  );
  if (!relevant) return null;
  let message: string;
  let failed = false;
  if (desktop && !service) {
    message = t("needsSandbox");
    failed = true;
  } else if (!readable) message = t("askAdministrator");
  else if (isLoading) message = t("checking");
  else if (error) {
    message = t("cannotRead", { error });
    failed = true;
  } else if (!connection) {
    message = t("missingConnection");
    failed = true;
  } else if (!connection.is_active) {
    message = t("disabled", { name: connection.name });
    failed = true;
  } else if (connection.kind !== "docker") {
    message = browser ? t("requiresSandboxd", { name: connection.name }) : t("providerRuntime");
    failed = browser;
  } else if (checking) message = t("checkingHost", { name: connection.name });
  else if (policyError) {
    message = t("hostUnavailable", { name: connection.name, error: policyError });
    failed = true;
  } else if (policy) {
    const runtime = browser ? "browser" : "desktop";
    const chosen = service ? sandbox.config.runtime : null;
    if (browser && policy.interactive_environments !== true) {
      message = t("interactiveUnavailable");
      failed = true;
    } else if (!policy.runtimes.some((item) => item.alias === runtime)) {
      message = t("runtimeMissing", { name: connection.name, runtime });
      failed = true;
    } else if (desktop && (chosen ?? connection.default_runtime) !== "desktop") {
      message = t("selectDesktop");
      failed = true;
    } else if (browser && retainedProfile && policy.persist_browser_profiles !== true) {
      message = t("profilesUnavailable");
      failed = true;
    } else message = t("ready", { name: connection.name, runtime });
  } else message = t("checkingHost", { name: connection.name });
  return (
    <div className="bg-muted/30 space-y-1 rounded-lg border p-3 text-sm" role="status">
      <p className={failed ? "text-destructive-ink" : undefined}>{message}</p>
      {managed && <p className="text-muted-foreground text-xs">{t("managedBrowser")}</p>}
      {desktop && policy && !policy.persist_desktop_home && (
        <p className="text-muted-foreground text-xs">{t("homeNotPersistent")}</p>
      )}
    </div>
  );
}
