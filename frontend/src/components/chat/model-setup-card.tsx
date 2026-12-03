"use client";

import { useContext } from "react";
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
import { useAssistant } from "@/hooks/use-assistant";
import { usePermissions } from "@/hooks/use-permissions";
import { useStart } from "@/hooks/use-start";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";
import { ArchitectChatContext } from "./main-chat-context";
import styles from "./model-setup-card.module.css";

/**
 * Whether the reader can connect this agent's model themselves - the rule the
 * server words its setup reply by (`ShippedAgentService.may_connect_model`):
 * managing connections and editing the agent, and for the Architect, whose
 * model is the organization's assistant's, `org:settings` as well
 * (`canConfigure`, read from the assistant inside its window). `null` until
 * that is known.
 */
export function useConnectsModel(canConfigure?: boolean): boolean | null {
  const { can, isLoaded } = usePermissions();
  const architect = useContext(ArchitectChatContext);
  const asks = architect && canConfigure === undefined;
  const { assistant } = useAssistant({ enabled: asks });
  if (!isLoaded || (asks && !assistant)) return null;
  const configures = canConfigure ?? (asks ? assistant?.can_configure === true : true);
  return configures && can(Perm.connectionsManage) && can(Perm.agentsEdit);
}

/**
 * Why an agent cannot answer yet, and what the reader can do about it: connect
 * a model, or ask an administrator who can. `reply` marks the card under a
 * setup response, which says no AI ran; before anything is sent there is
 * nothing to say that about.
 */
export function ModelSetupCard({
  agentId,
  interactive = false,
  canConfigure,
  reply = true,
}: {
  agentId?: string;
  interactive?: boolean;
  canConfigure?: boolean;
  reply?: boolean;
}) {
  const t = useTranslations("chat.modelSetup");
  const connects = useConnectsModel(canConfigure);
  // Until it is known, nobody is told to connect something they may not.
  const own = connects === true;
  return (
    <div className={styles.reply}>
      <section className={styles.card} aria-label={own ? t("title") : t("memberTitle")}>
        <div className={styles.artwork} aria-hidden="true">
          <span className={styles.key}>
            <KeyRound size={26} strokeWidth={1.5} />
          </span>
          <StartCompanions members={["pebble", "mochi", "byte"]} />
        </div>
        <div className={styles.body}>
          <p className={styles.label}>{t("eyebrow")}</p>
          <h3>{own ? t("title") : t("memberTitle")}</h3>
          <p>{own ? t("description") : t("memberDescription")}</p>
          {interactive && agentId && connects !== null && (
            <SetupActions agentId={agentId} connects={connects} />
          )}
          {reply && (
            <p className={styles.notice}>
              <ShieldCheck size={14} aria-hidden />
              {t("notice")}
            </p>
          )}
        </div>
      </section>
    </div>
  );
}
/**
 * The three ways a model arrives, as choices rather than numbered steps: a
 * subscription the person already pays for, a provider key, or a model on
 * their own machine. A reader who cannot connect one is pointed at the
 * administrator instead - the chat would not let them pick a subscription
 * model either, so offering one would lead nowhere.
 */
function SetupActions({ agentId, connects }: { agentId: string; connects: boolean }) {
  const t = useTranslations("chat.modelSetup");
  const start = useStart();
  if (!connects) {
    const data = start.data;
    return (
      <div className={styles.owner}>
        <p>{t("ownerHint")}</p>
        {data?.support_email && (
          <a
            href={`mailto:${data.support_email}?subject=${encodeURIComponent(
              t("contactSubject", { organization: data.organization_name }),
            )}`}
            className={styles.ownerLink}
          >
            {t("contact")}
            <ArrowUpRight size={14} aria-hidden />
          </a>
        )}
      </div>
    );
  }
  const builder = `/agents/${agentId}?highlight=agent-model-picker`;
  return (
    <ul className={styles.options} aria-label={t("optionsLabel")}>
      <SetupOption
        href={ROUTES.SETTINGS_SUBSCRIPTIONS}
        icon={UserRound}
        title={t("subscription")}
        hint={t("subscriptionHint")}
      />
      <SetupOption href={builder} icon={KeyRound} title={t("apiKey")} hint={t("apiKeyHint")} />
      <SetupOption href={builder} icon={HardDrive} title={t("local")} hint={t("localHint")} />
    </ul>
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
