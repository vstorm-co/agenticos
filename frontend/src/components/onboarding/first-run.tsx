"use client";

import { useEffect, useEffectEvent, useState, type ReactNode } from "react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import {
  ArrowRight,
  CheckCircle2,
  HardDrive,
  KeyRound,
  UserRound,
  type LucideIcon,
} from "lucide-react";
import { toast } from "sonner";

import { useBranding } from "@/components/branding/branding-provider";
import { ModelSource, type ModelWay } from "@/components/model-source/model-source";
import { Button, Input, Label, Spinner } from "@/components/ui";
import { useFinishSetup } from "@/hooks/use-finish-setup";
import { useModelProfiles } from "@/hooks/use-model-providers";
import { useOrganizations } from "@/hooks/use-organizations";
import { useSubscriptionAccounts } from "@/hooks/use-subscription-accounts";
import { getErrorMessage } from "@/lib/api-error";
import { useRouter } from "@/lib/locale-navigation";
import { modelName, usableForAgents } from "@/lib/model-profiles";
import { firstChat, type Onboarding } from "@/lib/onboarding-api";
import {
  FIRST_RUN_STEPS,
  firstRunViewFrom,
  openingView,
  type FirstRunView,
} from "@/lib/onboarding/first-run";
import { checkCompanyName, COMPANY_MAX } from "@/lib/onboarding/quick-start";
import { setUrlParam } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import type { ModelProfile } from "@/types/providers";

import { StepTitle } from "./first-run-title";
import { SetupTopBar, StepProgress } from "./start-quick-chat";
import { StartLanguage } from "./start-language";
import styles from "./first-run.module.css";

const WAYS: { id: ModelWay; icon: LucideIcon }[] = [
  { id: "subscription", icon: UserRound },
  { id: "key", icon: KeyRound },
  { id: "local", icon: HardDrive },
];

/**
 * First run for whoever sets AgenticOS up, in two steps: where the model comes
 * from and connecting it. Then the app opens on a new chat, with things to try.
 *
 * An owner without a company names it first, or carries on alone. Nothing else
 * is asked: the rest has a working default and waits on the Finish setup list.
 */
export function FirstRun({ data, notice }: { data: Onboarding; notice?: ReactNode }) {
  const t = useTranslations("start.first");
  const { appName } = useBranding();
  const search = useSearchParams();
  const { activeOrg } = useOrganizations();
  const appAdmin = useAuthStore((store) => store.user?.is_app_admin === true);
  const asksCompany = appAdmin && activeOrg?.is_personal !== false;
  const [view, setView] = useState<FirstRunView>(() =>
    openingView(firstRunViewFrom(search.get("start-step")), asksCompany),
  );
  const [way, setWay] = useState<ModelWay>("subscription");
  const [model, setModel] = useState<{ profile: ModelProfile; name: string } | null>(null);
  const setup = useFinishSetup(data);
  useEffect(() => {
    setUrlParam("start-step", `first.${view}`);
  }, [view]);
  return (
    <div className={styles.shell}>
      <h1 className="sr-only">{t("title", { app: appName })}</h1>
      <SetupTopBar
        language={<StartLanguage />}
        progress={
          view === "company" ? (
            <span />
          ) : (
            <StepProgress steps={FIRST_RUN_STEPS} step={view} name={(step) => t(`steps.${step}`)} />
          )
        }
      />
      <div className={styles.notice}>{notice}</div>
      <main className={styles.scroller}>
        <div
          key={model ? "leaving" : view}
          className={styles.step}
          data-wide={(view !== "connect" && !model) || undefined}
        >
          {model ? (
            <Leaving model={model} setup={setup} />
          ) : view === "company" ? (
            <CompanyStep onAlone={() => setView("source")} />
          ) : view === "source" ? (
            <SourceStep
              way={way}
              onWay={setWay}
              onNext={() => setView("connect")}
              onExisting={(profile) => setModel({ profile, name: modelName(profile) })}
              setup={setup}
            />
          ) : (
            <ModelSource
              first={way}
              onBack={() => setView("source")}
              onReady={(profile, name) => setModel({ profile, name })}
            />
          )}
        </div>
      </main>
    </div>
  );
}

type Setup = ReturnType<typeof useFinishSetup>;

/** Records setup as finished and opens the app on a new chat. */
function useLeave(setup: Setup) {
  const t = useTranslations("start.first");
  const router = useRouter();
  return async (profile: ModelProfile | null) => {
    const { closedSignup } = await setup.finish(profile);
    // Nobody was asked about it, so whoever set this up is told.
    if (closedSignup) toast.info(t("invitationOnly"));
    router.push(firstChat());
  };
}

/** The moment between a connected model and the chat, or why it did not open. */
function Leaving({
  model,
  setup,
}: {
  model: { profile: ModelProfile; name: string };
  setup: Setup;
}) {
  const t = useTranslations("start.first");
  const common = useTranslations("common");
  const errors = useTranslations("errors");
  const leave = useLeave(setup);
  const [failure, setFailure] = useState<string | null>(null);
  const go = () =>
    leave(model.profile).catch((error: unknown) => setFailure(getErrorMessage(error, errors)));
  const goNow = useEffectEvent(go);
  const { ready } = setup;
  useEffect(() => {
    if (ready) void goNow();
  }, [ready]);
  return (
    <div className={styles.leaving}>
      <p className={styles.connected} role="status">
        <CheckCircle2 aria-hidden />
        {t("connected", { name: model.name })}
      </p>
      {failure === null ? (
        <Spinner />
      ) : (
        <>
          <p role="alert" className="text-destructive-ink text-sm">
            {failure}
          </p>
          <Button
            type="button"
            onClick={() => {
              setFailure(null);
              void go();
            }}
          >
            {common("retry")}
          </Button>
        </>
      )}
    </div>
  );
}

