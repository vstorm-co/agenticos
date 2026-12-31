"use client";

import { NativeDisclosure } from "@/components/ui/native-disclosure";

import type { ReactNode } from "react";
import Link from "next/link";
import { ShieldAlert, SlidersHorizontal, Wrench } from "lucide-react";

import { CODING_AGENT_ID, capabilityConfigErrors } from "@/lib/agent-spec";
import { getErrorMessage } from "@/lib/api-error";
import type { FieldProblem } from "@/lib/api-error";
import { useCapabilityFieldCopy } from "@/components/agents/capability-field-copy";
import { SchemaForm } from "@/components/agents/schema-form";
import type { ToolChoice } from "@/components/agents/tool-budgets-editor";
import { ContextHelp } from "@/components/ui/context-help";
import {
  Badge,
  Button,
  Card,
  CardContent,
  Input,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  Textarea,
} from "@/components/ui";
import { InlineChatGPTSignIn } from "@/components/vault/chatgpt-sign-in";
import { IntegrationAccountFields } from "./integration-account-fields";
import { InlineSecret } from "@/components/vault/inline-secret";
import { ProviderRow } from "@/components/vault/provider-row";
import { useSecrets } from "@/hooks";
import { useCapabilityGuide } from "@/hooks/use-capability-guide";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type {
  ApprovalMode,
  CapabilityBindingSpec,
  CapabilityCatalogEntry,
  CapabilityTool,
  CapabilityToolContract,
  JsonSchema,
  ToolOverride,
  ToolUIVisibility,
  ToolParameterSchema,
} from "@/types/agents";
import { acceptsKind, addressOf, secretIsOffered, secretIsRequired } from "@/types/secrets";
import type { Secret, SecretRequirement } from "@/types/secrets";
import { useTranslations } from "next-intl";

interface CapabilitySettingsProps {
  catalog: CapabilityCatalogEntry[];
  selected: CapabilityBindingSpec[];
  onChange: (binding: CapabilityBindingSpec) => void;
  disabled?: boolean;
  /**
   * What publish validation said about the inputs on these forms.
   *
   * The whole flat list from `validate_spec`; each card takes the paths that
   * name its own capability. Passed down rather than resolved here because a
   * specialist's copy of a capability is a different form from the parent's,
   * and only the component rendering one knows which it is.
   */
  configProblems?: readonly FieldProblem[];
}

/** Explicit capability policies; a tool additionally offers inheritance. */
const APPROVAL_OPTIONS: { value: ApprovalMode; words: string }[] = [
  { value: "required", words: "approvalAlways" },
  { value: "never", words: "approvalNever" },
];

const VISIBILITY_OPTIONS: { value: ToolUIVisibility; words: string }[] = [
  { value: "public", words: "callsShownAll" },
  { value: "redacted", words: "callsShownArgs" },
  { value: "private", words: "callsShownNone" },
];

/** What approval comes out to once every rule has been applied: ask, or don't. */
type ResolvedApproval = "required" | "never";

/** The two halves of a tool's description the model reads; both are overridable. */
type ToolTextField = "name" | "description";

/**
 * What a tool may be called.
 *
 * The model emits this string verbatim to call the tool, so it is an
 * identifier, not a label: a space or a dash produces a call nothing answers.
 */
const TOOL_NAME_PATTERN = /^[A-Za-z_][A-Za-z0-9_]*$/;

/**
 * Why this name will not do, as a catalog key, or null when it will.
 *
 * A key rather than a sentence: this is a pure function, called from a form field and
 * from its own tests, and threading a translator through it to produce two fixed
 * strings would put the words further from the catalog rather than closer.
 */
export function toolNameError(name: string): string | null {
  if (name.length === 0) return "toolNameBlank";
  if (!TOOL_NAME_PATTERN.test(name)) return "toolNamePattern";
  return null;
}

/** What the chosen mode means for *this* capability, as a catalog key. */
function approvalHint(mode: ApprovalMode, sideEffecting: boolean): string {
  if (mode === "required") return "approvalHintRequired";
  if (mode === "never") {
    return sideEffecting ? "approvalHintNeverSideEffecting" : "approvalHintNeverReadOnly";
  }
  return sideEffecting ? "approvalHintDefaultSideEffecting" : "approvalHintDefaultReadOnly";
}

/**
 * Approval for one tool, most specific rule first: the tool's own override, then
 * the capability's mode, and no approval when neither says anything.
 *
 * This is the frontend's copy of a rule the runtime also applies. It exists so
 * the Builder can *say* what a setting will do rather than describe the rule and
 * leave the reader to run it in their head - which is where per-tool approval
 * would otherwise become a thing nobody dares touch.
 */
export function resolveToolApproval(
  binding: CapabilityBindingSpec,
  toolId: string,
): ResolvedApproval {
  return overrideFor(binding, toolId) ?? resolveCapabilityApproval(binding.approval);
}

/**
 * Legacy `default` remains ungated. Opening an existing spec must neither change its policy nor write it back.
 */
function resolveCapabilityApproval(mode: ApprovalMode): ResolvedApproval {
  return mode === "required" ? "required" : "never";
}

/**
 * Per-capability configuration for the capabilities an agent has switched on.
 *
 * Every bound capability appears, because every one has at least an approval
 * mode to set. This was filtered to capabilities that were configurable *or*
 * side-effecting, and the approval control rendered only for the side-effecting
 * ones - so with the current builtin set, where none of them are, it never
 * rendered at all.
 *
 * Worse, that hid the case worth reaching for. The backend honours `required`
 * on *any* capability, so "this only reads, but in my organization somebody
 * approves it anyway" is a real decision, and there was no way to express it.
 *
 * `side_effecting` no longer decides anything: it is shown beside the choice,
 * and the hint under it says what leaving it unanswered means for this one.
 */
export function CapabilitySettings({
  catalog,
  selected,
  onChange,
  disabled,
  configProblems,
}: CapabilitySettingsProps) {
  const configurable = selected
    .filter((binding) => binding.enabled)
    .map((binding) => ({
      binding,
      definition: catalog.find((entry) => entry.id === binding.id),
    }))
    .filter(
      (entry): entry is { binding: CapabilityBindingSpec; definition: CapabilityCatalogEntry } =>
        entry.definition !== undefined,
    );

  if (configurable.length === 0) return null;

  return (
    <div className="space-y-3">
      {configurable.map(({ binding, definition }) => (
        <CapabilityDetail
          key={binding.id}
          binding={binding}
          definition={definition}
          onChange={onChange}
          disabled={disabled}
          configProblems={configProblems}
        />
      ))}
    </div>
  );
}

