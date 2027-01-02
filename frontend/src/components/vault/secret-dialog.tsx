"use client";

import { isChatGPTSignInKind } from "@/types/secrets";

import { useEffect, useRef, useState } from "react";
import { KeyRound } from "lucide-react";
import { toast } from "sonner";

import { ChatGPTSignInSteps } from "@/components/vault/chatgpt-sign-in";
import {
  ENDPOINT_FIELDS,
  EndpointsField,
  endpointsError,
  endpointsOf,
  storedWithEndpoints,
} from "@/components/vault/endpoints-field";
import { DropboxAuthorize } from "@/components/vault/dropbox-authorize";
import { DropboxAuthorized } from "@/components/vault/dropbox-authorized";
import type { DropboxHoldControl } from "@/hooks/use-dropbox-hold";
import { clearDropboxDraft } from "@/lib/dropbox-draft";
import type { DropboxOutcome } from "@/lib/dropbox-outcome";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { ProviderRow } from "@/components/vault/provider-row";
import { useChatGPTSignIn, useSecretPurposes } from "@/hooks";
import { storeUnderFreeName } from "@/lib/secret-name";
import { cn } from "@/lib/utils";

import {
  SecretFields,
  isSecretComplete,
  secretFieldNames,
  toSecretPayload,
} from "@/components/vault/secret-form";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  FormField,
  Input,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  MoreOptions,
  Textarea,
} from "@/components/ui";
import { kindInfo } from "@/hooks";
import { ApiError, submitFailure } from "@/lib/api-error";
import type {
  NewSecret,
  Secret,
  SecretEdit,
  SecretKindInfo,
  SecretVisibility,
} from "@/types/secrets";
import type { StorableSecretKind } from "@/types/secrets";
import { ContextHelp } from "@/components/ui/context-help";
import { useTranslations } from "next-intl";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_CONFIRM, DIALOG_FORM } from "@/lib/dialog-sizes";

/** What the backend accepts, so an over-long value is refused before it is sent. */
const MAX_NAME = 128;
const MAX_DESCRIPTION = 1000;

/** The sentence for a failed authorization, in the dialog it reopens. */
function failureKey(outcome: DropboxOutcome) {
  switch (outcome) {
    case "refused":
      return "dropboxRefusedRetype";
    case "declined":
      return "dropboxDeclined";
    case "expired":
      return "dropboxExpired";
    case "unreachable":
      return "dropboxUnreachable";
    case "no_refresh_token":
      return "dropboxNoRefreshToken";
    default:
      return "dropboxFailed";
  }
}

/** What Dropbox's form hides behind "paste a refresh token instead". */
const DROPBOX_PASTED = ["refresh_token"];

function omit(value: Record<string, unknown>, names: readonly string[]) {
  return Object.fromEntries(Object.entries(value).filter(([key]) => !names.includes(key)));
}

function narrowed(info: SecretKindInfo, keep: (name: string) => boolean): SecretKindInfo {
  const schema = info.json_schema;
  return {
    ...info,
    json_schema: {
      ...schema,
      properties: Object.fromEntries(
        Object.entries(schema.properties ?? {}).filter(([name]) => keep(name)),
      ),
      required: (schema.required ?? []).filter(keep),
    },
  };
}

const withoutProperties = (info: SecretKindInfo, names: readonly string[]) =>
  narrowed(info, (name) => !names.includes(name));
const onlyProperties = (info: SecretKindInfo, names: readonly string[]) =>
  narrowed(info, (name) => names.includes(name));

