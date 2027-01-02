"use client";

import { useTranslations } from "next-intl";

import { useSandboxConnections, useSandboxPolicy } from "@/hooks";
import { holdsSessions, primaryConnection } from "@/lib/dashboard/sandbox";
import type { SandboxPolicy } from "@/lib/sandbox-connections-api";
import { WidgetFrame } from "../widget-frame";

import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { Box } from "lucide-react";
import { CardRows } from "../primitives/card-rows";
import { Tile } from "../primitives/status-list";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 4;

/**
 * What the host allows: the runtimes an agent may ask for, and the ceilings.
 *
 * Read-only by design rather than by omission. These are `sandboxd`'s own boot
 * configuration, and an endpoint letting a browser change them would be an
 * endpoint that reconfigures the process holding the Docker socket. They are here
 * so that what is in force is *visible* - an operator whose agents keep dying on
 * a memory limit has somewhere to look.
 *
 * This is also where `max_sessions` and `max_open_sessions` belong. They are
 * ceilings for every organization on the host, so there is no count of ours to
 * put against them; naming them host-wide is the honest rendering, and the
 * capacity card draws the one fraction that does divide cleanly.
 */
export function SandboxPolicyWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.sandbox-policy");
  const { connections, isLoading, error, refresh } = useSandboxConnections();
  const host = primaryConnection(connections);
  // Daytona publishes no allowlist of its own, so it is not asked: what it
  // permits is an account setting on their side.
  const asked = host !== null && holdsSessions(host) ? host.id : null;
  const policy = useSandboxPolicy(asked);

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error !== null ? (
        <WidgetErrorBody onRetry={() => void refresh()} />
      ) : host === null ? (
        <WidgetEmpty widget="sandbox-policy" />
      ) : asked === null ? (
        <p className="text-muted-foreground text-sm">{t("elsewhere.title")}</p>
      ) : policy.error !== null ? (
        <WidgetErrorBody onRetry={policy.refetch} />
      ) : policy.policy === null ? (
        // Still being asked. `policy.isLoading` is deliberately not read: the
        // absent answer is the same condition, and two ways to spell it leaves
        // one of them unreachable.
        <WidgetSkeleton />
      ) : (
        <PolicyBody policy={policy.policy} />
      )}
    </WidgetFrame>
  );
}

function PolicyBody({ policy }: { policy: SandboxPolicy }) {
  const t = useTranslations("dashboard.widgets.sandbox-policy");
  if (policy.runtimes.length === 0) {
    return <p className="text-destructive-ink text-sm">{t("noRuntime")}</p>;
  }
  return (
    <CardRows
      rows={policy.runtimes.slice(0, SHOWN).map((runtime) => ({
        id: runtime.alias,
        mark: (
          <Tile>
            <Box aria-hidden />
          </Tile>
        ),
        title: runtime.alias,
        sub: runtime.description,
        end: runtime.mem_limit
          ? t("upTo", { memory: runtime.mem_limit })
          : runtime.alias === policy.default_runtime
            ? t("default")
            : null,
      }))}
    />
  );
}
