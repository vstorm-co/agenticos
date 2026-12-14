"use client";

import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Check, KeyRound, RefreshCw, Trash2 } from "lucide-react";

import { AddModel } from "@/components/agents/add-model";
import { ModelFindingActions } from "@/components/agents/model-review";
import { FindingBadge } from "@/components/housekeeping";
import { CONTROL_FOCUS, MENU_ROW } from "@/components/ui/control-styles";
import { ModelIcon } from "@/components/icons/model-icon";
import { ProviderRow } from "@/components/vault/provider-row";
import { ErrorState, LoadingState } from "@/components/states";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Badge, Button, Label } from "@/components/ui";
import { useModelProviders, useSecretPurposes } from "@/hooks";
import { useChanged } from "@/hooks/use-changed";
import type { ProfilesStatus } from "@/hooks/use-model-providers";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { hasKey, runsAgents } from "@/lib/model-profiles";
import { cn } from "@/lib/utils";
import type { ModelProfile } from "@/types/providers";
import { useTranslations } from "next-intl";

interface ModelProfilePickerProps {
  /** Edit saved defaults for background roles that have no agent spec overrides. */
  generationSettings?: boolean;
  profiles: ModelProfile[];
  /** A single selector for setup dialogs; model management keeps its full editor. */
  compact?: boolean;
  purpose?: "chat" | "decision";
  /** Personal-key agents choose a destination without an organization credential. */
  requireOrganizationKey?: boolean;
  /** A required independent model can label the empty choice without implying inheritance. */
  emptyLabel?: string;
  /**
   * What `profiles` is: the organization's answer, a read still in flight, or
   * one that failed.
   *
   * The list arrives as `?? []`, so all three reach this panel as the same empty
   * array - and this panel turns an empty array into a sentence. Its callers
   * hold the query and this is `profilesStatus` from `useModelProviders`, the
   * same value the Builder's own dead-end notice is gated on, so the two
   * surfaces cannot drift.
   */
  profilesStatus: ProfilesStatus;
  /** `null` means "whatever the organization's default is". */
  value: string | null;
  onChange: (profileId: string | null) => void;
  onCreationPendingChange?: (pending: boolean) => void;

  /**
   * Whether this panel can create a model, which also decides its shape.
   *
   * Off where the panel only chooses between models somebody else defined - the
   * specialist row answers one question, which model should *this* delegate run
   * on, so it is a list of what exists. Adding a model is a different act: it
   * creates something every agent in the organization can be pointed at, and
   * where that is allowed the form is the panel rather than a state of it.
   */
  allowAdd?: boolean;
  /**
   * Whether a saved model can be deleted from here.
   *
   * Its own flag rather than a second meaning of `allowAdd`, because the two are
   * different claims. Creating a model adds something agents may be pointed at;
   * deleting one takes away something they already are, from under every agent
   * in the organization at once. The Builder is where an organization's models
   * are managed, so it offers both. The knowledge-base dialog needs to name a
   * model and store a key for it and nothing more, so it gets the first and not
   * the second - which is the whole reason this split exists.
   */
  allowRemove?: boolean;
  /**
   * What housekeeping suggests about the listed models. Only the panel that
   * manages models passes them, so every other picker reads nothing extra.
   */
  findings?: readonly HousekeepingFinding[];
  disabled?: boolean;
}

/**
 * Which model to run on: provider, model and key, with the saved ones behind a
 * disclosure.
 *
 * The list used to be the panel and the form was a state you had to reach. That
 * put the wrong thing first. Choosing a model *is* choosing those three fields,
 * and the named profile is the consequence - so a list of consequences somebody
 * else created is not where the decision starts, especially on a fresh
 * deployment where the list is empty and the real control was one click away
 * behind "Add a model".
 *
 * The saved profiles stay, one disclosure down, because a named profile earns
 * its place for a reason the form cannot serve: it is what lets an organization
 * rotate a key or repoint every agent at once. What is gone is its claim on
 * being the first thing anybody sees.
 *
 * Either way the rows keep the vault's vocabulary - model mark, label, and the `no key` badge. That badge decides whether the
 * agent can run at all, and it was once visible on the vault page and invisible
 * here.
 *
 * Two flags, not one. `allowAdd` decides the shape - the form and its inline
 * key field, or a list of what exists; `allowRemove` decides whether a saved
 * model can be deleted from here. They were the same flag until the
 * knowledge-base dialog needed one without the other.
 *
 * An empty list is three different facts and the panel says which. "This
 * organization has no models yet. An agent cannot run without one" is a claim
 * about an organization, and it used to be made from an array that a 502 on
 * `/providers/model-profiles` degrades to `[]` - so a builder with a dozen
 * models was told it had none and that its agents could not run, because one
 * request failed (#863). The third is the ordinary one: the read is still in
 * flight on every cold load, and a failure panel there would be a false alarm
 * on the path everybody takes, which is how a warning stops being read at all.
 * `profilesStatus` is what separates them.
 *
 * The current-model line renders in both shapes. It says whether the profile
 * that will actually be used has a key, which is the fact that decides whether
 * the run - or the ingestion - can happen at all, and it is not something one
 * caller should get and another should have to infer from a list.
 */
