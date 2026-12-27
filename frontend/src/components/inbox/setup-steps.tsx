"use client";

import Link from "next/link";
import { Bot, Clock, Compass, Plug, Sparkles, UserPlus, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";

import { useOnboardingResume } from "@/components/onboarding/onboarding-resume-link";
import { useOnboardingReminderPolicy } from "@/components/settings/console-experience-provider";
import { Button } from "@/components/ui";
import type { ButtonProps } from "@/components/ui/button";
import { useAskAgenticOS } from "@/hooks/use-ask-agenticos";
import { useConnectedAccounts } from "@/hooks/use-connected-accounts";
import { useLocalClock } from "@/hooks/use-local-clock";
import { useMcpConnections } from "@/hooks/use-mcp-connections";
import { useMembers } from "@/hooks/use-members";
import { useModelProfiles } from "@/hooks/use-model-providers";
import { useOrganizations } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { useStart } from "@/hooks/use-start";
import { ROUTES } from "@/lib/constants";
import { shouldOfferStart } from "@/lib/onboarding-api";
import { useSetupSnoozeStore } from "@/stores/setup-snooze-store";
import { Perm } from "@/types/permissions";
import { cn } from "@/lib/utils";
import styles from "./inbox-row.module.css";

const DAY_MS = 86_400_000;

type StepId = "resume" | "model" | "task" | "connect" | "team";

export interface SetupStep {
  id: StepId;
  title: string;
  icon: LucideIcon;
  /** Where it is done; the first task opens a chat instead. */
  href?: string;
  later: () => void;
}

/**
 * What setting this organization up still needs from this person: only steps
 * their role may take, and only the ones that make sense yet.
 *
 * An unfinished guided setup covers the rest, so it stands alone. So does the
 * missing model: no agent answers without one. A step goes away by itself once
 * done, and "later" puts it off for the reminder interval from Settings.
 */
export function useSetupSteps(): SetupStep[] {
  const t = useTranslations("inbox.setup.steps");
  const scopes = useTranslations("start.scopes");
  const now = useLocalClock()?.getTime() ?? null;
  const reminders = useOnboardingReminderPolicy();
  const { can, isLoaded } = usePermissions();
  const { userId, orgId, href } = useOnboardingResume();
  const { activeOrg } = useOrganizations();
  const until = useSetupSnoozeStore((state) => state.until);
  const snooze = useSetupSnoozeStore((state) => state.snooze);
  const start = useStart(reminders.enabled);
  const resumes = !!start.data && shouldOfferStart(start.data);

  const keyOf = (id: StepId) => `${userId}:${orgId}:${id}`;
  const due = (id: StepId) => now !== null && (until[keyOf(id)] ?? 0) <= now;
  const ready = reminders.enabled && isLoaded && !!start.data && !!activeOrg && !resumes;
  const configures = can(Perm.modelsManage) && can(Perm.agentsEdit);
  const works = ready && can(Perm.agentsRun);
  const invites = ready && !activeOrg.is_personal && can(Perm.membersManage) && due("team");
  // Asked for even when the step is put off: without a model nothing else is offered.
  const models = useModelProfiles({ enabled: ready && configures });
  const connects = works && due("connect");
  const servers = useMcpConnections({ enabled: connects });
  const accounts = useConnectedAccounts("personal", { enabled: connects, provider: "all" });
  const members = useMembers(invites && orgId ? orgId : "");

  const step = (id: StepId, title: string, icon: LucideIcon, to?: string): SetupStep => ({
    id,
    title,
    icon,
    href: to,
    later: () => snooze(keyOf(id), Date.now() + reminders.snooze_days * DAY_MS),
  });

  if (!reminders.enabled || !start.data) return [];
  if (resumes) {
    if (!due("resume")) return [];
    const scope = start.data.active_scope ?? "personal";
    const resume = step("resume", scopes(`${scope}.title`), Compass, href);
    // The person's own start is put off on the server, for the dashboard's card too.
    return [
      scope === "personal"
        ? { ...resume, later: () => start.save.mutate({ dismissed: true }) }
        : resume,
    ];
  }
  if (!ready || (configures && !models.loaded)) return [];
  if (configures && models.profiles.length === 0)
    return due("model") ? [step("model", t("model"), Bot, ROUTES.VAULT)] : [];

  const steps: SetupStep[] = [];
  if (works && !start.data.has_result && due("task")) steps.push(step("task", t("task"), Sparkles));
  if (
    connects &&
    !servers.isLoading &&
    !accounts.isLoading &&
    servers.connections.length === 0 &&
    accounts.accounts.length === 0
  )
    steps.push(step("connect", t("connect"), Plug, ROUTES.MCP_SERVERS));
  if (invites && orgId && !members.isLoading && members.total === 1)
    steps.push(step("team", t("team"), UserPlus, ROUTES.ORG_MEMBERS(orgId)));
  return steps;
}

/** The one thing to press: the page a step is done on, or a chat with its first task written in. */
export function SetupAction({
  step,
  ...button
}: { step: SetupStep } & Partial<Pick<ButtonProps, "size" | "variant" | "className">>) {
  const t = useTranslations("inbox.setup.action");
  const example = useTranslations("start.first.task.plan");
  const ask = useAskAgenticOS();
  return step.href ? (
    <Button asChild {...button}>
      <Link href={step.href}>{t(step.id)}</Link>
    </Button>
  ) : (
    <Button type="button" {...button} onClick={() => ask(example("prompt"))}>
      {t(step.id)}
    </Button>
  );
}

/** "Remind me in 3 days", by the interval the person or their organization set. */
export function useSetupLaterLabel(): string {
  const t = useTranslations("start.sidebarReminder");
  return t("snoozeDays", { days: useOnboardingReminderPolicy().snooze_days });
}

export function SetupRows({ steps }: { steps: SetupStep[] }) {
  const t = useTranslations("inbox.setup");
  const later = useSetupLaterLabel();
  return (
    <ul aria-label={t("label")} className="divide-border divide-y border-t first:border-t-0">
      {steps.map((step) => (
        <li key={step.id} aria-label={step.title} className={styles.row}>
          <span
            className={cn(styles.mark, "bg-muted grid place-items-center rounded-lg")}
            aria-hidden
          >
            <step.icon className="size-4" />
          </span>
          <div className="min-w-0">
            <p className={styles.title}>{step.title}</p>
            <span className={styles.metadata}>{t("label")}</span>
          </div>
          <div className={cn(styles.controls, styles.actions)}>
            <SetupAction step={step} size="sm" variant="secondary" className="touch-hit h-9" />
            <Button
              type="button"
              size="icon"
              variant="ghost"
              className="text-muted-foreground touch-hit size-9"
              aria-label={later}
              title={later}
              onClick={step.later}
            >
              <Clock className="size-4" aria-hidden />
            </Button>
          </div>
        </li>
      ))}
    </ul>
  );
}