interface CapabilityDetailProps {
  binding: CapabilityBindingSpec;
  definition: CapabilityCatalogEntry;
  onChange: (binding: CapabilityBindingSpec) => void;
  disabled?: boolean;
  /**
   * Suppress the generated configuration form.
   *
   * For a capability whose configuration is a decision rather than a set of
   * fields - the workspace, where the choice of backend and of who shares it
   * are presented as what they are and one of them carries a warning a schema
   * cannot express. Everything else here (the secret, approval, tool text) is
   * the same for every capability and is not worth a second implementation.
   */
  hideConfigForm?: boolean;
  /** An inherited credential is configured by its organization rather than this binding. */
  hideSecret?: boolean;
  /**
   * What publish validation said about the inputs on these forms.
   *
   * The whole flat list from `validate_spec`; each card takes the paths that
   * name its own capability. Passed down rather than resolved here because a
   * specialist's copy of a capability is a different form from the parent's,
   * and only the component rendering one knows which it is.
   */
  configProblems?: readonly FieldProblem[];
  /**
   * Grant or revoke the capability from its own panel.
   *
   * Rendered as a switch on the title row when given. It used to be a card above
   * the panel saying "Charts is on / Everything below applies to this agent
   * alone" - two lines of chrome per capability to carry one control that is also
   * in the row you clicked to get here. The control was worth keeping (the list
   * scrolls, so the row can be off screen); the card was not.
   *
   * Absent where enablement is somebody else's: a specialist's capabilities are
   * switched on in the grid above their settings.
   */
  onToggleEnabled?: () => void;
  /**
   * Whether the caller may not edit this spec at all.
   *
   * Separate from `disabled`, which the workbench also raises for a capability
   * that is merely *off* - and the panel's switch is the one control an off
   * capability must leave live, since it is what turns it on. Reading both from
   * one prop made that switch the one control a Viewer could still work (#914):
   * `disabled && enabled === true` is false for an ungranted capability whatever
   * the caller's permissions, so a read-only Builder could toggle it and enter a
   * dirty state the rest of the page says they cannot reach.
   */
  readOnly?: boolean;
  /**
   * What this capability was given - the files it reads, the collections it may
   * search, the skills it loads - and the word for them.
   *
   * Its own tab, first, and the panel opens on it: it is what somebody came to
   * this panel to change, where the generated form and a tool's prompt text are
   * set once. Absent for a capability that reads nothing of the organization's,
   * which is most of them.
   */
  resources?: { label: string; content: ReactNode };
  /**
   * Configuration this capability draws itself, at the top of Settings.
   *
   * For the two whose configuration is a set of decisions rather than a set of
   * fields - the workspace's backend and sharing scope, delegation's delegates
   * and specialists. They used to render *above* the panel, which put them
   * outside the card that names the capability they belong to and left the card
   * itself holding nothing but an approval select.
   *
   * Distinct from `resources`, which is what the capability was *given* and gets
   * a tab of its own: this is how it behaves, which is what Settings is.
   */
  settingsExtra?: ReactNode;
  /**
   * An action this capability offers, below its settings rather than above them.
   *
   * Distinct from `settingsExtra`, which is configuration the capability draws
   * itself and therefore belongs with the rest of the form. This is for the one
   * thing that is not configuration at all - emptying an agent's memory - and it
   * goes last because a destructive button at the top of a settings tab is a
   * button somebody presses on the way past.
   */
  settingsFooter?: ReactNode;
  /**
   * Configuration the server fills in that `binding.config` does not store.
   *
   * A field defaulted through a `default_factory` - the catalog's first speech or
   * video provider - is absent from the config of a binding somebody has only
   * switched on, and absent from the JSON Schema too, so the secret's
   * `required_when` read against the stored config says no key is needed while
   * publish validation, reading the resolved config, demands one. The panel that
   * resolves those defaults passes them here. Stored values win, and the key
   * picker writes what it read, so choosing a key pins the provider it is for.
   */
  resolvedConfig?: Record<string, unknown>;
  /**
   * Whether a person may be asked to approve this capability's tools. False on a
   * system agent's, which runs with nobody there to answer and whose save refuses
   * any approval set on it, so neither the capability's nor a tool's is offered.
   */
  approvals?: boolean;
  /**
   * Every tool this agent has, by stable id, for a setting that names tools - a
   * run's per-tool budgets. Absent where the form is not for an agent's own
   * capabilities, which then lists none to pick from.
   */
  toolChoices?: readonly ToolChoice[];
}

/**
 * Everything one capability lets an agent decide, in two tabs.
 *
 * Its own component because the Builder shows exactly one at a time now - the
 * capability you are looking at, beside the list you picked it from. Stacking
 * every enabled one below a grid is what made these settings hard to find.
 *
 * **Settings and Tools are separated because a rich capability made one scroll
 * of two unrelated jobs.** Image generation is a form of six fields, an approval
 * and then a tool whose description is a paragraph the model reads: below each
 * other, choosing a size means scrolling past prompt text, and editing prompt
 * text means scrolling past a form. A capability with no tools keeps the flat
 * body - a tab bar with one tab is chrome.
 */
