"use client";

import { useState, useSyncExternalStore } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import {
  ArrowRight,
  Building2,
  Globe2,
  Link2,
  LockKeyhole,
  Mail,
  MailPlus,
  ShieldCheck,
  Sparkles,
  UserRound,
} from "lucide-react";
import { Button } from "@/components/ui";
import { InviteLinkDialog, InviteMemberDialog } from "@/components/teams";
import {
  useDeploymentSettings,
  type DeploymentSettings,
  type DeploymentSettingsPatch,
} from "@/hooks/use-deployment-settings";
import { useInvitations } from "@/hooks/use-invitations";
import { useOrganizations } from "@/hooks/use-organizations";
import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import type { SignupMode } from "@/lib/branding";
import { isLoopbackAddress } from "@/lib/local-server";
import type { QuickUsage } from "@/lib/onboarding/quick-start";
import { qk } from "@/lib/query-keys";
import { serverOrigin } from "@/lib/server-origin";
import { useAuthStore } from "@/stores";
import { StartAccountMfa } from "./start-account-mfa";
import { AgentTurn, Answers, Choices, Replies, type ChoiceOption } from "./start-quick-chat";
import styles from "./start-quick-setup.module.css";

/**
 * Saves a deployment answer without the settings page's "Settings saved"
 * toast: in a conversation the person's own message already says what was
 * chosen. The settings query is updated with what the server returned.
 */
function useDeploymentAnswer() {
  const queryClient = useQueryClient();
  const { settings, isLoading } = useDeploymentSettings();
  const errors = useTranslations("errors");
  const t = useTranslations("start.quick");
  const [failure, setFailure] = useState<string | null>(null);
  async function answer(patch: DeploymentSettingsPatch): Promise<boolean> {
    setFailure(null);
    try {
      const saved = await apiClient.patch<DeploymentSettings>("/admin/settings", patch);
      queryClient.setQueryData(qk.admin.settings(), saved);
      return true;
    } catch (error) {
      setFailure(getErrorMessage(error, errors));
      return false;
    }
  }
  const failed = failure && (
    <AgentTurn continues>
      <p>{t("saveFailed", { reason: failure })}</p>
    </AgentTurn>
  );
  return { settings, waiting: isLoading || settings === null, answer, failed };
}

/**
 * The deployment's settings for reading answers back, fetched only where they
 * are asked about: the route refuses everyone but its administrators.
 */
export function useDeploymentAnswers(enabled: boolean) {
  const query = useQuery({
    queryKey: qk.admin.settings(),
    queryFn: () => apiClient.get<DeploymentSettings>("/admin/settings"),
    enabled,
  });
  return { settings: query.data ?? null };
}

/**
 * Whom the deployment is for. A company goes on to its name, who may join and
 * the team. A deployment for its owner alone asks none of that, and closes
 * sign-up: on an address others can reach, the default lets anybody register.
 */
export function UsageStep({
  chosen,
  onChoose,
}: {
  chosen: QuickUsage | null;
  onChoose: (usage: QuickUsage) => void;
}) {
  const t = useTranslations("start.quick.usage");
  const { settings, waiting, answer, failed } = useDeploymentAnswer();
  const [busy, setBusy] = useState<QuickUsage | null>(null);
  const options: ChoiceOption<QuickUsage>[] = [
    { id: "company", title: t("company"), hint: t("companyHint"), icon: Building2 },
    { id: "personal", title: t("personal"), hint: t("personalHint"), icon: UserRound },
  ];
  async function choose(usage: QuickUsage) {
    if (usage === "personal" && settings?.signup_mode !== "closed") {
      setBusy(usage);
      if (!(await answer({ signup_mode: "closed" }))) {
        setBusy(null);
        return;
      }
    }
    onChoose(usage);
  }
  return (
    <>
      {failed}
      <Answers>
        <Choices
          label={t("label")}
          options={options}
          chosen={chosen}
          busy={busy}
          waiting={waiting}
          onChoose={(usage) => void choose(usage)}
        />
      </Answers>
    </>
  );
}

