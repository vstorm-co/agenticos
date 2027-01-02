"use client";

import { useState } from "react";
import { PlugZap } from "lucide-react";
import { useAuthStore } from "@/stores";
import { useLocale, useTranslations } from "next-intl";

import { SectionCard } from "@/components/settings/settings-section";
import { ErrorState, LoadingState } from "@/components/states";
import { Button, ConfirmDialog } from "@/components/ui";
import { useConnectedApps, usePermissions } from "@/hooks";
import { formatDate } from "@/lib/utils";
import type { ConnectedApp } from "@/types/mcp-oauth";
import { Perm } from "@/types/permissions";

/**
 * Applications connected through OAuth - Claude Code signed in through the
 * browser, say - and the control that disconnects one, revoking every token it
 * holds at once (#2059).
 */
export function ConnectedApps() {
  const t = useTranslations("mcpOauth");
  const tc = useTranslations("common");
  const locale = useLocale();
  const { can } = usePermissions();
  const { apps, isLoading, error, refetch, disconnect } = useConnectedApps();
  const userId = useAuthStore((state) => state.user?.id);
  const [leaving, setLeaving] = useState<ConnectedApp | null>(null);

  return (
    <div data-tour="connected-apps">
      <SectionCard framed title={t("connectedTitle")} description={t("connectedWhy")}>
        {isLoading ? (
          <LoadingState variant="skeleton-list" rows={2} />
        ) : error ? (
          <ErrorState
            title={t("couldNotLoad")}
            cta={{ label: tc("retry"), onClick: () => void refetch() }}
          />
        ) : apps.length === 0 ? (
          <p className="text-muted-foreground text-sm">{t("emptyWhy")}</p>
        ) : (
          <ul className="divide-border -my-3 divide-y">
            {apps.map((app) => (
              <li key={app.id} className="flex items-center gap-3 py-3">
                <span
                  aria-hidden
                  className="bg-foreground/6 text-muted-foreground grid size-9 shrink-0 place-items-center rounded-lg"
                >
                  <PlugZap className="size-4.5" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">{app.client_name}</p>
                  <p
                    className="text-muted-foreground truncate text-xs"
                    title={app.scopes.join(", ")}
                  >
                    {[
                      can(Perm.apiKeysView) && app.user_email,
                      t("scopeCount", { count: app.scopes.length }),
                      formatDate(app.created_at, locale),
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                </div>
                {/* One's own application, or anybody's with `api_keys:revoke`. */}
                {(app.user_id === userId || can(Perm.apiKeysRevoke)) && (
                  <Button size="sm" variant="ghost" onClick={() => setLeaving(app)}>
                    {t("disconnect")}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </SectionCard>
      {leaving && (
        <ConfirmDialog
          open
          onOpenChange={() => setLeaving(null)}
          title={t("disconnectTitle", { client: leaving.client_name })}
          description={t("disconnectWhy")}
          confirmLabel={t("disconnect")}
          destructive
          loading={disconnect.isPending}
          onConfirm={async () => {
            await disconnect.mutateAsync(leaving.id);
            setLeaving(null);
          }}
        />
      )}
    </div>
  );
}
