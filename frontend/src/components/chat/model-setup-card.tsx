"use client";

import Link from "next/link";
import {
  ArrowUpRight,
  ChevronRight,
  HardDrive,
  KeyRound,
  ShieldCheck,
  UserRound,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import { StartCompanions } from "@/components/onboarding/start-companions";
import { usePermissions } from "@/hooks/use-permissions";
import { useStart } from "@/hooks/use-start";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";
import styles from "./model-setup-card.module.css";

/** A setup receipt, not a generated answer or a successful AI run. */
export function ModelSetupCard({
  agentId,
  interactive = false,
  canConfigure,
}: {
  agentId?: string;
  interactive?: boolean;
  canConfigure?: boolean;
}) {
  const t = useTranslations("chat.modelSetup");
  return (
    <div className={styles.reply}>
      <section className={styles.card} aria-label={t("title")}>
        <div className={styles.artwork} aria-hidden="true">
          <span className={styles.key}>
            <KeyRound size={26} strokeWidth={1.5} />
          </span>
          <StartCompanions members={["pebble", "mochi", "byte"]} />
        </div>
        <div className={styles.body}>
          <p className={styles.label}>{t("eyebrow")}</p>
          <h3>{t("title")}</h3>
          <p>{t("description")}</p>
          {interactive && agentId && <SetupActions agentId={agentId} canConfigure={canConfigure} />}
          <p className={styles.notice}>
            <ShieldCheck size={14} aria-hidden />
            {t("notice")}
          </p>
        </div>
      </section>
    </div>
  );
}
/**
 * The three ways a model arrives, as choices rather than numbered steps: a
 * subscription the person already pays for, a provider key, or a model on
 * their own machine. A subscription is personal, so everybody is offered it;
 * a key and an endpoint are the organization's and need connection rights.
 */
function SetupActions({ agentId, canConfigure }: { agentId: string; canConfigure?: boolean }) {
  const t = useTranslations("chat.modelSetup");
  const { can, isLoaded } = usePermissions();
  const start = useStart();
  if (!isLoaded) return null;
  const configures = canConfigure !== false && can(Perm.connectionsManage) && can(Perm.agentsEdit);
  const builder = `/agents/${agentId}?highlight=agent-model-picker`;
  const email = start.data?.support_email;
  return (
    <>
      <ul className={styles.options} aria-label={t("optionsLabel")}>
        <SetupOption
          href={ROUTES.SETTINGS_SUBSCRIPTIONS}
          icon={UserRound}
          title={t("subscription")}
          hint={t("subscriptionHint")}
        />
        {configures && (
          <>
            <SetupOption
              href={builder}
              icon={KeyRound}
              title={t("apiKey")}
              hint={t("apiKeyHint")}
            />
            <SetupOption href={builder} icon={HardDrive} title={t("local")} hint={t("localHint")} />
          </>
        )}
      </ul>
      {!configures && (
        <div className={styles.owner}>
          <p>{t("ownerHint")}</p>
          {email && (
            <a href={`mailto:${email}`} className={styles.ownerLink}>
              {t("contact")}
              <ArrowUpRight size={14} aria-hidden />
            </a>
          )}
        </div>
      )}
    </>
  );
}

function SetupOption({
  href,
  icon: Icon,
  title,
  hint,
}: {
  href: string;
  icon: LucideIcon;
  title: string;
  hint: string;
}) {
  return (
    <li>
      <Link className={styles.option} href={href}>
        <Icon size={18} aria-hidden />
        <span className={styles.optionText}>
          <span className={styles.optionTitle}>{title}</span>
          <span className={styles.optionHint}>{hint}</span>
        </span>
        <ChevronRight size={16} aria-hidden />
      </Link>
    </li>
  );
}
