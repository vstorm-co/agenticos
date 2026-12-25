"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { Check, ChevronRight, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { useAskAgenticOS } from "@/hooks/use-ask-agenticos";
import { useConnectedAccounts } from "@/hooks/use-connected-accounts";
import { useMcpConnections } from "@/hooks/use-mcp-connections";
import { useMembers } from "@/hooks/use-members";
import { useModelProfiles } from "@/hooks/use-model-providers";
import { useOrganizations } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { useStart } from "@/hooks/use-start";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import { useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";

const hiddenKey = (orgId: string) => `agenticos:chat-setup-hidden:${orgId}`;

function wasHidden(orgId: string): boolean {
  try {
    return window.localStorage.getItem(hiddenKey(orgId)) === "true";
  } catch {
    return false;
  }
}

/**
 * The first things to do in a new organization, on the page its owner opens
 * first. Each row knows by itself when it is done, so the list goes away once
 * all are; the settings that have a working default stay on the dashboard's own
 * list. Hiding it is kept in this browser.
 */
export function ChatSetupList() {
  const orgId = useOrgStore((state) => state.activeOrgId);
  const { can, isLoaded } = usePermissions();
  const start = useStart();
  if (!orgId || !isLoaded || !can(Perm.orgSettings) || !start.data?.completed) return null;
  return <SetupList key={orgId} orgId={orgId} hasResult={start.data.has_result} />;
}

type StepId = "model" | "task" | "connect" | "team";

function SetupList({ orgId, hasResult }: { orgId: string; hasResult: boolean }) {
  const t = useTranslations("chat.setup");
  const example = useTranslations("start.first.task.plan");
  const { can } = usePermissions();
  const [hidden, setHidden] = useState(() => wasHidden(orgId));
  const { activeOrg } = useOrganizations();
  const models = useModelProfiles({ enabled: !hidden });
  const servers = useMcpConnections({ enabled: !hidden });
  const accounts = useConnectedAccounts("personal", { enabled: !hidden, provider: "all" });
  const invites =
    activeOrg !== undefined &&
    activeOrg !== null &&
    !activeOrg.is_personal &&
    can(Perm.membersManage);
  const members = useMembers(!hidden && invites ? orgId : "");
  const ask = useAskAgenticOS();
  // Drawn once everything is known: a row that ticks itself off while the page
  // loads reads as something the person just did.
  if (
    hidden ||
    !activeOrg ||
    !models.loaded ||
    servers.isLoading ||
    accounts.isLoading ||
    (invites && members.isLoading)
  )
    return null;
  const steps: { id: StepId; done: boolean; href?: string }[] = [
    { id: "model", done: models.profiles.length > 0, href: ROUTES.VAULT },
    { id: "task", done: hasResult },
    {
      id: "connect",
      done: servers.connections.length > 0 || accounts.accounts.length > 0,
      href: ROUTES.MCP_SERVERS,
    },
    ...(invites
      ? [{ id: "team" as const, done: members.total > 1, href: ROUTES.ORG_MEMBERS(orgId) }]
      : []),
  ];
  const done = steps.filter((step) => step.done).length;
  if (done === steps.length) return null;
  const hide = () => {
    setHidden(true);
    try {
      window.localStorage.setItem(hiddenKey(orgId), "true");
    } catch {
      // Nowhere to keep it; the list comes back on the next visit.
    }
  };
  const progress = t("progress", { done, total: steps.length });
  return (
    <section
      aria-label={t("title")}
      className="chat-welcome-setup bg-card mt-5 rounded-2xl border px-4 pt-3 pb-1.5"
    >
      <header className="flex items-center gap-3">
        <h3 className="text-sm font-semibold">{t("title")}</h3>
        <span
          role="progressbar"
          aria-label={progress}
          aria-valuemin={0}
          aria-valuemax={steps.length}
          aria-valuenow={done}
          className="bg-muted block h-1 w-20 overflow-hidden rounded-full"
        >
          <span
            className="bg-foreground block h-full rounded-full"
            style={{ inlineSize: `${(100 * done) / steps.length}%` }}
          />
        </span>
        <span aria-hidden className="text-muted-foreground text-[13px] tabular-nums">
          {done}/{steps.length}
        </span>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          className="ms-auto -me-2"
          aria-label={t("hide")}
          title={t("hide")}
          onClick={hide}
        >
          <X aria-hidden />
        </Button>
      </header>
      <ul className="mt-1 divide-y max-sm:divide-y-0">
        {steps.map((step) => (
          // A phone has the greeting, this and the composer on one screen.
          <li key={step.id} className={cn(step.done && "max-sm:hidden")}>
            <Row
              done={step.done}
              href={step.href}
              onClick={step.id === "task" ? () => ask(example("prompt")) : undefined}
            >
              {t(`steps.${step.id}`)}
              {step.done && <span className="sr-only">, {t("done")}</span>}
            </Row>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Row({
  done,
  href,
  onClick,
  children,
}: {
  done: boolean;
  href?: string;
  onClick?: () => void;
  children: ReactNode;
}) {
  const row = "flex min-h-11 w-full items-center gap-3 py-2 text-start text-sm";
  if (done)
    return (
      <span className={cn(row, "text-muted-foreground")}>
        <span className="bg-success/15 text-success-ink grid size-5 shrink-0 place-items-center rounded-full">
          <Check className="size-3" aria-hidden />
        </span>
        <span className="min-w-0 flex-1">{children}</span>
      </span>
    );
  const content = (
    <>
      <span className="border-border size-5 shrink-0 rounded-full border-2" aria-hidden />
      <span className="min-w-0 flex-1 font-medium">{children}</span>
      <ChevronRight className="text-muted-foreground size-4 shrink-0 rtl:rotate-180" aria-hidden />
    </>
  );
  const active =
    "hover:text-foreground/75 focus-visible:ring-ring rounded-lg transition-colors outline-none focus-visible:ring-2";
  return href ? (
    <Link href={href} className={cn(row, active)}>
      {content}
    </Link>
  ) : (
    <button type="button" onClick={onClick} className={cn(row, active)}>
      {content}
    </button>
  );
}