interface AddSecretDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  kinds: SecretKindInfo[];
  onSubmit: (data: NewSecret) => Promise<unknown>;
  isPending: boolean;
  /**
   * The service this dialog was opened *for* - a purpose id from the catalog.
   *
   * For a caller that is a shortcut rather than the vault page: the trigger
   * portal's "Add credentials" is asking for one specific thing, so opening on
   * Model provider with OpenAI chosen is asking the wrong question. The pickers
   * stay live - somebody who opened it by mistake can still use it - but they
   * start where the caller pointed them.
   */
  purposeId?: string;
  /**
   * The one shape the caller can use, fixed - a workflow step's secret field
   * names it in `x-secret-kind`. The service questions go: the secret is stored
   * as `custom`, the purpose that takes any shape, and asking which service it
   * is for would offer answers the field would then refuse.
   */
  kind?: StorableSecretKind;
  /**
   * What the form starts with - a credential lifted out of a pasted cURL, on
   * its way to the vault instead of the graph. Read once, when the dialog is
   * made, and cleared with everything else once stored.
   */
  initial?: {
    name?: string;
    description?: string | null;
    visibility?: SecretVisibility;
    value?: Record<string, unknown>;
  };
  /**
   * Asks what to call the secret: the vault page, where a list is being kept. A
   * dialog opened from the form that needs the key names it after its service, and
   * numbers it when that name is taken.
   */
  asksName?: boolean;
  /** Constrain credentials used by an organization-owned background integration. */
  fixedVisibility?: SecretVisibility;
  /**
   * Authorizing a Dropbox app at Dropbox, and the grant that waits to be saved after
   * it. Only the page that receives Dropbox's return passes it - the Vault - so
   * anywhere else a Dropbox credential is added by pasting a refresh token.
   */
  dropboxHold?: DropboxHoldControl;
  /**
   * How the Dropbox authorization this dialog was reopened after ended, when it failed.
   * Shown beside the Authorize button until the person edits a field or tries again.
   */
  dropboxFailure?: DropboxOutcome;
}

/**
 * How the purposes are grouped in the picker, and in what order.
 *
 * Model providers first because that is what most people are here for, the
 * services next, and the escape hatch last - it is the answer when none of the
 * others fit, not a peer of them.
 */
const PURPOSE_GROUPS = [
  { id: "model_provider", words: "purposeModelProvider" },
  { id: "search", words: "purposeSearch" },
  { id: "observability", words: "purposeObservability" },
  // What a RAG sync connector reads documents with. Its own group because a
  // Drive service account is not a model provider's credential, and filing it
  // under Vertex AI - which takes the same *kind* - would group by the shape of
  // the secret rather than by what it is for (#937).
  { id: "connector", words: "purposeConnector" },
  { id: "other", words: "purposeOther" },
] as const;

type PurposeCategory = (typeof PURPOSE_GROUPS)[number]["id"];

/**
 * Store a secret a capability can be bound to.
 *
 * The service is asked first because it decides every field below it, and it is
 * asked at all because a capability declares which *kind* it needs - binding an
 * `api_key` where the code wants `aws_credentials` is refused at publish, and
 * that is a much later place to find out.
 */