export function CapabilityDetail({
  binding,
  definition,
  onChange,
  disabled,
  hideConfigForm,
  hideSecret,
  configProblems,
  onToggleEnabled,
  readOnly,
  resources,
  settingsExtra,
  settingsFooter,
  resolvedConfig,
  approvals = true,
  toolChoices,
}: CapabilityDetailProps) {
  const t = useTranslations("agents");
  const keyed =
    resolvedConfig === undefined
      ? binding
      : { ...binding, config: { ...resolvedConfig, ...binding.config } };
  const configErrors = capabilityConfigErrors(configProblems ?? [], binding.id);
  const copyFor = useCapabilityFieldCopy(binding.id);
  const integrationProvider = definition.config_schema?.["x-integration-provider"];
  const settings = (
    <>
      {settingsExtra}
      {integrationProvider && (
        <IntegrationAccountFields
          productId={binding.id}
          provider={integrationProvider}
          configErrors={configErrors}
          config={keyed.config}
          disabled={disabled || readOnly}
          onChange={(config) => onChange({ ...binding, config })}
        />
      )}

      {definition.config_schema && !hideConfigForm && (
        <SchemaForm
          hiddenFields={
            definition.category === "integrations"
              ? [
                  "disabled_tools",
                  ...(integrationProvider
                    ? ["account", "account_name", "connection_id", "connection_ids"]
                    : []),
                  ...(["slack", "teams"].includes(binding.id) ? [] : ["channels"]),
                ]
              : binding.id === "context"
                ? ["file_settings"]
                : undefined
          }
          idPrefix={binding.id}
          schema={definition.config_schema}
          value={binding.config}
          disabled={disabled}
          errors={configErrors}
          copyFor={copyFor}
          rememberConditionalValues={binding.id === CODING_AGENT_ID}
          toolChoices={toolChoices}
          onChange={(config) => onChange({ ...binding, config })}
        />
      )}

      {/* Only when *this* configuration needs one. A capability offering a
            free provider and a paid one declares the requirement once and
            names the configurations it applies to; asking for a key the server
            will not demand is as wrong as not asking for one it will. */}
      {!hideSecret &&
        definition.requires_secret !== null &&
        secretIsOffered(definition.requires_secret, keyed.config) && (
          <SecretField
            binding={keyed}
            requirement={definition.requires_secret}
            optional={!secretIsRequired(definition.requires_secret, keyed.config)}
            onChange={onChange}
            disabled={disabled}
            schema={definition.config_schema}
          />
        )}

      {!hideSecret && definition.requires_secret === null && binding.secret_id !== null && (
        <StaleSecretNotice binding={binding} onChange={onChange} disabled={disabled} />
      )}

      {definition.tool_settings === false &&
        (Object.keys(binding.tool_approval).length > 0 ||
          Object.keys(binding.tool_overrides).length > 0) && (
          <StaleToolSettingsNotice binding={binding} onChange={onChange} disabled={disabled} />
        )}

      {approvals && (
        <div className="space-y-2">
          <Label htmlFor={`${binding.id}-approval`}>{t("humanApproval")}</Label>
          <Select
            value={resolveCapabilityApproval(binding.approval)}
            disabled={disabled}
            onValueChange={(approval) =>
              onChange({ ...binding, approval: approval as ApprovalMode })
            }
          >
            <SelectTrigger id={`${binding.id}-approval`}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {APPROVAL_OPTIONS.map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  {t(option.words)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-muted-foreground text-xs">
            {t(approvalHint(binding.approval, definition.side_effecting))}
            {definition.tools.length > 0 &&
              definition.tool_settings !== false &&
              ` ${t("everyToolFollowsThis")}`}
          </p>
        </div>
      )}

      {definition.config_schema && <SchemaPreview schema={definition.config_schema} />}

      {settingsFooter}
    </>
  );

  // A capability whose one tool is the capability itself has nothing per tool to
  // set: its approval is the one above.
  const tools = definition.tools.length > 0 && definition.tool_settings !== false && (
    <ToolList
      binding={binding}
      tools={definition.tools}
      native={definition.category === "integrations"}
      contracts={definition.contracts}
      onChange={onChange}
      disabled={disabled}
      approvals={approvals}
    />
  );

  return (
    // Grouped and named, so the tool rows are read as belonging to this
    // capability rather than to the page.
    <Card role="group" aria-label={definition.name}>
      <CardContent className="space-y-4 p-(--card-pad)">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium">{definition.name}</span>
          {definition.name.toLowerCase() !== definition.id.toLowerCase() && (
            <span className="text-muted-foreground font-mono text-xs">{definition.id}</span>
          )}
          {definition.side_effecting && (
            <Badge variant="outline" className="gap-1">
              <ShieldAlert className="h-3 w-3" />
              {t("actsOutsideWorld")}
            </Badge>
          )}
          {onToggleEnabled && (
            <Switch
              className="ml-auto"
              checked={binding.enabled === true}
              // `readOnly`, never `disabled`: the latter also means "this
              // capability is off", and a switch disabled by its own state is a
              // switch nobody can turn back on. Only a caller who may not edit
              // the spec at all takes it away.
              disabled={readOnly}
              // Named as the capability it grants, not as "enabled". Two switches
              // doing the same thing is fine; two announcing the same words is
              // not - the row in the list beside this carries the other one.
              aria-label={t("namedEnabled", { name: definition.name })}
              onCheckedChange={onToggleEnabled}
            />
          )}
        </div>

        <div className="flex items-start gap-2">
          <p className="text-muted-foreground flex-1 text-sm">{definition.description}</p>
          <CapabilityGuideNotes capabilityId={definition.id} />
        </div>

        {/* Always the tab shell, even for the capability whose Settings is one
            select: every panel then reads the same way, and "this one looks
            unfinished" was what a flat body actually communicated. */}
        <Tabs defaultValue={resources ? "resources" : "settings"}>
          <TabsList>
            {resources && <TabsTrigger value="resources">{resources.label}</TabsTrigger>}
            <TabsTrigger value="settings">
              <SlidersHorizontal className="h-4 w-4" aria-hidden />
              {t("capabilitySettingsTab")}
            </TabsTrigger>
            {tools && (
              <TabsTrigger value="tools">
                <Wrench className="h-4 w-4" aria-hidden />
                {t("capabilityToolsTab")}
              </TabsTrigger>
            )}
          </TabsList>
          {resources && (
            <TabsContent value="resources" className="mt-4">
              {resources.content}
            </TabsContent>
          )}
          <TabsContent value="settings" className="mt-4 space-y-4">
            {settings}
          </TabsContent>
          {tools && (
            <TabsContent value="tools" className="mt-4">
              {tools}
            </TabsContent>
          )}
        </Tabs>
      </CardContent>
    </Card>
  );
}

/**
 * The configuration schema as the server states it.
 *
 * The form above is generated from this, so a control that looks wrong is
 * either a schema saying something unexpected or a form failing to render it -
 * and telling those apart without the source is guesswork.
 */
function SchemaPreview({ schema }: { schema: JsonSchema }) {
  const t = useTranslations("agents");
  return (
    <NativeDisclosure className="group">
      <summary className="text-muted-foreground hover:text-foreground flex cursor-pointer items-center gap-2 text-xs">
        {t("configurationSchema")}
      </summary>
      <pre className="text-muted-foreground bg-muted/50 mt-1.5 max-h-64 overflow-auto rounded-md p-3 text-xs">
        {JSON.stringify(schema, null, 2)}
      </pre>
    </NativeDisclosure>
  );
}

/**
 * Why the secret a binding names will not satisfy the capability, or null when
 * it does.
 *
 * The three refusals `_secret_problems` produces about a *chosen* secret, said
 * where the choice is made: nothing selected, a reference this organization does
 * not have, and a secret of the wrong shape. Publishing says the same things an
 * hour later, in a list beside everything else wrong with the agent - and the
 * first of the three is the one an author reaches by doing nothing at all, which
 * is the worst possible way to find out.
 *
 * `secrets` must be the vault as actually read. An empty list because the
 * request was refused says nothing about what the organization holds, so a
 * caller that cannot read the vault must not ask this.
 */
export function secretProblem(
  requirement: SecretRequirement,
  secretId: string | null,
  secrets: readonly Secret[],
  t: (key: string, values?: Record<string, string>) => string,
): string | null {
  if (secretId === null) {
    return t("noSecretSelected");
  }
  const secret = secrets.find((candidate) => candidate.id === secretId);
  if (secret === undefined) {
    return t("secretMissingFromVault");
  }
  if (!acceptsKind(requirement, secret.kind)) {
    return t("secretOfWrongKind", {
      name: secret.name,
      kind: secret.kind,
      needed: requirement.kind,
    });
  }
  return null;
}

interface SecretFieldProps {
  binding: CapabilityBindingSpec;
  requirement: SecretRequirement;
  /** This configuration can use a key but does not need one. */
  optional: boolean;
  onChange: (binding: CapabilityBindingSpec) => void;
  disabled?: boolean;
  /** The capability's config schema, for the defaults a binding does not store. */
  schema: JsonSchema | null;
}

/**
 * What the key chosen here would be for - "tavily", "llamaparse" - or null when
 * nothing says.
 *
 * Where `purposesOf` has no mapping to read, it is the one service the slot
 * narrows to, and what `inlinePurposeOf` stores a new key under. Two sources,
 * in this order, because they answer for different shapes of capability. A
 * capability offering several services gates its key on the choice,
 * so the conditional field *is* the service and the binding's own configuration
 * has the answer. A capability with one service needs its key unconditionally, so
 * there is no condition to read and the requirement names the service outright.
 *
 * Reading only the condition is what left the picker offering every API key
 * in the vault, and storing an inline-created one as `custom` (#1470).
 */
function purposeOf(binding: CapabilityBindingSpec, requirement: SecretRequirement): string | null {
  const field = requirement.required_when?.field;
  const chosen = field === undefined ? undefined : binding.config[field];
  if (typeof chosen === "string" && chosen !== "") return chosen;
  return requirement.purpose;
}

/**
 * Which services a key in this slot may be for, or null when nothing says.
 *
 * The same order `SecretRequirement.purposes_for` reads on the server, so the
 * list offers what publish accepts. A field whose values are not service ids
 * maps each value to its purposes - the coding agent's harness, where Claude
 * Code takes an Anthropic key and Codex an OpenAI key or a ChatGPT sign-in
 * (#2485) - unless the endpoint field named for that value is set, when the key
 * is the gateway's and any fits. Otherwise it is the one service `purposeOf`
 * names.
 */
function purposesOf(
  binding: CapabilityBindingSpec,
  requirement: SecretRequirement,
  schema: JsonSchema | null,
): string[] | null {
  const mapping = requirement.purposes_by;
  if (mapping) {
    // With the schema default, as the form shows it and as the server reads
    // it: a binding only switched on stores no harness at all.
    const value = String(
      binding.config[mapping.field] ?? schema?.properties?.[mapping.field]?.default,
    );
    const endpoint = mapping.open_when_set[value];
    if (endpoint !== undefined) {
      const address =
        binding.config[endpoint] === undefined
          ? schema?.properties?.[endpoint]?.default
          : binding.config[endpoint];
      if (address) return null;
    }
    const mapped = mapping.purposes[value];
    if (mapped !== undefined) return mapped;
  }
  const purpose = purposeOf(binding, requirement);
  return purpose === null ? null : [purpose];
}

/**
 * Whether a stored key belongs in the list for this slot.
 *
 * Kind alone is too wide: eleven `api_key` rows are eleven indistinguishable
 * options, and picking the OpenAI one for a Tavily search is a run that fails
 * with an authentication error nobody will trace back to this select.
 *
 * Purpose alone is too narrow, for two reasons that are not going away. Every
 * key stored before purposes existed reads as `custom`, and so does every key
 * for a service this deployment does not name - filtering those out would hide
 * a Tavily key that works. And the currently bound secret always stays offered:
 * a selection vanishing from its own control, on a spec that was saved and is
 * still valid, looks like data loss whatever the reason.
 */
function fitsPurpose(
  secret: Secret,
  purposes: string[] | null,
  selectedId: string | null,
): boolean {
  const declared = secret.purpose ?? "custom";
  return (
    purposes === null ||
    purposes.includes(declared) ||
    declared === "custom" ||
    secret.id === selectedId
  );
}

/**
 * Which of the organization's secrets a capability that declares one is to use.
 *
 * It reads the vault itself rather than taking it as a prop, which is the
 * exception on this surface and deliberate. No builtin declares a secret, so a
 * `secrets` prop would make every capability card, and the Builder around them,
 * carry a request for a collection nothing on screen can use. And `GET /secrets`
 * is gated on `connections:manage` - which a member editing their own agent does
 * not have - so it is a request this page cannot assume succeeds; mounting it
 * only where a secret is actually required keeps the refusal where somebody can
 * be told what it means.
 *
 * Only secrets of the declared kind are offered. Offering an AWS credential
 * where an API key is required is offering a publish failure, and one the reader
 * would not connect to this control by the time they saw it.
 *
 * There is no option that clears the choice. Unset is a state - it is *the*
 * state that blocks publishing - but it is reached by not having chosen, never
 * by choosing, so offering it would be offering a way to break the agent.
 */
/** The picker's "no key" choice; Radix refuses an empty string as an item's value. */
const NO_SECRET = "__none__";

function SecretField({
  binding,
  requirement,
  optional,
  onChange,
  disabled,
  schema,
}: SecretFieldProps) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("agents");
  const tVault = useTranslations("vault");
  const { secrets, isLoading, listError } = useSecrets();
  const fieldId = `${binding.id}-secret`;
  const errorId = `${fieldId}-error`;
  const purposes = purposesOf(binding, requirement, schema);
  const signIn = signInFor(binding);
  // This additional refusal belongs to the coding agent alone. Other
  // capabilities may accept ChatGPT credentials through `also_accepts`.
  const rejectsChatGPT = binding.id === CODING_AGENT_ID && signIn !== "chatgpt";
  const usable = secrets.filter(
    (secret) =>
      acceptsKind(requirement, secret.kind) &&
      fitsPurpose(secret, purposes, binding.secret_id) &&
      (secret.kind !== "openai_codex" || !rejectsChatGPT || secret.id === binding.secret_id),
  );
  const state = vaultState(isLoading, listError, usable.length);
  // Having selected nothing is a fact about the spec, so it is said whatever the
  // vault did. Whether a *selected* secret is missing or the wrong shape is a
  // claim about the organization's vault, and mid-flight or after a refusal `[]`
  // is what a full vault also looks like - a stored secret would otherwise read
  // as deleted on every load.
  const vaultWasRead = state === "ready" || state === "empty";
  const selected = secrets.find((secret) => secret.id === binding.secret_id);
  // Retain the selection so switching harnesses never silently drops a key,
  // but explain why publish would refuse it at the field that can fix it.
  const incompatible =
    selected !== undefined &&
    (!fitsPurpose(selected, purposes, null) ||
      (selected.kind === "openai_codex" && rejectsChatGPT));
  const problem =
    optional && binding.secret_id === null
      ? null
      : binding.secret_id === null || vaultWasRead
        ? (secretProblem(requirement, binding.secret_id, secrets, t) ??
          (incompatible ? t("secretForDifferentService", { name: selected.name }) : null))
        : null;

  return (
    <div className="space-y-2">
      <Label htmlFor={fieldId}>
        {(requirement.also_accepts ?? []).length > 0 ? t("keyOrSignIn") : t("secret")}
      </Label>

      <Select
        // Only a reference that resolves to an offered secret is handed over:
        // Radix renders nothing at all for a value no item matches, so a
        // deleted, wrong-kind or unreadable reference would leave the control
        // blank and silent. Falling back to the placeholder puts the state into
        // words, and the line below says which state it is.
        value={
          usable.find((secret) => secret.id === binding.secret_id)?.id ??
          (optional && binding.secret_id === null ? NO_SECRET : "")
        }
        disabled={disabled || state !== "ready"}
        onValueChange={(secretId) =>
          onChange({ ...binding, secret_id: secretId === NO_SECRET ? null : secretId })
        }
      >
        <SelectTrigger
          id={fieldId}
          aria-invalid={problem !== null}
          aria-describedby={problem === null ? undefined : errorId}
        >
          <SelectValue placeholder={placeholderFor(state, requirement, t)} />
        </SelectTrigger>
        <SelectContent empty={tVault("noKeysYet")}>
          {optional && <SelectItem value={NO_SECRET}>{t("noSecret")}</SelectItem>}
          {usable.map((secret) => (
            <SelectItem key={secret.id} value={secret.id} textValue={secret.name}>
              {/* What the key is for is what `fitsPurpose` filtered on, and it
                  is also its mark - including the `custom` a key stored before
                  purposes existed reads as. */}
              <ProviderRow
                provider={secret.purpose ?? "custom"}
                name={secret.name}
                hint={secret.hint}
              />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      <p className="text-muted-foreground text-xs">{requirement.description}</p>

      {state === "unreadable" && (
        <p className="text-destructive-ink text-xs">
          {t("vaultUnreadableDetail", { error: getErrorMessage(listError, tErrors) })}
        </p>
      )}

      {problem !== null && (
        <p id={errorId} className="text-destructive-ink text-xs">
          {problem}
        </p>
      )}

      {/*
        The way forward for whoever has no suitable secret yet - which is
        everyone, the first time a capability of their own asks for one. Adding
        it here rather than sending them to the vault: the four-step round trip
        (open the vault, add the key, come back, re-pick the capability) is the
        one this control existed to demand, and the form has already worked out
        what shape of key is needed.
      */}
      {(state === "empty" || state === "ready") && requirement.kind === "api_key" && (
        <InlineSecret
          kind="api_key"
          // The chosen method *is* the service the key is for - "tavily",
          // "brave". Recording it is what lets the select above offer only the
          // right keys next time instead of every API key in the vault.
          purpose={inlinePurposeOf(purposes, signIn)}
          suggestedName={
            signIn === null ? secretNameFor(binding.id) : t("codingAgentKeyName", { signIn })
          }
          helpUrl={SECRET_HELP[binding.id]}
          endpoint={addressOf(requirement, binding.config)}
          disabled={disabled}
          onCreated={(secretId) => onChange({ ...binding, secret_id: secretId })}
        />
      )}

      {/* A subscription the coding agent can run on instead of a metered key:
          Codex signs in with ChatGPT here, and Claude Code takes the token its own
          `claude setup-token` prints, stored as a key above. */}
      {(state === "empty" || state === "ready") &&
        signIn === "chatgpt" &&
        acceptsKind(requirement, "openai_codex") && (
          <InlineChatGPTSignIn
            suggestedName={t("chatgptSignInName")}
            disabled={disabled}
            onCreated={(secretId) => onChange({ ...binding, secret_id: secretId })}
          />
        )}
      {signIn === "claudeToken" && (
        <p className="text-muted-foreground text-xs">
          {t.rich("claudeTokenHint", { code: (chunks) => <code>{chunks}</code> })}
        </p>
      )}

      {state === "empty" && requirement.kind !== "api_key" && (
        <p className="text-muted-foreground text-xs">
          {t.rich("storeInVaultHint", {
            link: (chunks) => (
              <Link href={ROUTES.VAULT} className="underline">
                {chunks}
              </Link>
            ),
          })}
        </p>
      )}
    </div>
  );
}

/**
 * What the vault is doing, as far as this control is concerned.
 *
 * Kept as one value because the three that are not `ready` differ in what may be
 * *said*, not only in what may be picked: "no API key stored" is a claim about
 * the organization, and a refused or unfinished request has not earned it.
 */
type VaultState = "loading" | "unreadable" | "empty" | "ready";

/**
 * Where to get a key, for the capabilities whose answer is a specific page.
 *
 * Only where it is unambiguous. A generic "search the web for your provider's
 * dashboard" link is worse than none: it looks like help and costs a click to
 * find out it is not.
 */
const SECRET_HELP: Record<string, string | undefined> = {
  web_research: "https://tavily.com",
};

/**
 * Which subscription sign-in a capability offers beside its key, as it is set up.
 *
 * Only the coding agent has one, and which is the harness's: Codex signs in with
 * ChatGPT, Claude Code with the token `claude setup-token` prints.
 */
function signInFor(binding: CapabilityBindingSpec): "chatgpt" | "claudeToken" | null {
  if (binding.id !== CODING_AGENT_ID) return null;
  return binding.config.harness === "codex" ? "chatgpt" : "claudeToken";
}

/**
 * What a key added through the inline form is stored as.
 *
 * The one API-key service this slot narrows to: web search's chosen method,
 * LlamaParse's own service, or Codex's `openai` - its other purpose is the ChatGPT
 * sign-in, a kind of its own that this form does not make. Stored as `custom`,
 * a Codex key was offered to Claude Code after a harness switch and published,
 * to fail at run time (#2485). Claude Code's key stays `custom`: it may be a
 * Claude subscription token, which stored as `anthropic` would be lent to model
 * calls. So does a key behind a gateway, which nothing here can name.
 */
function inlinePurposeOf(
  purposes: string[] | null,
  signIn: "chatgpt" | "claudeToken" | null,
): string {
  if (purposes === null || signIn === "claudeToken") return "custom";
  const [only, ...others] = purposes.filter((purpose) => purpose !== "openai_codex");
  return only !== undefined && others.length === 0 ? only : "custom";
}

/** A name somebody would have typed anyway, so the field starts filled in. */
function secretNameFor(capabilityId: string): string {
  return capabilityId
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function vaultState(isLoading: boolean, listError: Error | null, usableCount: number): VaultState {
  if (isLoading) return "loading";
  if (listError !== null) return "unreadable";
  return usableCount === 0 ? "empty" : "ready";
}

/** What the trigger says while nothing is chosen, which is not the same in each state. */
function placeholderFor(
  state: VaultState,
  requirement: SecretRequirement,
  t: (key: string, values?: Record<string, string>) => string,
): string {
  switch (state) {
    case "loading":
      return t("readingVault");
    case "unreadable":
      return t("vaultCouldNotBeRead");
    case "empty":
      return t("noSecretOfKind", { kind: requirement.kind });
    case "ready":
      return t("chooseSecret");
  }
}

interface StaleSecretNoticeProps {
  binding: CapabilityBindingSpec;
  onChange: (binding: CapabilityBindingSpec) => void;
  disabled?: boolean;
}

/**
 * A secret named on a capability that consumes none.
 *
 * The fourth thing publishing refuses, and the only one of the four nobody would
 * ever notice: the binding reads as configured and the value is never read. It
 * arrives when a capability drops its requirement while an agent still names a
 * secret for it - and with no picker rendered for such a capability, there would
 * be nothing on this page able to undo it.
 */
function StaleSecretNotice({ binding, onChange, disabled }: StaleSecretNoticeProps) {
  const t = useTranslations("agents");
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-3">
      <p className="text-destructive-ink text-xs">{t("capabilityUsesNoSecret")}</p>
      <Button
        variant="ghost"
        size="sm"
        disabled={disabled}
        onClick={() => onChange({ ...binding, secret_id: null })}
      >
        {t("clearSecret")}
      </Button>
    </div>
  );
}

/**
 * Per-tool settings a capability no longer offers, carried over from when it did.
 *
 * The coding agent had a tool per mode and now has one tool that is the
 * capability, so the Builder shows no tool list - and an entry left for a tool
 * that is gone would refuse the next publish with nothing on screen to remove it
 * by. Clearing carries any "always ask" up to the capability, so a gate the
 * author set is moved rather than lost.
 */
function StaleToolSettingsNotice({ binding, onChange, disabled }: StaleSecretNoticeProps) {
  const t = useTranslations("agents");
  const gated = Object.values(binding.tool_approval).includes("required");
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-3">
      <p className="text-muted-foreground text-xs">{t("capabilityHasNoToolSettings")}</p>
      <Button
        variant="ghost"
        size="sm"
        disabled={disabled}
        onClick={() =>
          onChange({
            ...binding,
            approval: gated ? "required" : binding.approval,
            tool_approval: {},
            tool_overrides: {},
          })
        }
      >
        {t("useCapabilityApproval")}
      </Button>
    </div>
  );
}

interface ToolListProps {
  native?: boolean;
  binding: CapabilityBindingSpec;
  tools: CapabilityTool[];
  contracts: CapabilityToolContract[];
  onChange: (binding: CapabilityBindingSpec) => void;
  disabled?: boolean;
  /** `CapabilityDetailProps.approvals`: false leaves each tool's approval out. */
  approvals: boolean;
}

/**
 * The tools of one capability, each with its own name, description and answer
 * to the approval question.
 *
 * The capability's own control above stays the way to set eight tools at once;
 * this list is for the one that differs. Clearing the overrides is offered
 * because the alternative is walking back through every row to find which of
 * them stopped following it.
 */
function ToolList({
  binding,
  tools,
  contracts,
  onChange,
  disabled,
  native,
  approvals,
}: ToolListProps) {
  const t = useTranslations("agents");
  const changed = tools.filter((tool) => isToolOverridden(binding, tool.id));

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-muted-foreground text-xs font-medium tracking-wide uppercase">
          {t("tools")}
        </p>
        {changed.length > 0 && (
          <Button
            variant="ghost"
            size="sm"
            disabled={disabled}
            onClick={() => onChange({ ...binding, tool_approval: {}, tool_overrides: {} })}
          >
            {t("clearOverrides", { count: changed.length })}
          </Button>
        )}
      </div>

      <p className="text-muted-foreground text-xs">
        {t.rich("toolNameSteersModel", {
          mono: (chunks) => <span className="font-mono">{chunks}</span>,
          reached: t("searchRefundPolicy"),
          passed: t("searchDocuments"),
        })}
      </p>

      <ul className="divide-y rounded-md border">
        {tools.map((tool) => (
          <ToolRow
            key={tool.id}
            binding={binding}
            tool={tool}
            native={native}
            contract={contracts.find((entry) => entry.tool_id === tool.id)}
            onChange={onChange}
            disabled={disabled}
            approvals={approvals}
          />
        ))}
      </ul>
    </div>
  );
}

interface ToolRowProps {
  native?: boolean;
  binding: CapabilityBindingSpec;
  tool: CapabilityTool;
  /** What the model is really told. Absent only if the catalog could not read it. */
  contract?: CapabilityToolContract;
  onChange: (binding: CapabilityBindingSpec) => void;
  disabled?: boolean;
  approvals: boolean;
}

function ToolRow({ binding, tool, contract, onChange, disabled, native, approvals }: ToolRowProps) {
  const t = useTranslations("agents");
  const fieldId = (suffix: string) => `${binding.id}-tool-${tool.id}-${suffix}`;
  const approval = overrideFor(binding, tool.id);
  const name = effectiveText(binding, tool, "name");
  const nameKey = toolNameError(name);
  const nameError = nameKey === null ? null : t(nameKey);
  const changed = isToolOverridden(binding, tool.id);
  const disabledTools = Array.isArray(binding.config.disabled_tools)
    ? binding.config.disabled_tools.filter((id): id is string => typeof id === "string")
    : [];

  const edit = (field: ToolTextField, value: string) =>
    onChange(withToolOverride(binding, tool.id, field, value));

  /** Offered only where there is something to go back from. */
  const resetFor = (field: ToolTextField, label: string) =>
    overriddenText(binding, tool.id, field)
      ? { label, onClick: () => onChange(withoutToolOverride(binding, tool.id, field)) }
      : undefined;

  return (
    <li
      // The id, not the name: it is what the spec keys both per-tool maps on,
      // it is what a backend validation error names, and it is the one string
      // on this row that renaming the tool does not move.
      aria-label={tool.id}
      className={cn(
        "space-y-3 p-3",
        // A page where every row looks the same is a page where nobody notices
        // the row somebody changed.
        changed && "border-brand bg-brand/5 border-l-2",
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-muted-foreground font-mono text-xs">{tool.id}</span>
        {native && (
          <Switch
            aria-label={t("enableIntegrationTool", { tool: tool.id })}
            checked={!disabledTools.includes(tool.id)}
            disabled={disabled}
            onCheckedChange={(checked) =>
              onChange({
                ...binding,
                config: {
                  ...binding.config,
                  disabled_tools: checked
                    ? disabledTools.filter((id) => id !== tool.id)
                    : [...disabledTools, tool.id],
                },
              })
            }
          />
        )}

        {changed && <Badge variant="secondary">{t("overridden")}</Badge>}
      </div>

      <div className={cn("grid gap-3 sm:grid-cols-2", approvals && "lg:grid-cols-3")}>
        <ToolField
          htmlFor={fieldId("name")}
          label={t("name2")}
          reset={resetFor("name", t("resetName"))}
          error={nameError}
          disabled={disabled}
        >
          <Input
            id={fieldId("name")}
            value={name}
            disabled={disabled}
            spellCheck={false}
            aria-invalid={nameError !== null}
            aria-describedby={nameError === null ? undefined : `${fieldId("name")}-error`}
            onChange={(event) => edit("name", event.target.value)}
            className="font-mono text-base md:text-sm"
          />
        </ToolField>

        {approvals && (
          <ToolField htmlFor={fieldId("approval")} label={t("approval")} disabled={disabled}>
            <Select
              value={approval ?? "default"}
              disabled={disabled}
              onValueChange={(mode) =>
                onChange(withToolApproval(binding, tool.id, mode as ApprovalMode))
              }
            >
              <SelectTrigger id={fieldId("approval")}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="default">
                  {resolveCapabilityApproval(binding.approval) === "required"
                    ? t("followCapabilityAlwaysAsk")
                    : t("followCapabilityNeverAsk")}
                </SelectItem>
                {APPROVAL_OPTIONS.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {t(option.words)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </ToolField>
        )}
        <ToolField htmlFor={fieldId("visibility")} label={t("callsShown")} disabled={disabled}>
          <Select
            value={binding.tool_overrides[tool.id]?.ui_visibility ?? "public"}
            disabled={disabled}
            onValueChange={(value) =>
              onChange(withToolVisibility(binding, tool.id, value as ToolUIVisibility))
            }
          >
            <SelectTrigger id={fieldId("visibility")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {VISIBILITY_OPTIONS.map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  {t(option.words)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </ToolField>
      </div>

      <ToolField
        htmlFor={fieldId("description")}
        label={t("descriptionModelReads")}
        reset={resetFor("description", t("resetDescription"))}
        disabled={disabled}
      >
        {/* One field, holding the whole text. An override replaces everything
            the model is told about this tool, so an editor showing only the
            summary sentence was an editor for a value that does not exist -
            editing "the short one" silently deleted the rest. The default
            shown is the full contract, which is exactly what an untouched
            binding sends. */}
        <Textarea
          id={fieldId("description")}
          value={
            binding.tool_overrides[tool.id]?.description ??
            contract?.description ??
            tool.description
          }
          disabled={disabled}
          rows={6}
          className="text-base leading-relaxed md:text-xs"
          onChange={(event) => edit("description", event.target.value)}
        />
      </ToolField>

      {contract && <ToolContract contract={contract} />}
    </li>
  );
}

/**
 * The half of the contract a spec cannot rewrite.
 *
 * The description lives in the editable field above - the whole of it, since
 * an override replaces the whole of it. What remains here are the arguments,
 * read-only on purpose: they come from the function signature, and a spec
 * cannot rename them.
 */
function ToolContract({ contract }: { contract: CapabilityToolContract }) {
  const t = useTranslations("agents");
  const properties = contract.parameters.properties ?? {};
  const names = Object.keys(properties);
  const required = new Set(contract.parameters.required ?? []);

  return (
    <div className="space-y-2">
      {names.length > 0 && (
        <NativeDisclosure className="group">
          <summary className="text-muted-foreground hover:text-foreground flex cursor-pointer items-center gap-2 text-xs">
            {t("argumentsCount", { count: names.length })}
          </summary>
          <ul className="mt-1.5 space-y-1">
            {names.map((name) => (
              <li key={name} className="flex items-baseline gap-2 text-xs">
                <span className="text-foreground font-mono">{name}</span>
                <span className="text-muted-foreground font-mono">
                  {jsonSchemaType(properties[name])}
                </span>
                {required.has(name) && (
                  <span className="text-muted-foreground">{t("required")}</span>
                )}
              </li>
            ))}
          </ul>
        </NativeDisclosure>
      )}
    </div>
  );
}

/** A JSON Schema node as one readable word, for a list that has no room for more. */
export function jsonSchemaType(node: ToolParameterSchema | undefined): string {
  if (!node) return "unknown";
  if (typeof node.type === "string") {
    if (node.type === "array" && node.items) return `array<${jsonSchemaType(node.items)}>`;
    return node.type;
  }
  if (Array.isArray(node.anyOf)) {
    // `T | null` is how an optional argument arrives; naming the null half adds
    // nothing a reader of "required" does not already have.
    const named = node.anyOf.map(jsonSchemaType).filter((name) => name !== "null");
    return named.join(" | ") || "null";
  }
  if (node.$ref) return node.$ref.split("/").pop() ?? "object";
  if (node.enum) return node.enum.map(String).join(" | ");
  return "object";
}

interface ToolFieldProps {
  htmlFor: string;
  label: string;
  /** The way back to the value the capability declared in code - absent when it is that. */
  reset?: { label: string; onClick: () => void };
  error?: string | null;
  disabled?: boolean;
  children: ReactNode;
}

/**
 * One labelled control in a tool row, with the way back beside its label.
 *
 * The reset button is the field's override marker as much as its remedy: an
 * edit that can only be undone by retyping the original is an edit nobody
 * makes, because the original is exactly what the person no longer knows.
 */
function ToolField({ htmlFor, label, reset, error, disabled, children }: ToolFieldProps) {
  return (
    <div className="space-y-2">
      <div className="flex min-h-8 items-center justify-between gap-2">
        <Label htmlFor={htmlFor}>{label}</Label>
        {reset && (
          <Button
            variant="ghost"
            size="sm"
            className="h-6 px-2 text-xs"
            disabled={disabled}
            onClick={reset.onClick}
          >
            {reset.label}
          </Button>
        )}
      </div>
      {children}
      {error && (
        <p id={`${htmlFor}-error`} className="text-destructive-ink text-xs">
          {error}
        </p>
      )}
    </div>
  );
}

/**
 * The approval override stored for a tool, or undefined when it follows the
 * capability.
 *
 * A stored `"default"` is the same statement as a missing key - a spec written
 * by hand or exported from an older deployment can contain either - so both
 * read as "no override" and neither gets marked as one.
 */
function overrideFor(binding: CapabilityBindingSpec, toolId: string): ResolvedApproval | undefined {
  const mode = binding.tool_approval[toolId];
  return mode === undefined || mode === "default" ? undefined : mode;
}

/** Whether this agent replaced one half of what the model is told about a tool. */
function overriddenText(
  binding: CapabilityBindingSpec,
  toolId: string,
  field: ToolTextField,
): boolean {
  return binding.tool_overrides[toolId]?.[field] !== undefined;
}

/**
 * What the model will be given: this binding's edit if it has one, otherwise
 * the value the catalog resolved.
 *
 * The two agree for an override the API has already seen. Reading the binding
 * first is what keeps an unsaved edit on screen, and what leaves a reverted
 * field showing the value the capability declares rather than the one it was
 * just put back from.
 */
function effectiveText(
  binding: CapabilityBindingSpec,
  tool: CapabilityTool,
  field: ToolTextField,
): string {
  return binding.tool_overrides[tool.id]?.[field] ?? tool[field];
}

/** Whether anything on this row differs from what the capability declared. */
function isToolOverridden(binding: CapabilityBindingSpec, toolId: string): boolean {
  return (
    overrideFor(binding, toolId) !== undefined ||
    overriddenText(binding, toolId, "name") ||
    overriddenText(binding, toolId, "description") ||
    binding.tool_overrides[toolId]?.ui_visibility !== undefined
  );
}

/** Shown to everyone is stored as the absence of a key, like every other default here. */
function withToolVisibility(
  binding: CapabilityBindingSpec,
  toolId: string,
  visibility: ToolUIVisibility,
): CapabilityBindingSpec {
  const { ui_visibility: _previous, ...rest } = binding.tool_overrides[toolId] ?? {};
  const entry: ToolOverride =
    visibility === "public" ? rest : { ...rest, ui_visibility: visibility };
  const tool_overrides = { ...binding.tool_overrides };
  if (Object.keys(entry).length === 0) {
    delete tool_overrides[toolId];
  } else {
    tool_overrides[toolId] = entry;
  }
  return { ...binding, tool_overrides };
}

/** Following the capability is stored as the absence of a key, not as a value. */
function withToolApproval(
  binding: CapabilityBindingSpec,
  toolId: string,
  mode: ApprovalMode,
): CapabilityBindingSpec {
  const tool_approval = { ...binding.tool_approval };
  if (mode === "default") {
    delete tool_approval[toolId];
  } else {
    tool_approval[toolId] = mode;
  }
  return { ...binding, tool_approval };
}

/**
 * Store what was typed, even when it happens to match the code default.
 *
 * Treating "you typed the current value back" as a revert would delete an
 * override the moment somebody retyped the name they had already set - the
 * catalog hands back the *effective* name, so the two are the same string.
 * Reverting is the button, not a coincidence.
 */
function withToolOverride(
  binding: CapabilityBindingSpec,
  toolId: string,
  field: ToolTextField,
  value: string,
): CapabilityBindingSpec {
  return {
    ...binding,
    tool_overrides: {
      ...binding.tool_overrides,
      [toolId]: { ...binding.tool_overrides[toolId], [field]: value },
    },
  };
}

/** Drop one override, and the tool's entry with it once nothing is left in it. */
function withoutToolOverride(
  binding: CapabilityBindingSpec,
  toolId: string,
  field: ToolTextField,
): CapabilityBindingSpec {
  const existing = binding.tool_overrides[toolId];
  /* v8 ignore next -- `bindings` is keyed by the ids this maps over */
  if (existing === undefined) return binding;

  const remaining: ToolOverride = { ...existing };
  delete remaining[field];

  const tool_overrides = { ...binding.tool_overrides };
  // An emptied entry is not the same as no entry to `isDirty`, which compares
  // the spec on screen against the one the server holds - leaving `{}` behind
  // would mark the draft unsaved for as long as it stayed open.
  if (
    remaining.name === undefined &&
    remaining.description === undefined &&
    remaining.ui_visibility === undefined
  ) {
    delete tool_overrides[toolId];
  } else {
    tool_overrides[toolId] = remaining;
  }
  return { ...binding, tool_overrides };
}

/**
 * What a capability is for, beyond its one sentence: a few uses, what it needs and
 * what it never does - the three questions somebody who is not a developer asks
 * before switching it on (#2070). Nothing where the console has no words for it.
 */
function CapabilityGuideNotes({ capabilityId }: { capabilityId: string }) {
  const t = useTranslations("agents");
  const guide = useCapabilityGuide()(capabilityId);
  if (!guide) return null;
  return (
    <ContextHelp>
      <dl className="grid gap-2 text-xs">
        <dt className="text-muted-foreground font-medium">{t("capabilityForExample")}</dt>
        <dd>
          <ul className="list-disc space-y-0.5 pl-4">
            {guide.examples.map((example) => (
              <li key={example}>{example}</li>
            ))}
          </ul>
        </dd>
        <dt className="text-muted-foreground font-medium">{t("capabilityNeeds")}</dt>
        <dd>{guide.needs}</dd>
        <dt className="text-muted-foreground font-medium">{t("capabilityNever")}</dt>
        <dd>{guide.never}</dd>
      </dl>
    </ContextHelp>
  );
}
