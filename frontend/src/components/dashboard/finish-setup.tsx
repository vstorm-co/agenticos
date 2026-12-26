"use client";

import { useState } from "react";
import Link from "next/link";
import { ChevronRight, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui";
import { useMembers } from "@/hooks/use-members";
import { useModelProfiles } from "@/hooks/use-model-providers";
import { useOrganizations } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { useStart } from "@/hooks/use-start";
import { ROUTES } from "@/lib/constants";
import { shouldOfferStart } from "@/lib/onboarding-api";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import { Perm } from "@/types/permissions";

/** How many steps a phone lists; the count above says how many there are. */
const PHONE_ROWS = 3;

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
  // A stage still open has its own card in this place, and two lists of setup
  // side by side left it unclear which one to follow.
  if (shouldOfferStart(start.data)) return null;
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
  const open = items.filter((item) => !item.done);
  if (open.length === 0) return null;
  const done = items.length - open.length;
  const update = (next: Stored) => {
    setStored(next);
    write(orgId, next);
  };
  // Only what is left, counted the way the sidebar's setup card counts it: a
  // finished step kept as a ticked row was a row that asked for nothing.
  return (
    <section aria-label={t("title")} className="bg-card rounded-xl border p-5">
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1 space-y-2">
          <h2 className="font-semibold">{t("title")}</h2>
          <div className="flex items-center gap-3">
            <span
              role="progressbar"
              aria-label={t("progress", { done, total: items.length })}
              aria-valuemin={0}
              aria-valuemax={items.length}
              aria-valuenow={done}
              className="bg-muted block h-1 w-24 overflow-hidden rounded-full"
            >
              <span
                className="bg-foreground block h-full rounded-full"
                style={{ inlineSize: `${(100 * done) / items.length}%` }}
              />
            </span>
            <span className="text-muted-foreground text-sm tabular-nums">
              {t("progress", { done, total: items.length })}
            </span>
          </div>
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
        {open.map((item, index) => (
          // Three on a phone, where six rows were a screen of reminders.
          <li key={item.id} className={cn(index >= PHONE_ROWS && "max-sm:hidden")}>
            <Link
              href={item.href}
              className="hover:bg-muted/40 -mx-2 flex items-center gap-3 rounded-lg px-2 py-2.5"
              onClick={() => {
                if (!stored.opened.includes(item.id))
                  update({ ...stored, opened: [...stored.opened, item.id] });
              }}
            >
              <span className="border-border size-5 shrink-0 rounded-full border" aria-hidden />
              <span className="min-w-0 flex-1">
                <span className="text-sm font-medium">{t(`items.${item.id}`)}</span>
                <span className="text-muted-foreground block text-xs">
                  {t(`items.${item.id}Hint`)}
                </span>
              </span>
              <ChevronRight className="text-muted-foreground size-4 shrink-0" aria-hidden />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
