"use client";

import { useState } from "react";
import Link from "next/link";
import { Check, ChevronRight, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui";
import { useMembers } from "@/hooks/use-members";
import { useModelProfiles } from "@/hooks/use-model-providers";
import { useOrganizations } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { useStart } from "@/hooks/use-start";
import { ROUTES } from "@/lib/constants";
import { useAuthStore } from "@/stores";
import { Perm } from "@/types/permissions";

type ItemId = "ai" | "team" | "access" | "mfa" | "budget" | "branding";

interface Stored {
  opened: ItemId[];
  hidden: boolean;
}

const storageKey = (orgId: string) => `agenticos:finish-setup:${orgId}`;

function read(orgId: string): Stored {
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(storageKey(orgId)) ?? "{}");
    if (typeof stored !== "object" || stored === null) return { opened: [], hidden: false };
    const opened = "opened" in stored && Array.isArray(stored.opened) ? stored.opened : [];
    return {
      opened: opened.filter((id): id is ItemId => typeof id === "string"),
      hidden: "hidden" in stored && stored.hidden === true,
    };
  } catch {
    return { opened: [], hidden: false };
  }
}

function write(orgId: string, value: Stored) {
  try {
    window.localStorage.setItem(storageKey(orgId), JSON.stringify(value));
  } catch {
    // Nowhere to keep it; the list comes back on the next visit.
  }
}

/**
 * What the quick setup left at its defaults, for whoever runs the organization.
 *
 * Two items know when they are done - a model connected, a second member - and
 * the rest are decisions with a working default, so opening one counts. Which
 * were opened, and closing the list, are kept in this browser.
 */
export function FinishSetup({ orgId }: { orgId: string }) {
  const t = useTranslations("dashboard.finishSetup");
  const { can, isLoaded } = usePermissions();
  const appAdmin = useAuthStore((state) => state.user?.is_app_admin === true);
  const { activeOrg } = useOrganizations();
  const start = useStart();
  const manages = isLoaded && can(Perm.orgSettings);
  const { profiles, loaded } = useModelProfiles({ enabled: manages });
  const members = useMembers(manages ? orgId : "");
  const [stored, setStored] = useState<Stored>(() => read(orgId));
  if (!manages || stored.hidden || !start.data?.completed || activeOrg?.is_personal) return null;
  const offered: { id: ItemId; href: string; done: boolean }[] = [
    { id: "ai", href: ROUTES.VAULT, done: loaded && profiles.length > 0 },
    { id: "team", href: ROUTES.ORG_MEMBERS(orgId), done: members.total > 1 },
    ...(appAdmin
      ? [{ id: "access" as const, href: `${ROUTES.ADMIN_SETTINGS}?section=access`, done: false }]
      : []),
    { id: "mfa", href: ROUTES.ORG_MEMBERS(orgId), done: activeOrg?.require_mfa === true },
    { id: "budget", href: ROUTES.ORG_SETTINGS(orgId), done: false },
    ...(appAdmin
      ? [
          {
            id: "branding" as const,
            href: `${ROUTES.ADMIN_SETTINGS}?section=identity`,
            done: false,
          },
        ]
      : []),
  ];
  const items = offered.map((item) => ({
    ...item,
    done: item.done || stored.opened.includes(item.id),
  }));
  const left = items.filter((item) => !item.done).length;
  if (left === 0) return null;
  const update = (next: Stored) => {
    setStored(next);
    write(orgId, next);
  };
  return (
    <section aria-label={t("title")} className="bg-card rounded-xl border p-5">
      <header className="flex items-start justify-between gap-3">
        <div className="space-y-1">
          <h2 className="font-semibold">{t("title")}</h2>
          <p className="text-muted-foreground text-sm">
            {t("hint", { left, total: items.length })}
          </p>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label={t("hide")}
          title={t("hide")}
          onClick={() => update({ ...stored, hidden: true })}
        >
          <X aria-hidden />
        </Button>
      </header>
      <ul className="mt-4 divide-y">
        {items.map((item) => (
          <li key={item.id}>
            <Link
              href={item.href}
              className="hover:bg-muted/40 -mx-2 flex items-center gap-3 rounded-lg px-2 py-2.5"
              onClick={() => {
                if (!stored.opened.includes(item.id))
                  update({ ...stored, opened: [...stored.opened, item.id] });
              }}
            >
              <span
                className={
                  item.done
                    ? "bg-foreground text-background flex size-5 shrink-0 items-center justify-center rounded-full"
                    : "border-border size-5 shrink-0 rounded-full border"
                }
                aria-hidden
              >
                {item.done && <Check className="size-3" />}
              </span>
              <span className="min-w-0 flex-1">
                <span
                  className={item.done ? "text-muted-foreground text-sm" : "text-sm font-medium"}
                >
                  {t(`items.${item.id}`)}
                </span>
                {!item.done && (
                  <span className="text-muted-foreground block text-xs">
                    {t(`items.${item.id}Hint`)}
                  </span>
                )}
              </span>
              <span className="sr-only">{item.done ? t("done") : t("todo")}</span>
              <ChevronRight className="text-muted-foreground size-4 shrink-0" aria-hidden />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
