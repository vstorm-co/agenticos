"use client";

import Link from "next/link";
import { useState } from "react";
import { Coins } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { StartEvalDialog } from "@/components/evals/start-eval-dialog";
import {
  type FindingAction,
  FindingActions,
  FindingDetail,
  HousekeepingNotice,
  StripCell,
  StripLine,
} from "@/components/housekeeping";
import { useMoney } from "@/components/providers/currency-provider";
import { useModelProviders } from "@/hooks";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type { HousekeepingFinding, HousekeepingResourceType } from "@/lib/housekeeping-api";
import type { ModelProfile } from "@/types/providers";

const AGENT_TYPES = ["agent"] as const satisfies readonly HousekeepingResourceType[];

interface ExpensiveModelNoticeProps {
  agentId: string;
  /** The model the draft names now. */
  draftProfileId: string | null;
  /** The model the version people are served names. */
  servedProfileId: string | null;
  profiles: ModelProfile[];
  /** Whether the reader may add a model, which a model of the provider not added yet needs. */
  canAddModel: boolean;
  /** Whether the reader may start an eval run of this agent. */
  canCompare: boolean;
  /** Whether a dataset the reader may run exists to compare on. */
  hasDataset: boolean;
  /** Put a model in the draft, as picking it in the Model panel does. */
  onSwitch: (profileId: string) => void;
}

function param(finding: HousekeepingFinding, key: string): string | null {
  const value = finding.params[key];
  return typeof value === "string" ? value : null;
}

/**
 * The suggestion that a rarely used agent runs on a costlier model than it needs, in
 * its Model panel. Compare runs the served version on both models in one eval run;
 * switching puts the cheaper model in the draft, and publishing it is still the
 * person's step. A model of the provider not added yet is added first, on the served
 * model's key, by somebody who may add models.
 */
export function ExpensiveModelNotice({
  agentId,
  draftProfileId,
  servedProfileId,
  profiles,
  canAddModel,
  canCompare,
  hasDataset,
  onSwitch,
}: ExpensiveModelNoticeProps) {
  const t = useTranslations("housekeeping.modelSwitch");
  const tErrors = useTranslations("errors");
  const money = useMoney();
  const locale = useLocale();
  const { createProfile } = useModelProviders({ silentCreate: true });
  const { findings } = useHousekeepingFindings(AGENT_TYPES);
  const [comparing, setComparing] = useState(false);
  const finding = findings.find(
    (candidate) => candidate.resource_id === agentId && candidate.rule === "agent_expensive_model",
  );
  if (!finding) return null;
  const name = param(finding, "cheaper_profile") ?? "";
  const profileId = param(finding, "cheaper_profile_id");
  const toAdd = param(finding, "cheaper_model");
  const provider = param(finding, "cheaper_provider");
  const cheaper = profiles.find(
    (profile) =>
      profile.id === profileId || (profile.model === toAdd && profile.provider === provider),
  );
  // Until the suggestion is judged again, a version already serving the cheaper model still has it.
  if (cheaper !== undefined && cheaper.id === servedProfileId) return null;
  const switched = cheaper !== undefined && cheaper.id === draftProfileId;
  // The served model's key is the one the rule offered the model on.
  const served = profiles.find((profile) => profile.label === param(finding, "profile"));
  const keyed = served?.secret_id ? served : undefined;

  async function addAndSwitch(source: ModelProfile, model: string) {
    try {
      const added = await createProfile.mutateAsync({
        label: name,
        provider: source.provider,
        model,
        secret_id: source.secret_id,
        base_url: source.base_url ?? null,
        api: source.api ?? null,
        region: source.region ?? null,
      });
      onSwitch(added.id);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  }

  const actions: FindingAction[] = [];
  if (canCompare && hasDataset && served !== undefined && cheaper !== undefined) {
    actions.push({ key: "compare", label: t("compare"), onSelect: () => setComparing(true) });
  }
  if (!switched && cheaper !== undefined) {
    actions.push({
      key: "switch",
      label: t("switchTo", { model: name }),
      onSelect: () => onSwitch(cheaper.id),
    });
  }
  if (cheaper === undefined && toAdd !== null && keyed !== undefined && canAddModel) {
    actions.push({
      key: "add",
      label: t("addAndSwitch", { model: name }),
      onSelect: () => void addAndSwitch(keyed, toAdd),
    });
  }
  const askToAdd = cheaper === undefined && toAdd !== null && !canAddModel;
  const spent = param(finding, "spent_usd");
  const saving = finding.estimated_monthly_usd;
  const summary = (
    <StripLine
      icon={Coins}
      label={t("title")}
      text={
        spent !== null && saving !== null
          ? t("summary", {
              spent: money.format(spent, locale),
              saving: money.format(saving, locale),
            })
          : t("summaryNames", { profile: param(finding, "profile") ?? "", cheaper: name })
      }
    />
  );

  return (
    <StripCell summary={summary}>
      <HousekeepingNotice
        role="note"
        actions={<FindingActions finding={finding} actions={actions} />}
      >
        <FindingDetail finding={finding} wide />
        {switched && <p className="font-medium">{t("switched", { model: name })}</p>}
        {askToAdd && <p className="text-muted-foreground">{t("askToAdd", { model: name })}</p>}
        {canCompare && !hasDataset && (
          <p className="text-muted-foreground">
            {t.rich("noDataset", {
              link: (chunks) => (
                <Link href={ROUTES.DATASETS} className="underline">
                  {chunks}
                </Link>
              ),
            })}
          </p>
        )}
        {comparing && served !== undefined && cheaper !== undefined && (
          <StartEvalDialog
            agentId={agentId}
            target="version"
            models={[
              { id: served.id, label: served.label },
              { id: cheaper.id, label: cheaper.label },
            ]}
            onOpenChange={setComparing}
          />
        )}
      </HousekeepingNotice>
    </StripCell>
  );
}
