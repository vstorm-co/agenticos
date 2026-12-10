"use client";

import { Broom } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { type FindingAction, FindingActions, FindingDetail } from "@/components/housekeeping";
import { useModelProviders } from "@/hooks";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingFinding, HousekeepingResourceType } from "@/lib/housekeeping-api";
import type { ModelProfile } from "@/types/providers";

const AGENT_TYPES = ["agent"] as const satisfies readonly HousekeepingResourceType[];

interface ExpensiveModelNoticeProps {
  agentId: string;
  /** The model the draft names now. */
  draftProfileId: string | null;
  profiles: ModelProfile[];
  /** Whether the reader may add a model, which a model of the provider not added yet needs. */
  canAddModel: boolean;
  /** Put a model in the draft, as picking it in the Model panel does. */
  onSwitch: (profileId: string) => void;
}

function param(finding: HousekeepingFinding, key: string): string | null {
  const value = finding.params[key];
  return typeof value === "string" ? value : null;
}

/**
 * The suggestion that a rarely used agent runs on a costlier model than it needs, in
 * its Model panel. Switching puts the cheaper model in the draft; publishing it is
 * still the person's step. A model of the provider not added yet is added first, on
 * the served model's key, by somebody who may add models.
 */
export function ExpensiveModelNotice({
  agentId,
  draftProfileId,
  profiles,
  canAddModel,
  onSwitch,
}: ExpensiveModelNoticeProps) {
  const t = useTranslations("housekeeping.modelSwitch");
  const tErrors = useTranslations("errors");
  const { createProfile } = useModelProviders({ silentCreate: true });
  const { findings } = useHousekeepingFindings(AGENT_TYPES);
  const finding = findings.find(
    (candidate) => candidate.resource_id === agentId && candidate.rule === "agent_expensive_model",
  );
  if (!finding) return null;
  const name = param(finding, "cheaper_profile") ?? "";
  const profileId = param(finding, "cheaper_profile_id");
  const toAdd = param(finding, "cheaper_model");
  const provider = param(finding, "cheaper_provider");
  const drafted = profiles.find((profile) => profile.id === draftProfileId);
  const switched =
    drafted !== undefined &&
    (drafted.id === profileId || (drafted.model === toAdd && drafted.provider === provider));
  const known = profiles.some((profile) => profile.id === profileId);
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
  if (!switched && profileId !== null && known) {
    actions.push({
      key: "switch",
      label: t("switchTo", { model: name }),
      onSelect: () => onSwitch(profileId),
    });
  }
  if (!switched && toAdd !== null && keyed !== undefined && canAddModel) {
    actions.push({
      key: "add",
      label: t("addAndSwitch", { model: name }),
      onSelect: () => void addAndSwitch(keyed, toAdd),
    });
  }
  const askToAdd = !switched && toAdd !== null && !canAddModel;

  return (
    <div
      role="note"
      className="border-warning/40 bg-warning/5 space-y-2 rounded-lg border p-3 text-sm"
    >
      <div className="flex items-start gap-3">
        <Broom aria-hidden className="text-warning mt-0.5 h-4 w-4 shrink-0" />
        <div className="min-w-0 flex-1 space-y-1">
          <FindingDetail finding={finding} wide />
          {switched && <p className="font-medium">{t("switched", { model: name })}</p>}
          {askToAdd && <p className="text-muted-foreground">{t("askToAdd", { model: name })}</p>}
        </div>
      </div>
      <div className="flex justify-end">
        <FindingActions finding={finding} actions={actions} />
      </div>
    </div>
  );
}