const SIGNUP_ICONS = { invite_only: Mail, open: Globe2, closed: LockKeyhole } as const;

/** Who may create an account on the deployment. */
export function AccessStep({ onDone }: { onDone: () => void }) {
  const t = useTranslations("start.quick.access");
  const { settings, waiting, answer, failed } = useDeploymentAnswer();
  const [busy, setBusy] = useState<SignupMode | null>(null);
  const options: ChoiceOption<SignupMode>[] = (["invite_only", "open", "closed"] as const).map(
    (mode) => ({ id: mode, title: t(mode), hint: t(`${mode}Hint`), icon: SIGNUP_ICONS[mode] }),
  );
  async function choose(mode: SignupMode) {
    setBusy(mode);
    if (await answer({ signup_mode: mode })) onDone();
    else setBusy(null);
  }
  return (
    <>
      {failed}
      <Answers>
        <Choices
          label={t("label")}
          options={options}
          chosen={settings?.signup_mode ?? null}
          busy={busy}
          waiting={waiting}
          onChoose={(mode) => void choose(mode)}
        />
      </Answers>
    </>
  );
}

type MfaChoice = "require" | "optional";

/**
 * Whether every account signs in with a second step. Requiring it first needs
 * the person's own: they would otherwise be the first one locked out. Choosing
 * it then sets theirs up in the thread, and the policy follows.
 */
export function MfaStep({ onDone }: { onDone: () => void }) {
  const t = useTranslations("start.quick.mfa");
  const verified = useAuthStore((state) => state.user?.mfa_verified === true);
  const { settings, waiting, answer, failed } = useDeploymentAnswer();
  const [busy, setBusy] = useState<MfaChoice | null>(null);
  const [settingUp, setSettingUp] = useState(false);
  const options: ChoiceOption<MfaChoice>[] = [
    { id: "require", title: t("require"), hint: t("requireHint"), icon: ShieldCheck },
    { id: "optional", title: t("optional"), hint: t("optionalHint"), icon: UserRound },
  ];
  async function save(choice: MfaChoice) {
    // The deployment refuses any write of the policy from a session that did
    // not sign in with a second step, even one that changes nothing: keeping
    // the policy as it is moves on without writing it.
    if (settings?.require_mfa === (choice === "require")) {
      onDone();
      return;
    }
    setBusy(choice);
    if (await answer({ require_mfa: choice === "require" })) onDone();
    else setBusy(null);
  }
  function choose(choice: MfaChoice) {
    if (choice === "require" && !verified) setSettingUp(true);
    else void save(choice);
  }
  return (
    <>
      {failed}
      {settingUp && (
        <AgentTurn continues>
          <p>{t("yoursFirst")}</p>
          <div className={styles.card}>
            <StartAccountMfa forPolicy />
          </div>
        </AgentTurn>
      )}
      <Answers>
        {settingUp ? (
          <Replies>
            <Button type="button" variant="ghost" size="sm" onClick={() => setSettingUp(false)}>
              {t("back")}
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={!verified || busy !== null}
              onClick={() => void save("require")}
            >
              {t("turnOn")}
              <ArrowRight className="size-4" aria-hidden />
            </Button>
          </Replies>
        ) : (
          <Choices
            label={t("label")}
            options={options}
            chosen={settings ? (settings.require_mfa ? "require" : "optional") : null}
            busy={busy}
            waiting={waiting}
            onChoose={choose}
          />
        )}
      </Answers>
    </>
  );
}

type Landing = "company" | "both" | "personal";

/** Where an account created from now on starts. */
export function landingOf(
  settings: Pick<DeploymentSettings, "default_organization_id" | "personal_organizations">,
  companyId: string | undefined,
): Landing {
  if (companyId === undefined || settings.default_organization_id !== companyId) return "personal";
  return settings.personal_organizations ? "both" : "company";
}