export function AddSecretDialog({
  open,
  onOpenChange,
  kinds,
  onSubmit,
  isPending,
  purposeId,
  kind: fixedKind,
  initial,
  asksName = false,
  fixedVisibility,
  dropboxHold,
  dropboxFailure,
}: AddSecretDialogProps) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("vault");
  const { purposes } = useSecretPurposes();
  // `null` is "nobody has chosen yet", the same shape `name` below uses - and the
  // reason this is not seeded state plus an effect: the catalog is fetched, so on
  // the first render there is nothing to seed *from*, and a `setState` in an
  // effect is both a wasted render and something eslint refuses outright.
  // Deriving means the caller's service takes hold the moment the catalog lands.
  const [chosenCategory, setCategory] = useState<PurposeCategory | null>(null);
  const [chosenPurpose, setPurpose] = useState<string | null>(null);
  const opened = purposes.find((entry) => entry.id === purposeId) ?? null;
  const category = chosenCategory ?? (opened?.category as PurposeCategory) ?? "model_provider";
  const purpose = chosenPurpose ?? opened?.id ?? "";
  const [chosenVisibility, setVisibility] = useState<SecretVisibility | null>(
    initial?.visibility ?? null,
  );
  // `null` is "nobody has typed a name", which is not the same as an empty one:
  // it is what lets the field follow the chosen service until somebody makes it
  // theirs. Once typed, it stays typed - including when typed back to blank.
  const [name, setName] = useState<string | null>(initial?.name ?? null);
  const [description, setDescription] = useState(initial?.description ?? "");
  const [kind, setKind] = useState<StorableSecretKind>("api_key");
  const [value, setValue] = useState<Record<string, unknown>>(initial?.value ?? {});
  const [callbackUrl, setCallbackUrl] = useState("");
  const [deviceState, setDeviceState] = useState<string | null>(null);
  const [errors, setErrors] = useState<Readonly<Record<string, string>>>({});
  const [endpoints, setEndpoints] = useState("");
  const [authFailure, setAuthFailure] = useState<DropboxOutcome | null>(dropboxFailure ?? null);
  // Whether the Dropbox form offers pasting a token; closed, authorizing is the way.
  const [pasting, setPasting] = useState(false);

  // Any edit, or a new attempt, answers the failure the dialog came back with.
  const editValue = (next: Record<string, unknown>) => {
    setAuthFailure(null);
    setValue(next);
  };

  const inCategory = purposes.filter((entry) => entry.category === category);
  // Falls back to the first in the category so the select is never blank: an
  // empty trigger reads as a control that failed to load its options.
  const chosen = purposes.find((entry) => entry.id === purpose) ?? inCategory[0] ?? null;
  // The shape follows from the service for everything except `custom`: OpenAI
  // takes an API key, Bedrock takes an AWS pair, and asking somebody to pick
  // that a second time is asking them to get it wrong.
  const effectiveKind = fixedKind ?? (chosen && chosen.id !== "custom" ? chosen.kind : kind);
  const isCustom = chosen === null || chosen.id === "custom";
  const asksKind = fixedKind === undefined && isCustom;
  const info = kindInfo(kinds, effectiveKind);
  const dropbox = effectiveKind === "dropbox_app";
  // Authorizing at Dropbox is offered where its return can be received; elsewhere the
  // form is the paste form alone, with the refresh token a plain field.
  const authorizes = dropbox && dropboxHold !== undefined;
  const held = authorizes ? (dropboxHold.held ?? null) : null;
  // The one shape nobody types: it is stored by signing in, and it is somebody's
  // own subscription - so it starts private, where every other key starts shared.
  const signsIn = isChatGPTSignInKind(effectiveKind);
  const chatgpt = useChatGPTSignIn(signsIn ? effectiveKind : "openai_codex");
  const visibility =
    effectiveKind === "openai_chatgpt"
      ? "private"
      : (fixedVisibility ?? chosenVisibility ?? (signsIn ? "private" : "org"));
  const pending = isPending || chatgpt.create.isPending || (dropboxHold?.save.isPending ?? false);
  // What the field shows: what was typed, or the service's own name. Switching
  // from OpenAI to Anthropic with the field still reading "OpenAI" leaves a key
  // named after the wrong provider, in a list people scan by name.
  const suggestedName =
    fixedKind !== undefined
      ? (info?.name ?? "")
      : chosen === null || chosen.id === "custom"
        ? ""
        : chosen.label;
  const shownName = name ?? suggestedName;
  // Asked anywhere for a key that is for nothing this deployment knows, and for a
  // sign-in, whose one-time code a second try under another name could not reuse.
  const showsName = asksName || signsIn || (asksKind && !initial?.name);
  const complete =
    shownName.trim().length > 0 &&
    info !== null &&
    (held !== null
      ? true
      : signsIn
        ? callbackUrl.trim() !== "" || deviceState !== null
        : (!authorizes || pasting) && isSecretComplete(info.json_schema, value));

  // A refused secret is not restored, so it is the field to look at first - once it
  // exists. Asked for when the dialog opens and again when the Dropbox form appears:
  // on a cold return the catalog arrives after the dialog, and until then the dialog
  // keeps the focus Radix gave it. Moved once, so it does not chase the person.
  const secretFocused = useRef(false);
  function focusSecret(): boolean {
    if (dropboxFailure === undefined || secretFocused.current) return false;
    const field = document.getElementById("secret-app_secret");
    if (field === null) return false;
    secretFocused.current = true;
    field.focus();
    return true;
  }
  useEffect(() => {
    if (open && dropbox) focusSecret();
    // Only the form appearing asks again; `focusSecret` reads the rest when it runs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, dropbox]);

  /** Closing the fold forgets what was pasted: a hidden token must not be saved. */
  function changePasting(next: boolean) {
    setPasting(next);
    if (!next) setValue((current) => omit(current, DROPBOX_PASTED));
  }

  /** A grant on hold goes with whatever the person is leaving. */
  function discardHeld() {
    if (held !== null) dropboxHold?.discard();
  }

  function reset() {
    void clearDropboxDraft();
    setAuthFailure(null);
    setPasting(false);
    setCategory(null);
    setPurpose(null);
    setVisibility(null);
    setName(null);
    setDescription("");
    setKind("api_key");
    setValue({});
    setCallbackUrl("");
    setDeviceState(null);
    setErrors({});
    setEndpoints("");
  }

  /** A different family means a different list, and nothing chosen from it yet. */
  function chooseCategory(next: PurposeCategory) {
    // Choosing what is already chosen changes nothing, and must not drop a grant.
    if (next === category) return;
    discardHeld();
    setPasting(false);
    setCategory(next);
    // A different family means a different list, and nothing chosen from it - but
    // `null` here would fall back to the caller's service, which is in the family
    // just left. The empty string is "chosen nothing", and the list's first entry
    // stands in for it below.
    setPurpose("");
    setValue({});
    setCallbackUrl("");
    setDeviceState(null);
    setErrors({});
  }

  /** A different service asks for a different shape, and suggests its own name. */
  function choosePurpose(next: string) {
    if (next === chosen?.id) return;
    discardHeld();
    setPasting(false);
    setPurpose(next);
    setValue({});
    setCallbackUrl("");
    setDeviceState(null);
    setErrors({});
  }

  /** Another shape asks other questions, so the answers to the old ones go. */
  function chooseKind(next: string) {
    if (next === kind) return;
    discardHeld();
    setPasting(false);
    setKind(next as StorableSecretKind);
    setValue({});
    setErrors({});
  }

  function changeOpen(next: boolean) {
    if (pending) return;
    if (!next) {
      discardHeld();
      reset();
    }
    onOpenChange(next);
  }

  async function submit() {
    if (pending || info === null) return;
    try {
      if (held !== null && dropboxHold !== undefined) {
        await dropboxHold.save.mutateAsync({
          name: shownName.trim(),
          description: description.trim() || null,
          visibility,
        });
      } else if (signsIn) {
        await chatgpt.create.mutateAsync({
          name: shownName.trim(),
          description: description.trim() || null,
          visibility,
          ...(deviceState !== null
            ? { device_state: deviceState }
            : { callback_url: callbackUrl.trim() }),
        });
      } else {
        const data: NewSecret = {
          name: shownName.trim(),
          description: description.trim() || null,
          value: toSecretPayload(effectiveKind, value),
          purpose: fixedKind === undefined ? (chosen?.id ?? "custom") : "custom",
          visibility,
          ...(storedWithEndpoints(effectiveKind) && endpointsOf(endpoints).length > 0
            ? { endpoints: endpointsOf(endpoints) }
            : {}),
        };
        await (showsName
          ? onSubmit(data)
          : storeUnderFreeName(data.name, (free) => onSubmit({ ...data, name: free })));
      }
      onOpenChange(false);
      reset();
    } catch (error) {
      if (held !== null && error instanceof ApiError && error.details?.code === "expired") {
        // The server no longer has the grant: authorize again, nothing typed is lost.
        dropboxHold?.drop();
        toast.error(t("dropboxExpired"));
        return;
      }
      const failure = submitFailure(
        error,
        {
          fields: [
            "name",
            "description",
            ...(signsIn ? ["callback_url"] : secretFieldNames(info.json_schema)),
            ...ENDPOINT_FIELDS,
          ],
          identifiedBy: showsName ? "name" : undefined,
        },
        tErrors,
      );
      setErrors(failure.fields);
      if (failure.toast) toast.error(failure.toast);
    }
  }

  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      {/* One column that scrolls as a whole, in the order somebody fills it:
          what it is for, which service, the key itself, what to call it and
          who may use it - the note folded away. The cards with a subtitle each,
          the paired selects and a scroll box inside the dialog read as a form
          about the form. */}
      <DialogContent
        className={cn(DIALOG_FORM, DIALOG_COLUMN)}
        dismissible={!pending}
        onOpenAutoFocus={(event) => {
          if (focusSecret()) event.preventDefault();
        }}
      >
        <DialogHeader>
          <div className="flex items-center gap-2">
            <DialogTitle>
              {t(fixedKind === "smtp_account" ? "addSmtpAccount" : "addSecret")}
            </DialogTitle>
            <ContextHelp>{t("encryptedBoundOrganizationAgent")}</ContextHelp>
          </div>
          <DialogDescription className="sr-only">
            {t("encryptedBoundOrganizationAgent")}
          </DialogDescription>
        </DialogHeader>

        <div className={DIALOG_BODY}>
          <fieldset disabled={pending} className="min-w-0 space-y-6">
            <legend className="sr-only">{t("addSecret")}</legend>
            {/* A caption over a group of buttons, not a `Label`: a label names
              one control, and this one names five. */}
            {fixedKind === undefined && (
              <div className="space-y-2">
                <p id="secret-purpose-family" className="text-sm leading-none font-medium">
                  {t("what")}
                </p>
                {/* A tile per kind of key, each wearing the marks of the services it
                covers - "Model provider" says less at a glance than the OpenAI,
                Anthropic and Gemini marks do. Taken from the catalog, so a new
                service shows up here without a change to this file. */}
                <div
                  role="group"
                  aria-labelledby="secret-purpose-family"
                  className="grid grid-cols-2 gap-2 sm:grid-cols-3"
                >
                  {PURPOSE_GROUPS.map((group) => (
                    <button
                      key={group.id}
                      type="button"
                      onClick={() => chooseCategory(group.id)}
                      aria-pressed={category === group.id}
                      title={t(`${group.words}Hint`)}
                      className={cn(
                        "flex flex-col items-start gap-2 rounded-xl border p-3 text-left text-sm font-medium transition-colors",
                        category === group.id
                          ? "border-foreground bg-accent text-foreground"
                          : "border-input text-muted-foreground hover:text-foreground hover:bg-accent/60",
                      )}
                    >
                      <span className="text-foreground flex h-5 items-center gap-2" aria-hidden>
                        {group.id === "other" ? (
                          <KeyRound className="h-4 w-4" />
                        ) : (
                          purposes
                            .filter((entry) => entry.category === group.id)
                            .slice(0, 3)
                            .map((entry) => (
                              <ProviderIcon
                                key={entry.id}
                                provider={entry.id}
                                brand={entry.icon}
                                className="h-4 w-4"
                              />
                            ))
                        )}
                      </span>
                      {t(group.words)}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {fixedKind === undefined && (
              <div className="space-y-2">
                <div className="flex items-center gap-1">
                  {" "}
                  <Label htmlFor="secret-purpose">
                    {category === "other" ? t("service") : t("whichOne")}
                  </Label>{" "}
                  <ContextHelp>
                    {chosen?.description ?? t("namingServiceWhatLets")}
                    {chosen?.help_url && (
                      <>
                        {" "}
                        <a
                          href={chosen.help_url}
                          target="_blank"
                          rel="noreferrer noopener"
                          className="underline underline-offset-4"
                        >
                          {t("whereDoIGet2")}
                        </a>
                      </>
                    )}
                  </ContextHelp>
                </div>
                {/* The entry that is in force, fallback included - the raw choice
                  is empty until somebody picks, and a trigger bound to it read as
                  blank while the hint under it already named the first service. */}
                <Select value={chosen?.id ?? ""} onValueChange={choosePurpose}>
                  <SelectTrigger id="secret-purpose">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent className="max-h-80">
                    {inCategory.map((entry) => (
                      <SelectItem key={entry.id} value={entry.id} textValue={entry.label}>
                        {/* The mark, where there is one. A vault is scanned rather
                          than read, and a logo is what the eye lands on. */}
                        <ProviderRow provider={entry.id} name={entry.label} brand={entry.icon} />
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}

            {info && signsIn && (
              <ChatGPTSignInSteps
                key={effectiveKind}
                kind={isChatGPTSignInKind(effectiveKind) ? effectiveKind : "openai_codex"}
                deviceEndpoint="/secrets/openai-codex/device"
                onDeviceAuthorized={setDeviceState}
                callbackUrl={callbackUrl}
                onCallbackUrlChange={setCallbackUrl}
                error={errors.callback_url}
                disabled={pending}
                idPrefix="secret"
              />
            )}
            {info && held !== null && <DropboxAuthorized held={held} />}
            {info && !signsIn && held === null && (
              <SecretFields
                info={authorizes ? withoutProperties(info, DROPBOX_PASTED) : info}
                value={value}
                onChange={editValue}
                disabled={pending}
                idPrefix="secret"
                errors={errors}
              />
            )}
            {info && storedWithEndpoints(effectiveKind) && (
              <EndpointsField
                value={endpoints}
                onChange={setEndpoints}
                error={endpointsError(errors, t)}
                disabled={pending}
                idPrefix="secret"
              />
            )}

            {(showsName || asksKind) && (
              <div className="grid gap-4 sm:grid-cols-2">
                {showsName && (
                  <FormField
                    label={t("name")}
                    htmlFor="secret-name"
                    error={errors.name}
                    // Full width unless the Kind select is beside it: a lone half-width
                    // input with empty space to its right reads as a field that failed
                    // to render its neighbour.
                    className={asksKind ? undefined : "sm:col-span-2"}
                  >
                    <Input
                      value={shownName}
                      onChange={(event) => {
                        setAuthFailure(null);
                        setName(event.target.value);
                      }}
                      placeholder={t("zendeskApiToken")}
                      maxLength={MAX_NAME}
                    />
                  </FormField>
                )}

                {/* Only for `custom`: every named service declares the shape it
                takes, and asking twice is asking somebody to disagree with the
                server. */}
                {asksKind && (
                  <div className="space-y-2">
                    <Label htmlFor="secret-kind">{t("kind")}</Label>
                    <Select value={kind} onValueChange={chooseKind}>
                      <SelectTrigger id="secret-kind">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {/* Not a shape a custom secret can take: a ChatGPT
                        sign-in is stored by signing in, under its provider. */}
                        {kinds
                          .filter((entry) => !isChatGPTSignInKind(entry.kind))
                          .map((entry) => (
                            <SelectItem key={entry.kind} value={entry.kind}>
                              {entry.kind === "webhook_credentials"
                                ? t("webhookCredentials")
                                : entry.name}
                            </SelectItem>
                          ))}
                      </SelectContent>
                    </Select>
                  </div>
                )}
              </div>
            )}

            <div className="space-y-2">
              <Label htmlFor="secret-visibility">{t("whoCanUse")}</Label>
              <Select
                value={visibility}
                disabled={effectiveKind === "openai_chatgpt" || fixedVisibility !== undefined}
                onValueChange={(next) => {
                  setAuthFailure(null);
                  setVisibility(next as SecretVisibility);
                }}
              >
                <SelectTrigger id="secret-visibility">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="org">{t("everyoneOrganization")}</SelectItem>
                  <SelectItem value="private">{t("onlyMe")}</SelectItem>
                </SelectContent>
              </Select>
              <p className="text-muted-foreground text-xs">
                {effectiveKind === "openai_chatgpt" ? (
                  t("chatgptOwnerOnly")
                ) : (
                  <>
                    {visibility === "org" ? t("sharedAccountAnyoneHere") : t("yoursAloneYouCan")}{" "}
                    {t("eitherWayAgentRunsWithIt")}
                  </>
                )}
              </p>
            </div>

            <MoreOptions label={t("moreOptions")}>
              <FormField
                label={t("noteOptional")}
                htmlFor="secret-description"
                error={errors.description}
                help={t("shownNextPickerWhich")}
              >
                <Textarea
                  value={description}
                  onChange={(event) => {
                    setAuthFailure(null);
                    setDescription(event.target.value);
                  }}
                  rows={2}
                  maxLength={MAX_DESCRIPTION}
                />
              </FormField>
            </MoreOptions>
            {info && authorizes && held === null && (
              <>
                <DropboxAuthorize
                  disabled={pending}
                  error={authFailure === null ? null : t(failureKey(authFailure))}
                  onStart={() => setAuthFailure(null)}
                  fields={{
                    app_key: typeof value.app_key === "string" ? value.app_key : "",
                    app_secret: typeof value.app_secret === "string" ? value.app_secret : "",
                    name: shownName.trim(),
                    description: description.trim() || null,
                    visibility,
                  }}
                />
                {/* The token an operator already holds: a way in, not the way. */}
                <MoreOptions
                  label={t("dropboxPasteInstead")}
                  open={pasting}
                  onOpenChange={changePasting}
                >
                  <SecretFields
                    info={onlyProperties(info, DROPBOX_PASTED)}
                    value={value}
                    onChange={setValue}
                    disabled={pending}
                    idPrefix="secret"
                    errors={errors}
                  />
                </MoreOptions>
              </>
            )}
          </fieldset>
        </div>

        <DialogFooter>
          <Button variant="outline" disabled={pending} onClick={() => changeOpen(false)}>
            {t("cancel2")}
          </Button>
          <Button onClick={submit} loading={pending} disabled={!complete}>
            {t(fixedKind === "smtp_account" ? "storeSmtpAccount" : "storeSecret")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

interface RotateSecretDialogProps {
  /** The secret being rotated; `null` closes the dialog. */
  secret: Secret | null;
  onOpenChange: (open: boolean) => void;
  kinds: SecretKindInfo[];
  onSubmit: (data: SecretEdit) => Promise<unknown>;
  isPending: boolean;
}

/**
 * Replace a secret's value while keeping its id.
 *
 * This is the operation the vault exists to make ordinary. Every agent binding
 * names a secret by id, so rotating one leaves all of them working - where
 * deleting it and storing a new one leaves each of them pointing at something
 * this organization no longer has, and says so only at the next run.
 *
 * The kind is fixed and shown rather than offered: the server refuses a change
 * of shape with a 400, because a capability bound to an `api_key` cannot be
 * handed an AWS key pair by whoever happened to rotate it.
 */
export function RotateSecretDialog({
  secret,
  onOpenChange,
  kinds,
  onSubmit,
  isPending,
}: RotateSecretDialogProps) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("vault");
  const [value, setValue] = useState<Record<string, unknown>>({});
  const [callbackUrl, setCallbackUrl] = useState("");
  const [deviceState, setDeviceState] = useState<string | null>(null);
  const [errors, setErrors] = useState<Readonly<Record<string, string>>>({});
  // Unset until edited, so the field opens on what the key is stored for now.
  const [endpoints, setEndpoints] = useState<string | null>(null);
  const shownEndpoints = endpoints ?? (secret?.endpoints ?? []).join("\n");
  const chatgpt = useChatGPTSignIn(
    isChatGPTSignInKind(secret?.kind) ? secret.kind : "openai_codex",
  );

  const info = secret === null ? null : kindInfo(kinds, secret.kind);
  // A ChatGPT sign-in is rotated by signing in again: there is no value to type,
  // and the grant a refused refresh left behind is the thing being replaced.
  const reconnects = isChatGPTSignInKind(secret?.kind);
  const pending = isPending || chatgpt.reconnect.isPending;
  const complete =
    info !== null &&
    (reconnects
      ? callbackUrl.trim() !== "" || deviceState !== null
      : isSecretComplete(info.json_schema, value));

  function clear() {
    setValue({});
    setCallbackUrl("");
    setDeviceState(null);
    setErrors({});
    setEndpoints(null);
  }

  function changeOpen(next: boolean) {
    if (pending) return;
    if (!next) clear();
    onOpenChange(next);
  }

  async function submit() {
    if (pending || secret === null || info === null) return;
    try {
      if (reconnects) {
        await chatgpt.reconnect.mutateAsync(
          deviceState !== null
            ? { id: secret.id, device_state: deviceState }
            : { id: secret.id, callback_url: callbackUrl.trim() },
        );
      } else {
        await onSubmit({
          id: secret.id,
          value: toSecretPayload(secret.kind, value),
          ...(storedWithEndpoints(secret.kind) && endpoints !== null
            ? { endpoints: endpointsOf(endpoints) }
            : {}),
        });
      }
      onOpenChange(false);
      clear();
    } catch (error) {
      const fields = reconnects
        ? ["callback_url"]
        : [...secretFieldNames(info.json_schema), ...ENDPOINT_FIELDS];
      const failure = submitFailure(error, { fields }, tErrors);
      setErrors(failure.fields);
      if (failure.toast) toast.error(failure.toast);
    }
  }

  return (
    <Dialog open={secret !== null} onOpenChange={changeOpen}>
      <DialogContent className={cn(DIALOG_CONFIRM, DIALOG_COLUMN)} dismissible={!pending}>
        <DialogHeader>
          <DialogTitle>
            {t(reconnects ? "chatgptReconnectNamed" : "rotateNamed", { name: secret?.name ?? "" })}
          </DialogTitle>
          <DialogDescription>
            {reconnects ? t("chatgptReconnectBody") : t("newValueReplacesOld")}
          </DialogDescription>
        </DialogHeader>

        {secret && info && (
          <div className={DIALOG_BODY}>
            <fieldset disabled={pending} className="min-w-0 space-y-4">
              <legend className="sr-only">{t("rotate")}</legend>
              <p className="text-muted-foreground text-xs">
                {t("nameCurrentlyEnds", { name: info.name })}{" "}
                <span className="font-mono">····{secret.hint}</span>
              </p>
              {reconnects ? (
                <ChatGPTSignInSteps
                  key={secret?.id}
                  kind={isChatGPTSignInKind(secret?.kind) ? secret.kind : "openai_codex"}
                  deviceEndpoint="/secrets/openai-codex/device"
                  onDeviceAuthorized={setDeviceState}
                  callbackUrl={callbackUrl}
                  onCallbackUrlChange={setCallbackUrl}
                  error={errors.callback_url}
                  disabled={pending}
                  idPrefix="rotate"
                />
              ) : (
                <>
                  <SecretFields
                    info={info}
                    value={value}
                    onChange={setValue}
                    disabled={pending}
                    idPrefix="rotate"
                    errors={errors}
                  />
                  {storedWithEndpoints(secret.kind) && (
                    <EndpointsField
                      value={shownEndpoints}
                      onChange={setEndpoints}
                      error={endpointsError(errors, t)}
                      disabled={pending}
                      idPrefix="rotate"
                    />
                  )}
                </>
              )}
            </fieldset>
          </div>
        )}

        <DialogFooter>
          <Button variant="outline" disabled={pending} onClick={() => changeOpen(false)}>
            {t("cancel3")}
          </Button>
          <Button onClick={submit} loading={pending} disabled={!complete}>
            {reconnects ? t("chatgptReconnect") : t("rotate")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
