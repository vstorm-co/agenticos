"use client";

import { normalizeIdentifier } from "@/lib/normalize-identifier";
import { useEffect, useState } from "react";
import { Building2, User } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Button,
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Label,
  MoreOptions,
  Switch,
  Textarea,
} from "@/components/ui";
import { ServerMark } from "@/components/mcp/mcp-server-mark";
import { ContextHelp } from "@/components/ui/context-help";
import { cn } from "@/lib/utils";
import { needsGoogleOAuthClient } from "@/lib/mcp-oauth";

import { McpOAuthClientFields } from "@/components/mcp/mcp-oauth-client-fields";
import {
  AudiencePicker,
  EVERYONE,
  audiencePayload,
  type Audience,
} from "@/components/sharing/audience-picker";
import {
  SCOPE_LABEL,
  type ConnectionFormValues,
  type DraftAuth,
  type DraftState,
  type Scope,
} from "@/components/mcp/mcp-server-list-types";
import { probeMcpSignIn, type McpSignInProbeResult } from "@/lib/mcp-connections-api";
import { slugForPrefix } from "@/lib/mcp-servers";
import { DIALOG_FORM, DIALOG_SCROLL } from "@/lib/dialog-sizes";

const AUTH_CHOICES: { value: DraftAuth; labelKey: string; hintKey: string }[] = [
  { value: "none", labelKey: "authChoiceNone", hintKey: "authNoneHint" },
  { value: "token", labelKey: "authApiToken", hintKey: "authTokenHint" },
  { value: "oauth", labelKey: "authOauth", hintKey: "authOauthHint" },
];

/**
 * Which kind of account a server is best connected with (#2073).
 *
 * A server people sign in to acts on each person's own data - their mail, their
 * pages, their tickets - so each person connecting their own is the honest
 * default; one taking a key is usually a service account the organization owns.
 */
function recommendedScope(draft: DraftState): Scope {
  return draft.row.entry?.auth === "oauth" ? "personal" : "organization";
}

/** How the dialog's fields start, read off the row and any connection being edited. */
function initialAuth(draft: DraftState): DraftAuth {
  if (draft.existing?.auth_type === "oauth") return "oauth";
  if (draft.row.entry?.auth === "oauth") return "oauth";
  if (draft.row.entry?.auth === "none") return "none";
  return "token";
}

interface McpConnectionDialogProps {
  draft: DraftState | null;
  onClose: () => void;
  submitting: boolean;
  canManageOrganization: boolean;
  onSubmit: (values: ConnectionFormValues) => void;
}

/**
 * Connect or edit one MCP server.
 *
 * The form fields live here rather than in the list: the list opens the dialog
 * with a `DraftState` (the row, and the connection if editing) and reads back a
 * `ConnectionFormValues` on submit. The inner form is keyed on the draft, so
 * switching from one server to another remounts it with fresh seeded state
 * rather than carrying the last one's name and token across.
 */