/** Where people who join from now on start: in the company, in a space of their own, or both. */
export function LandingStep({ onDone }: { onDone: () => void }) {
  const t = useTranslations("start.quick.landing");
  const { activeOrg } = useOrganizations();
  const company = activeOrg && !activeOrg.is_personal ? activeOrg : undefined;
  const { settings, waiting, answer, failed } = useDeploymentAnswer();
  const [busy, setBusy] = useState<Landing | null>(null);
  const options: ChoiceOption<Landing>[] = [
    ...(company
      ? ([
          {
            id: "company",
            title: t("company", { company: company.name }),
            hint: t("companyHint"),
            icon: Building2,
          },
          {
            id: "both",
            title: t("both", { company: company.name }),
            hint: t("bothHint"),
            icon: Sparkles,
          },
        ] as const)
      : []),
    { id: "personal", title: t("personal"), hint: t("personalHint"), icon: UserRound },
  ];
  async function choose(landing: Landing) {
    setBusy(landing);
    const saved = await answer({
      default_organization_id: landing === "personal" ? null : (company?.id ?? null),
      personal_organizations: landing !== "company",
    });
    if (saved) onDone();
    else setBusy(null);
  }
  return (
    <>
      {failed}
      <Answers>
        <Choices
          label={t("label")}
          options={options}
          chosen={settings ? landingOf(settings, company?.id) : null}
          busy={busy}
          waiting={waiting}
          onChoose={(landing) => void choose(landing)}
        />
      </Answers>
    </>
  );
}

const subscribe = () => () => {};

/**
 * The team, invited from the thread: by address or by a link to share. Each
 * keeps its own dialog; this turn only offers them and counts who was asked.
 * A deployment on a loopback address cannot be reached by anyone else, so it
 * says so instead of sending invitations nobody can open.
 */
export function TeamStep({ onDone }: { onDone: () => void }) {
  const t = useTranslations("start.quick.team");
  const { activeOrg } = useOrganizations();
  const orgId = activeOrg?.id ?? "";
  const { invitations } = useInvitations(orgId);
  const [inviting, setInviting] = useState(false);
  const [linking, setLinking] = useState(false);
  const local = useSyncExternalStore(
    subscribe,
    () => isLoopbackAddress(serverOrigin()),
    () => false,
  );
  const invited = invitations.filter(
    (invitation) => invitation.status === "pending" && invitation.email !== null,
  ).length;
  return (
    <>
      <AgentTurn continues>
        <div className={styles.card} data-start-team>
          {local ? (
            <p className={styles.hint}>{t("local")}</p>
          ) : (
            <div className="flex flex-wrap gap-2">
              <Button type="button" onClick={() => setInviting(true)} disabled={!orgId}>
                <MailPlus className="size-4" aria-hidden />
                {t("email")}
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => setLinking(true)}
                disabled={!orgId}
              >
                <Link2 className="size-4" aria-hidden />
                {t("link")}
              </Button>
            </div>
          )}
          {invited > 0 && (
            <p className={`${styles.hint} mt-3`}>{t("invited", { count: invited })}</p>
          )}
        </div>
      </AgentTurn>
      <Answers>
        <Replies>
          {invited > 0 ? (
            <Button type="button" size="sm" onClick={onDone}>
              {t("continue")}
              <ArrowRight className="size-4" aria-hidden />
            </Button>
          ) : (
            <Button type="button" variant="ghost" size="sm" onClick={onDone}>
              {t("skip")}
            </Button>
          )}
        </Replies>
      </Answers>
      {orgId && (
        <>
          <InviteMemberDialog orgId={orgId} open={inviting} onOpenChange={setInviting} />
          <InviteLinkDialog orgId={orgId} open={linking} onOpenChange={setLinking} />
        </>
      )}
    </>
  );
}