/** The company's name, or nobody but the person themselves. */
function CompanyStep({ onAlone }: { onAlone: () => void }) {
  const t = useTranslations("start.first.company");
  const problems = useTranslations("start.quick.company.problems");
  const errors = useTranslations("errors");
  const { createOrg, switchOrg } = useOrganizations();
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const create = async () => {
    const check = checkCompanyName(name);
    if (!check.ok) {
      setProblem(problems(check.problem, { count: check.length, max: COMPANY_MAX }));
      return;
    }
    setSaving(true);
    try {
      const org = await createOrg({ name: check.name }, { announce: false });
      // The company's own start loads after the switch and carries on from here.
      setUrlParam("start-step", "first.source");
      switchOrg(org.id);
    } catch (error) {
      setProblem(problems("server", { reason: getErrorMessage(error, errors) }));
      setSaving(false);
    }
  };
  return (
    <form
      className={styles.narrow}
      onSubmit={(event) => {
        event.preventDefault();
        void create();
      }}
    >
      <StepTitle title={t("ask")} hint={t("hint")} />
      <div className="space-y-2">
        <Label htmlFor="first-company">{t("label")}</Label>
        <Input
          id="first-company"
          value={name}
          autoComplete="organization"
          placeholder={t("placeholder")}
          disabled={saving}
          aria-invalid={problem !== null || undefined}
          aria-describedby={problem ? "first-company-problem" : undefined}
          onChange={(event) => {
            setName(event.target.value);
            setProblem(null);
          }}
        />
        {problem && (
          <p id="first-company-problem" role="alert" className="text-destructive-ink text-sm">
            {problem}
          </p>
        )}
      </div>
      <div className={styles.actions}>
        <Button type="submit" loading={saving} disabled={name.trim() === ""}>
          {t("next")}
        </Button>
        <Button type="button" variant="ghost" disabled={saving} onClick={onAlone}>
          {t("alone")}
        </Button>
      </div>
    </form>
  );
}

/** Step 1: the three places a model can come from, one of them chosen already. */
function SourceStep({
  way,
  onWay,
  onNext,
  onExisting,
  setup,
}: {
  way: ModelWay;
  onWay: (way: ModelWay) => void;
  onNext: () => void;
  onExisting: (profile: ModelProfile) => void;
  setup: Setup;
}) {
  const t = useTranslations("start.first.source");
  const source = useTranslations("modelSource");
  const errors = useTranslations("errors");
  const leave = useLeave(setup);
  const { accounts } = useSubscriptionAccounts();
  const { profiles } = useModelProfiles();
  const [failure, setFailure] = useState<string | null>(null);
  // A deployment without the gateway has no sign-in to offer.
  const ways =
    accounts.data?.enabled === false ? WAYS.filter((item) => item.id !== "subscription") : WAYS;
  const chosen = ways.some((item) => item.id === way) ? way : ways[0]!.id;
  const existing = profiles.find(usableForAgents);
  const skip = async () => {
    setFailure(null);
    try {
      await leave(null);
    } catch (error) {
      setFailure(getErrorMessage(error, errors));
    }
  };
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onWay(chosen);
        onNext();
      }}
    >
      <StepTitle title={t("ask")} hint={t("hint")} />
      <div role="radiogroup" aria-label={source("label")} className={styles.cards}>
        {ways.map(({ id, icon: Icon }) => (
          <label key={id} className={styles.card} data-checked={chosen === id || undefined}>
            <input
              type="radio"
              name="first-source"
              className="sr-only"
              checked={chosen === id}
              onChange={() => onWay(id)}
            />
            <span className={styles.mark}>
              <Icon aria-hidden />
            </span>
            <span className={styles.cardText}>
              <span className={styles.cardTitle}>{source(`${id}.title`)}</span>
              <span className={styles.cardHint}>{source(`${id}.hint`)}</span>
            </span>
            <span className={styles.cardNote}>{source(`${id}.note`)}</span>
          </label>
        ))}
      </div>
      {failure && (
        <p role="alert" className="text-destructive-ink mt-4 text-sm">
          {failure}
        </p>
      )}
      <div className={styles.actions}>
        <Button type="submit" disabled={setup.pending}>
          {t("next")}
          <ArrowRight className="size-4" aria-hidden />
        </Button>
        {existing ? (
          <Button type="button" variant="outline" onClick={() => onExisting(existing)}>
            {source("existing", { model: modelName(existing) })}
          </Button>
        ) : (
          <Button
            type="button"
            variant="ghost"
            loading={setup.pending}
            disabled={!setup.ready}
            onClick={() => void skip()}
          >
            {t("skip")}
          </Button>
        )}
      </div>
    </form>
  );
}