export function ModelProfilePicker({
  profiles,
  profilesStatus,
  value,
  onChange,
  onCreationPendingChange,
  generationSettings = false,
  compact = false,
  purpose = "chat",
  requireOrganizationKey = true,
  emptyLabel,
  allowAdd = false,
  allowRemove = false,
  findings,
  disabled,
}: ModelProfilePickerProps) {
  const t = useTranslations("agents");
  const tc = useTranslations("common");
  const picker = useTranslations("chat.modelPicker");
  const { deleteProfile, refetchProfiles, isFetching } = useModelProviders();
  // An icon beside what it refreshes rather than a labelled button alone on a row.
  const refresh = (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className="size-8 shrink-0"
      aria-label={picker("refreshCatalog")}
      disabled={disabled || isFetching}
      onClick={() => void refetchProfiles()}
    >
      <RefreshCw
        size={14}
        aria-hidden
        className={cn(isFetching && "animate-spin motion-reduce:animate-none")}
      />
    </Button>
  );
  const [selectionVersion, setSelectionVersion] = useState(0);
  const currentSelection = useRef(0);
  if (useChanged(value)) setSelectionVersion((version) => version + 1);
  // Retire old callbacks in the commit that changes the choice or unmounts the picker.
  useLayoutEffect(() => {
    currentSelection.current = selectionVersion;
    return () => {
      currentSelection.current += 1;
    };
  }, [selectionVersion]);
  const selectProfile = (profileId: string): void => {
    const version = currentSelection.current + 1;
    currentSelection.current = version;
    setSelectionVersion(version);
    onChange(profileId);
  };

  const selected = profiles.find((profile) => profile.id === value);
  // The models an agent can run on: one on a text-to-speech or embedding model
  // fails on its first turn (#2487), and so does one whose key was deleted
  // (#2478). The one this agent already names stays,
  // marked, because a choice that vanished would read as no choice at all; and
  // where models are managed the rest stay too, marked and not selectable, since
  // this is the only place in the console that deletes one.
  const usable = (profile: ModelProfile) =>
    purpose === "decision"
      ? profile.decision_capable === true && hasKey(profile)
      : runsAgents(profile) && (!requireOrganizationKey || hasKey(profile));
  const offered = profiles.filter(
    (profile) => usable(profile) || profile.id === value || allowRemove,
  );
  // Generated rather than a constant: the Builder and a dialog can both have a
  // picker mounted, and two elements answering to one id makes the second group's
  // accessible name the first one's caption.
  const captionId = useId();

  const list = (
    <div role="radiogroup" aria-label={t("model2")} className="space-y-1">
      {offered.map((profile) => (
        <ProfileRow
          key={profile.id}
          selected={value === profile.id}
          onSelect={() => selectProfile(profile.id)}
          title={profile.label}
          provider={profile.provider}
          model={profile.model}
          // A picker that omits this lets somebody publish an agent onto a model
          // that cannot answer. The server's `missing_key`, not `secret_id`
          // alone: a self-hosted model at an endpoint has no key and needs none,
          // and reading the column marked every Ollama profile "no key" (#2478).
          noKey={requireOrganizationKey && !hasKey(profile)}
          notChat={purpose === "chat" && !runsAgents(profile)}
          selectable={usable(profile) || profile.id === value}
          disabled={disabled}
          onRemove={allowRemove ? () => deleteProfile.mutate(profile.id) : undefined}
          finding={findings?.find(
            (finding) =>
              finding.resource_type === "model_profile" && finding.resource_id === profile.id,
          )}
        />
      ))}
    </div>
  );

  // Which of the organization's models this agent runs on, by name.
  //
  // **The name and nothing else**, which is the whole history of this line: it used
  // to print `provider · model` after a label that already *was* `provider · model`,
  // so it read the pair twice. Then it was deleted, and four things turned out to be
  // reading it - three journeys and the knowledge-base dialog's "this model cannot
  // run" - because it is the only place that answers *which named profile* is in
  // use. The two fields below answer the technical pair; this answers the name, and
  // between them nothing is said twice.
  const current = selected ? (
    <div role="group" aria-labelledby={captionId} className="flex flex-wrap items-center gap-2">
      <span id={captionId} className="text-muted-foreground text-xs">
        {t("currentModel")}
      </span>
      <ModelIcon model={selected.model} provider={selected.provider} />
      <span className="min-w-0 flex-1 truncate text-sm font-medium">{selected.label}</span>
      {/* The badge that decides whether the agent can run at all. In a list of a
          dozen saved models the chosen one's badge is a badge among twelve. */}
      {requireOrganizationKey && !hasKey(selected) && (
        <Badge variant="destructive">{t("noKey")}</Badge>
      )}
      {purpose === "chat" && !runsAgents(selected) && (
        <Badge variant="destructive">{t("notAChatModel")}</Badge>
      )}
      {purpose === "chat" && !runsAgents(selected) && (
        <p role="alert" className="text-destructive basis-full text-xs">
          {t("notAChatModelHint", { model: selected.model })}
        </p>
      )}
      {requireOrganizationKey && runsAgents(selected) && !hasKey(selected) && (
        <p role="alert" className="text-destructive basis-full text-xs">
          {t("modelHasNoKeyHint")}
        </p>
      )}
    </div>
  ) : null;

  // An empty list the read failed on. Every sentence below about what this
  // organization has is a claim that list cannot support, so the panel says what
  // is actually known - the read did not land - and offers it again.
  const failed = (
    <ErrorState
      title={t("modelsCouldNotBeListed")}
      description={t("modelsCouldNotBeListedHint")}
      cta={{ label: tc("retry"), onClick: () => void refetchProfiles() }}
    />
  );

  const cachedFailure = profilesStatus === "failed" && offered.length > 0 ? failed : null;

  // A panel that only chooses between what exists is the list, and the line
  // saying which of them is in use.
  if (!allowAdd) {
    if (offered.length === 0) {
      if (profilesStatus === "failed") return failed;
      // Still in flight, which is every cold load of this panel: a wait shaped
      // like the rows it is waiting for, rather than a claim about the
      // organization or a failure that has not happened.
      if (profilesStatus === "pending") return <LoadingState variant="skeleton-list" rows={2} />;
      // No models, and this caller cannot add one — the Builder hid the form
      // above. Say why and where the fix is, rather than leave them to discover it
      // at publish: an agent with no model is refused there, and the only ways to
      // one are a permission they lack or an admin who holds it.
      return (
        <div className="border-border rounded-lg border border-dashed p-6 text-center">
          <KeyRound className="text-muted-foreground mx-auto h-5 w-5" />
          <p className="text-muted-foreground mt-2 text-sm">{t("organizationHasNoModels")}</p>
          <p className="text-muted-foreground mx-auto mt-1 max-w-sm text-xs">
            {t("noModelAskAdmin")}
          </p>
          <div className="mt-2 flex justify-center">{refresh}</div>
        </div>
      );
    }
    if (compact) {
      return (
        <div className="space-y-2">
          {cachedFailure}
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm font-medium">{t("model2")}</p>
            {refresh}
          </div>
          <Select
            value={value ?? "default"}
            disabled={disabled || profilesStatus !== "loaded"}
            onValueChange={(id) => {
              if (id === "default") onChange(null);
              else if (offered.some((profile) => profile.id === id && usable(profile)))
                selectProfile(id);
            }}
          >
            <SelectTrigger aria-label={t("model2")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="default">{emptyLabel ?? t("useDefaultModel")}</SelectItem>
              {offered.map((profile) => (
                <SelectItem key={profile.id} value={profile.id} disabled={!usable(profile)}>
                  <span className="flex min-w-0 items-center gap-2">
                    <ModelIcon model={profile.model} provider={profile.provider} />
                    <span className="truncate">{profile.label}</span>
                    {requireOrganizationKey && !hasKey(profile) && (
                      <Badge variant="destructive">{t("noKey")}</Badge>
                    )}
                  </span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      );
    }
    // Where models are also removed, each needs its own row and bin.
    if (allowRemove)
      return (
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            <div className="min-w-0 flex-1">{current}</div>
            {refresh}
          </div>
          {cachedFailure}
          {list}
        </div>
      );
    // The Builder's two fields, Provider then Model, over the saved models alone:
    // the same control wherever a model is chosen, not a stack of cards here.
    return (
      <div className="@container space-y-3">
        {current}
        {cachedFailure}
        <SavedModelFields
          offered={offered}
          value={value}
          usable={usable}
          noKey={(profile) => requireOrganizationKey && !hasKey(profile)}
          disabled={disabled || profilesStatus !== "loaded"}
          onSelect={selectProfile}
          onDefault={() => onChange(null)}
          defaultLabel={emptyLabel ?? t("useDefaultModel")}
          refresh={refresh}
        />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {current}
      {cachedFailure}

      {/* Provider, model and key, always - and starting on the model in use, so the
          panel says what that is in the same two fields that change it rather than
          in a line above them. Choosing a model *is* picking those three things; the
          named profile is a consequence of the choice rather than the way it is
          made. It stays reachable below, because rotating a key or repointing every
          agent at once is exactly what a named profile is for.

          Keyed on the selection so the fields follow it: picking a saved model from
          the disclosure below has to move them, and derived state that only reads
          its prop once would leave them on whatever was selected at mount.

          On the *profile*, not on `value`, because the two are not available at the
          same moment: an agent already pointed at one renders with `value` set while
          the profiles are still in flight, so a key of `value` never changes once
          they land and the form keeps the empty fields it mounted with. Which is
          "Choose a provider" above an agent that plainly has one, for as long as the
          list took - green on a warm laptop and red in CI. */}
      <AddModel
        key={`${selected?.id ?? "none"}:${selectionVersion}`}
        autoSave
        selected={selected}
        collapseConnection
        framed={false}
        generationSettings={generationSettings}
        purpose={purpose}
        disabled={disabled}
        onCreationPendingChange={onCreationPendingChange}
        onCreated={(profile) => {
          // A newer choice or an unmounted picker no longer owns this result.
          if (currentSelection.current !== selectionVersion) return;
          // Selected, not merely added: somebody who came here to choose a
          // model has chosen one, and leaving the agent on the old value would
          // make the work look like it did not take.
          onChange(profile.id);
        }}
      />

      {/* The disclosure below is absent either because the organization has saved
          no model or because the read that would have said so failed - and a
          control that quietly is not there reads as the product not having it.
          Nothing is said while that read is still in flight: the form above is
          the panel here and it already works, so a wait would stand in for a
          disclosure that may well have nothing to disclose. */}
      {offered.length === 0 && profilesStatus === "failed" && failed}

      {offered.length > 0 && (
        <NativeDisclosure className="group">
          <summary className="text-muted-foreground hover:text-foreground flex cursor-pointer items-center gap-1.5 text-xs">
            {t("useSavedModelCount", {
              count: offered.filter((profile) => usable(profile) || profile.id === value).length,
            })}
          </summary>
          <div className="mt-2 space-y-2">
            {list}
            <div className="flex items-center gap-2">
              <p className="text-muted-foreground min-w-0 flex-1 text-xs">
                {t("namedSoOrganizationCan")}
              </p>
              {refresh}
            </div>
          </div>
        </NativeDisclosure>
      )}
    </div>
  );
}

/** The Model field's choice for "no model of its own". */
const DEFAULT_CHOICE = "default";

/** Provider, then one of its saved models: the Builder's fields, choosing among what exists. */
function SavedModelFields({
  offered,
  value,
  usable,
  noKey,
  disabled,
  onSelect,
  onDefault,
  defaultLabel,
  refresh,
}: {
  offered: ModelProfile[];
  value: string | null;
  usable: (profile: ModelProfile) => boolean;
  noKey: (profile: ModelProfile) => boolean;
  disabled?: boolean;
  onSelect: (profileId: string) => void;
  /** No model of its own: the organization's default, or what the caller inherits. */
  onDefault: () => void;
  defaultLabel: string;
  refresh: ReactNode;
}) {
  const t = useTranslations("agents");
  const { purposes } = useSecretPurposes();
  const fieldId = useId();
  const providers = [...new Set(offered.map((profile) => profile.provider))];
  const chosen = offered.find((profile) => profile.id === value);
  const [picked, setPicked] = useState<string | null>(null);
  // On the default there is no provider to show - one would claim the default runs
  // there - unless only one is offered, when there is nothing to choose.
  const provider = picked ?? chosen?.provider ?? (providers.length === 1 ? providers[0]! : "");
  const models = offered.filter((profile) => profile.provider === provider);
  const labelOf = (id: string) => purposes.find((purpose) => purpose.id === id)?.label ?? id;
  return (
    // The Builder's proportions, with refresh after the fields so both labels sit level.
    <div className="grid items-end gap-3 @md:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_auto]">
      <div className="space-y-1.5">
        <Label htmlFor={`${fieldId}-provider`}>{t("provider")}</Label>
        <Select value={provider} onValueChange={setPicked} disabled={disabled}>
          <SelectTrigger id={`${fieldId}-provider`}>
            <SelectValue placeholder={t("chooseProvider")} />
          </SelectTrigger>
          <SelectContent>
            {providers.map((id) => (
              <SelectItem key={id} value={id}>
                <ProviderRow provider={id} name={labelOf(id)} />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`${fieldId}-model`}>{t("model")}</Label>
        <Select
          // Another provider's model is not one of these: the field waits for a choice.
          value={value === null ? DEFAULT_CHOICE : chosen?.provider === provider ? chosen.id : ""}
          onValueChange={(id) => {
            if (id === DEFAULT_CHOICE) {
              setPicked(null);
              return onDefault();
            }
            const profile = models.find((one) => one.id === id);
            if (profile && usable(profile)) onSelect(id);
          }}
          disabled={disabled}
        >
          <SelectTrigger id={`${fieldId}-model`}>
            <SelectValue placeholder={t("model")} />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={DEFAULT_CHOICE}>{defaultLabel}</SelectItem>
            {models.map((profile) => (
              <SelectItem key={profile.id} value={profile.id} disabled={!usable(profile)}>
                <span className="flex min-w-0 items-center gap-2">
                  <ModelIcon model={profile.model} provider={profile.provider} />
                  <span className="truncate">{profile.model}</span>
                  {/* A model saved under a name of its own keeps it beside the id. */}
                  {profile.label !== `${labelOf(profile.provider)} · ${profile.model}` && (
                    <span className="text-muted-foreground truncate text-xs">{profile.label}</span>
                  )}
                  {noKey(profile) && <Badge variant="destructive">{t("noKey")}</Badge>}
                </span>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="max-@md:hidden flex h-(--field-height) items-center">{refresh}</div>
    </div>
  );
}

function ProfileRow({
  selected,
  onSelect,
  title,
  provider,
  model,
  noKey,
  notChat,
  selectable = true,
  disabled,
  onRemove,
  finding,
}: {
  selected: boolean;
  onSelect: () => void;
  title: string;
  provider: string;
  model: string;
  noKey?: boolean;
  notChat?: boolean;
  /** False for a non-chat model listed only so it can be removed. */
  selectable?: boolean;
  disabled?: boolean;
  /** Offered only where models are managed. */
  onRemove?: () => void;
  /** What housekeeping suggests about the model. */
  finding?: HousekeepingFinding;
}) {
  const t = useTranslations("agents");
  const tc = useTranslations("common");
  return (
    // The radio and the delete are siblings, not nested: a button inside a
    // button is invalid, and the browser resolves it by dropping one of them.
    <div className="flex items-center gap-1">
      <button
        type="button"
        role="radio"
        aria-checked={selected}
        aria-label={title}
        disabled={disabled || !selectable}
        onClick={onSelect}
        className={cn(
          CONTROL_FOCUS,
          MENU_ROW,
          "min-w-0 flex-1 border text-left",
          selected
            ? "border-foreground/25 bg-control-active"
            : "border-border hover:border-foreground/20",
          (disabled || !selectable) && "cursor-not-allowed opacity-60",
        )}
      >
        <ModelIcon model={model} provider={provider} />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-1.5">
            <span className="truncate text-sm font-medium">{title}</span>
            {noKey && <Badge variant="destructive">{t("noKey2")}</Badge>}
            {notChat && <Badge variant="destructive">{t("notAChatModel")}</Badge>}
            {finding && <FindingBadge finding={finding} />}
          </span>
        </span>
        {selected && <Check className="text-foreground h-4 w-4 shrink-0" />}
      </button>
      {finding && <ModelFindingActions finding={finding} />}
      {onRemove && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          disabled={disabled}
          aria-label={tc("removeNamed", { name: title })}
          onClick={onRemove}
        >
          <Trash2 className="h-4 w-4" />
        </Button>
      )}
    </div>
  );
}