export function McpConnectionDialog({
  draft,
  onClose,
  submitting,
  canManageOrganization,
  onSubmit,
}: McpConnectionDialogProps) {
  return (
    <Dialog open={draft !== null} onOpenChange={(open) => !open && !submitting && onClose()}>
      {/* Scrolls as one piece: with OAuth chosen the form carries a client
          block under the auth choice, and on a laptop viewport a dialog with
          no ceiling put "Connect & check" below the fold. */}
      <DialogContent dismissible={!submitting} className={cn(DIALOG_FORM, DIALOG_SCROLL)}>
        {draft !== null && (
          <ConnectionForm
            key={draft.existing?.id ?? draft.row.key}
            draft={draft}
            submitting={submitting}
            canManageOrganization={canManageOrganization}
            onCancel={onClose}
            onSubmit={onSubmit}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function ConnectionForm({
  draft,
  submitting,
  canManageOrganization,
  onCancel,
  onSubmit,
}: {
  draft: DraftState;
  submitting: boolean;
  canManageOrganization: boolean;
  onCancel: () => void;
  onSubmit: (values: ConnectionFormValues) => void;
}) {
  const t = useTranslations("mcp");
  const [label, setLabel] = useState(draft.existing?.label ?? "");
  // Shown only after a submit that left it empty, so the field is not red before
  // anybody has typed.
  const [labelMissing, setLabelMissing] = useState(false);
  // A second account is named up front, not under More options: it is the one
  // thing the form cannot go without.
  const needsLabel = draft.needsLabel === true;
  const [name, setName] = useState(
    draft.existing?.name ?? draft.suggestedName ?? slugForPrefix(draft.row.entry?.key ?? ""),
  );
  const fields = draft.row.entry?.personal_fields ?? [];
  const personal = draft.existing ? draft.existing.auth_type === "fields" : fields.length > 0;
  const [values, setValues] = useState<Record<string, string>>({});
  const replacing = Object.values(values).some(Boolean);
  const revision = draft.row.entry?.field_revision;
  const [url, setUrl] = useState(
    (personal ? draft.row.entry?.url : draft.existing?.url) ??
      draft.row.entry?.url ??
      draft.existing?.url ??
      "",
  );
  const [token, setToken] = useState("");
  const [auth, setAuth] = useState<DraftAuth>(() => initialAuth(draft));
  const [clearToken, setClearToken] = useState(false);
  const [includeInstructions, setIncludeInstructions] = useState(
    draft.existing?.include_instructions ?? false,
  );
  const [identityUrl, setIdentityUrl] = useState(draft.existing?.send_identity ? url.trim() : null);
  const sendIdentity = identityUrl === url.trim();
  const [mcpApps, setMcpApps] = useState(draft.existing?.mcp_apps ?? false);
  const [mcpAppDomains, setMcpAppDomains] = useState(
    (draft.existing?.mcp_app_domains ?? []).join("\n"),
  );
  const [scope, setScope] = useState<Scope>(personal ? "personal" : draft.scope);
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [audience, setAudience] = useState<Audience>(EVERYONE);
  const tAudience = useTranslations("audience");
  // A server typed in by hand has no catalog key to seed the prefix from, so
  // the prefix follows the name until the person edits it themselves.
  const custom = draft.row.entry === null && draft.existing === null;
  const [prefixEdited, setPrefixEdited] = useState(false);
  const [signIn, setSignIn] = useState<"checking" | McpSignInProbeResult | null>(null);
  // Catalog sign-in can use the organization's app too; custom URLs are probed on blur.
  useEffect(() => {
    if (custom || draft.existing !== null || draft.row.entry?.auth !== "oauth") return;
    let current = true;
    void probeMcpSignIn(url).then(
      (result) => {
        if (current) setSignIn(result);
      },
      () => {
        if (current) setSignIn(null);
      },
    );
    return () => {
      current = false;
    };
  }, [custom, draft.existing, draft.row.entry?.auth, url]);
  const recommended = recommendedScope(draft);
  const scopes = (["organization", "personal"] as const).filter(
    (option) => option !== "organization" || (canManageOrganization && !personal),
  );

  // A server added by its address is asked whether people can sign in to it,
  // once its address is typed: the form then offers sign-in instead of a token
  // it does not use, and says when the provider needs a client made by hand.
  const probe = async () => {
    if (!custom || !/^https?:\/\/\S+$/.test(url.trim())) return;
    setSignIn("checking");
    const result = await probeMcpSignIn(url.trim()).catch(() => null);
    setSignIn(result);
    if (result?.sign_in) setAuth("oauth");
  };

  // What the connection is called and the prefix its tools carry. A catalog
  // server already has both - and its address and how it signs in - so all of
  // that waits in the fold under the form, and what is left above it is the
  // one thing the catalog cannot know: whose account, and a token if it takes
  // one. A server typed in by hand, or one being edited, starts with them,
  // because there they are the fields being decided. The display name leads:
  // the slug is a technical name with a constraint to explain, and leading
  // with that is what left two Notion accounts called `notion` and `notion-2`.
  const known = draft.row.entry !== null && draft.existing === null;
  // Side by side: two short fields, each with a line of explanation under it.
  const identity = (
    <div className="grid gap-4 sm:grid-cols-2">
      <div>
        <Label htmlFor="mcp-label" className="flex h-5 items-center">
          {t("displayName")}
        </Label>
        <Input
          id="mcp-label"
          value={label}
          onChange={(event) => {
            setLabel(event.target.value);
            if (event.target.value.trim()) setLabelMissing(false);
            if (custom && !prefixEdited) setName(slugForPrefix(event.target.value));
          }}
          placeholder={t("displayNamePlaceholder")}
          maxLength={64}
          required={needsLabel}
          aria-required={needsLabel}
          aria-invalid={labelMissing}
          aria-describedby={needsLabel ? "mcp-label-hint" : undefined}
          className="mt-1.5"
        />
        {needsLabel && (
          <p
            id="mcp-label-hint"
            className={cn(
              "mt-1 text-xs",
              labelMissing ? "text-destructive-ink" : "text-muted-foreground",
            )}
          >
            {t("secondAccountNeedsLabel")}
          </p>
        )}
      </div>
      <div>
        <div className="flex h-5 items-center gap-1">
          <Label htmlFor="mcp-name">{t("name")}</Label>
          <ContextHelp>{t("namePrefixesToolNames", { scope })}</ContextHelp>
        </div>
        <Input
          id="mcp-name"
          value={name}
          onChange={(event) => {
            setName(event.target.value);
            setPrefixEdited(true);
          }}
          onBlur={() => setName(name === draft.existing?.name ? name : normalizeIdentifier(name))}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          placeholder={t("prefixPlaceholder")}
          maxLength={32}
          className="mt-1.5"
        />
      </div>
    </div>
  );
  // A client registered at the provider by hand: optional for most servers, so
  // folded with the rest - and unfolded when the probe says this one needs it.
  const ownClient = auth === "oauth" && draft.existing === null;
  const sharedClient =
    signIn !== null && signIn !== "checking" && signIn.organization_client_available === true;
  const googleClient = ownClient && needsGoogleOAuthClient(url) && !sharedClient;
  const needsClient =
    !sharedClient &&
    (googleClient ||
      (signIn !== null && signIn !== "checking" && signIn.sign_in && !signIn.registers_clients));

  // The hint under the radio group. It used to be rendered as the *key* -
  // `authTokenHint` on screen, in every locale (#446).
  const hint = AUTH_CHOICES.find((choice) => choice.value === auth)?.hintKey;
  const urlField = (
    <div>
      <Label htmlFor="mcp-url">{t("serverUrl")}</Label>
      <Input
        id="mcp-url"
        readOnly={personal}
        value={url}
        onChange={(event) => {
          setUrl(event.target.value);
          setSignIn(null);
        }}
        onBlur={probe}
        placeholder="https://example.com/mcp"
        maxLength={2048}
        className="mt-1.5 font-mono text-base md:text-sm"
      />
      {signIn !== null && (
        <p className="text-muted-foreground mt-1 text-xs" role="status">
          {signIn === "checking"
            ? t("signInChecking")
            : !signIn.sign_in
              ? t("signInNone")
              : signIn.registers_clients || sharedClient
                ? t("signInSupported")
                : t("signInNeedsClient")}
        </p>
      )}
    </div>
  );
  const authField = (
    <div>
      <Label>{t("authentication")}</Label>
      <div
        className="mt-1.5 flex flex-wrap gap-2"
        role="radiogroup"
        aria-label={t("authentication2")}
      >
        {AUTH_CHOICES.map((choice) => (
          <button
            key={choice.value}
            type="button"
            role="radio"
            aria-checked={auth === choice.value}
            onClick={() => setAuth(choice.value)}
            className={cn(
              "rounded-md border px-3 py-1.5 text-sm transition-colors",
              auth === choice.value
                ? "border-foreground/30 bg-accent text-foreground"
                : "border-input text-muted-foreground hover:text-foreground",
            )}
          >
            {t(choice.labelKey)}
          </button>
        ))}
      </div>
      {/* The grant is the consenting person's at the provider, so revoking their
          access there stops the organization's server until somebody signs in
          again - why a shared service account is the one to consent with. It
          replaces the sign-in hint rather than stacking a second line under it. */}
      <p className="text-muted-foreground mt-1.5 text-xs">
        {auth === "oauth" && scope === "organization"
          ? t("whoeverSignsGrantsIf")
          : hint === undefined
            ? null
            : t(hint)}
      </p>
    </div>
  );

  return (
    <>
      <DialogHeader className="flex-row items-center gap-3 space-y-0">
        <ServerMark row={draft.row} className="size-11" />
        <DialogTitle>
          {draft.existing
            ? t("editNamed", { name: draft.existing.name })
            : custom
              ? t("connectCustomForScope", { scope })
              : t("connectForScope", { name: draft.row.name, scope })}
        </DialogTitle>
      </DialogHeader>
      <fieldset disabled={submitting} className="min-w-0 space-y-4" data-tour="mcp-dialog-form">
        <legend className="sr-only">{t("connectAction")}</legend>
        {!known && (
          <>
            {identity}
            {urlField}
          </>
        )}
        {known && needsLabel && identity}
        {/* Only where there is a choice: a dialog that can connect one kind of
            account says whose in its title, and one card restating it is a
            question with a single answer. */}
        {scopes.length > 1 && (
          <div>
            {/* One choice, said as what it means for the people using it (#2073):
              one shared account an admin sets up, or each person's own. Two
              segments and one line on the chosen one, where two cards each
              carrying a paragraph filled a phone's screen. */}
            <div
              className="bg-muted grid grid-cols-2 gap-1 rounded-lg p-1"
              role="radiogroup"
              aria-label={t("connect2")}
            >
              {scopes.map((option) => {
                const Icon = option === "organization" ? Building2 : User;
                return (
                  <button
                    key={option}
                    type="button"
                    role="radio"
                    aria-checked={scope === option}
                    disabled={draft.existing !== null}
                    onClick={() => setScope(option)}
                    className={cn(
                      "flex min-h-9 min-w-0 flex-col items-center justify-center rounded-md px-2 py-1.5 text-center text-sm font-medium transition-colors",
                      scope === option
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground",
                      draft.existing !== null && "cursor-not-allowed opacity-60",
                    )}
                  >
                    <span className="flex max-w-full items-center gap-2">
                      <Icon className="size-3.5 shrink-0" aria-hidden />
                      <span className="leading-tight">{t(SCOPE_LABEL[option])}</span>
                    </span>
                    {option === recommended && draft.row.entry !== null && (
                      <span className="text-muted-foreground text-xs leading-4 font-normal">
                        {t("recommended")}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
            <p className="text-muted-foreground mt-1.5 text-xs">
              {scope === "organization" ? t("everyAgentCanReach") : t("yoursAloneYourOwn")}
            </p>
            {draft.existing !== null && (
              // Moving a live connection between owners would mean re-sealing
              // its credential under another envelope and changing who may
              // revoke it. Disconnect and connect again is the honest path.
              <p className="text-muted-foreground mt-1 text-xs">
                {t("existingConnectionCannotChange")}
              </p>
            )}
          </div>
        )}

        {scope === "organization" && draft.existing === null && (
          // A department's server stays the department's (#2072). "Only me" is
          // left out: that is the other card above, the person's own account.
          <div>
            <Label>{tAudience("label")}</Label>
            <div className="mt-1.5">
              <AudiencePicker value={audience} onChange={setAudience} withOnlyMe={false} />
            </div>
          </div>
        )}

        {!known && !personal && authField}

        {auth === "oauth" && draft.row.tokenHint && (
          <p className="text-muted-foreground text-sm">{draft.row.tokenHint}</p>
        )}

        {googleClient && (
          <div className="space-y-4">
            <p className="text-sm">{t("googleOAuthClientRequired")}</p>
            {draft.row.entry?.docs_url && (
              <a
                href={draft.row.entry.docs_url}
                target="_blank"
                rel="noopener noreferrer"
                className="text-sm font-medium underline underline-offset-4"
              >
                {t("googleOAuthSetupGuide")}
              </a>
            )}
            <McpOAuthClientFields
              catalogKey={draft.row.entry?.key}
              clientId={clientId}
              clientSecret={clientSecret}
              onClientIdChange={setClientId}
              onClientSecretChange={setClientSecret}
              required
            />
          </div>
        )}

        <div className={cn(auth !== "token" && "hidden")}>
          {personal ? (
            <div className="space-y-4">
              {known && urlField}
              {fields.map((field) => (
                <div key={field.name}>
                  <div className="flex flex-wrap items-baseline justify-between gap-1">
                    <Label htmlFor={`mcp-field-${field.name}`} className="break-all">
                      {field.label}
                      {field.required && <span aria-hidden="true"> *</span>}
                    </Label>
                    <code className="text-muted-foreground text-xs break-all">{field.header}</code>
                  </div>
                  <Input
                    id={`mcp-field-${field.name}`}
                    aria-describedby={field.description ? `hint-${field.name}` : undefined}
                    className="mt-1.5"
                    type={field.sensitive ? "password" : field.type}
                    autoComplete="off"
                    spellCheck={false}
                    required={field.required && (replacing || !draft.existing?.has_auth_token)}
                    disabled={clearToken}
                    maxLength={4096}
                    value={values[field.name] ?? ""}
                    placeholder={
                      draft.existing?.has_auth_token && !replacing && !clearToken ? "••••••" : ""
                    }
                    onChange={(event) => setValues({ ...values, [field.name]: event.target.value })}
                  />
                  {field.description && (
                    <p
                      id={`hint-${field.name}`}
                      className="text-muted-foreground mt-1 text-xs break-words"
                    >
                      {field.description}
                    </p>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <>
              <Label htmlFor="mcp-token">{t("accessToken")}</Label>
              {/* The catalog's own advice for *this* server, which used to sit on
              the card. It is instructions for filling in the field below it,
              so it belongs next to the field and not in a list somebody is
              still browsing. Generic guidance is the main reason token setup
              fails, which is why the backend carries a per-entry hint. */}
              {draft.row.tokenHint && (
                <p className="text-muted-foreground mt-1.5 text-xs">{draft.row.tokenHint}</p>
              )}
              <Input
                id="mcp-token"
                type="password"
                value={token}
                onChange={(event) => {
                  setToken(event.target.value);
                  if (event.target.value) setClearToken(false);
                }}
                placeholder={
                  draft.existing?.has_auth_token
                    ? "•••••• (stored - type to replace)"
                    : t("pasteHere")
                }
                maxLength={4096}
                className="mt-1.5 font-mono text-base md:text-sm"
              />
            </>
          )}
          <p className="text-muted-foreground mt-1 text-xs">{t("storedEncryptedNeverShown")}</p>
          {draft.existing?.has_auth_token && !token && !replacing && (
            <div className="mt-2 flex items-center gap-2">
              <Switch id="mcp-clear-token" checked={clearToken} onCheckedChange={setClearToken} />
              <Label htmlFor="mcp-clear-token" className="text-xs font-normal">
                {t("removeStoredCredential")}
              </Label>
            </div>
          )}
        </div>

        {/* Editing only: a new connection has not answered yet, so there is
            nothing of the server's to read, and the choice is easier made
            once its tools are on screen. */}
        {draft.existing && (
          <div className="flex items-start gap-2">
            <Switch
              id="mcp-instructions"
              checked={includeInstructions}
              onCheckedChange={setIncludeInstructions}
              className="mt-0.5"
            />
            <div className="flex min-w-0 items-start gap-1">
              <Label htmlFor="mcp-instructions" className="leading-snug font-normal">
                {t("includeServerInstructions")}
              </Label>
              <ContextHelp>{t("includeServerInstructionsHint")}</ContextHelp>
            </div>
          </div>
        )}
        {draft.existing && (
          <div className="flex items-start gap-2">
            <Switch
              id="mcp-apps"
              checked={mcpApps}
              onCheckedChange={setMcpApps}
              className="mt-0.5"
            />
            <div className="flex min-w-0 items-start gap-1">
              <Label htmlFor="mcp-apps" className="leading-snug font-normal">
                {t("showServerPages")}
              </Label>
              <ContextHelp>{t("showServerPagesHint")}</ContextHelp>
            </div>
          </div>
        )}

        {draft.existing && scope === "organization" && (
          <div className="flex items-start gap-2">
            <Switch
              id="mcp-send-identity"
              checked={sendIdentity}
              onCheckedChange={(enabled) => setIdentityUrl(enabled ? url.trim() : null)}
              className="mt-0.5"
            />
            <div className="flex min-w-0 items-start gap-1">
              <Label htmlFor="mcp-send-identity" className="leading-snug font-normal">
                {t("sendMemberIdentity")}
              </Label>
              <ContextHelp>{t("sendMemberIdentityHint")}</ContextHelp>
            </div>
          </div>
        )}

        {draft.existing && mcpApps && (
          <div className="space-y-2">
            <Label htmlFor="mcp-app-domains">{t("serverPageDomains")}</Label>
            <Textarea
              id="mcp-app-domains"
              aria-describedby="mcp-app-domains-hint"
              value={mcpAppDomains}
              onChange={(event) => setMcpAppDomains(event.target.value)}
              rows={3}
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
            />
            <p id="mcp-app-domains-hint" className="text-muted-foreground text-xs">
              {t("serverPageDomainsHint")}
            </p>
          </div>
        )}

        {(known || ownClient) && (
          <MoreOptions
            key={needsClient ? "needs-client" : "optional"}
            label={t("moreOptions")}
            // Closed even when opened through Configure: who connects and who
            // may use it are the decisions, and the address and names under
            // here are the catalog's. Open only when it holds something
            // required - a provider that hands out no client of its own.
            defaultOpen={needsClient && !googleClient}
          >
            {known && (
              <>
                {!personal && urlField}
                {!personal && authField}
                {!needsLabel && identity}
              </>
            )}
            {/* Only for a connection being made: editing saves fields, it does
                not start a consent, so a client typed here would go nowhere. */}
            {ownClient && !googleClient && (
              <McpOAuthClientFields
                catalogKey={draft.row.entry?.key}
                clientId={clientId}
                clientSecret={clientSecret}
                onClientIdChange={setClientId}
                onClientSecretChange={setClientSecret}
              />
            )}
          </MoreOptions>
        )}
      </fieldset>
      <DialogFooter>
        <Button variant="ghost" onClick={onCancel} disabled={submitting}>
          {t("cancel")}
        </Button>
        <Button
          onClick={() => {
            if (needsLabel && !label.trim()) {
              setLabelMissing(true);
              return;
            }
            onSubmit({
              ...(replacing && revision
                ? { personal: { auth_fields: values, field_revision: revision } }
                : {}),
              label,
              name: name === draft.existing?.name ? name : normalizeIdentifier(name),
              url,
              token,
              auth,
              clearToken,
              includeInstructions,
              mcpApps,
              sendIdentity,
              mcpAppDomains: [
                ...new Set(
                  mcpAppDomains
                    .split(/\r?\n/)
                    .map((origin) => origin.trim())
                    .filter(Boolean),
                ),
              ],
              scope,
              clientId,
              clientSecret,
              audience: audiencePayload(audience),
            });
          }}
          disabled={
            submitting ||
            (personal &&
              !clearToken &&
              (replacing || !draft.existing?.has_auth_token || url !== draft.existing.url) &&
              (!revision || fields.some((field) => field.required && !values[field.name]?.trim())))
          }
          data-tour="mcp-dialog-connect"
        >
          {submitting ? t("saving") : draft.existing ? t("save") : t("connectCheck")}
        </Button>
      </DialogFooter>
    </>
  );
}
