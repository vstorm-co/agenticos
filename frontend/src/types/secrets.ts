/**
 * Types for the organization's vault.
 *
 * The one thing nothing here can express is a value coming back out. There is
 * no endpoint that returns a plaintext, by design, so a stored secret is a
 * name, a kind and four characters - and a `SecretPayload` only ever travels
 * outward.
 */

import type { JsonSchema } from "./agents";

/** Which shape a secret has. Mirrors `SecretKind` in `app/core/secret_kinds.py`. */
export type SecretKind =
  | "none"
  | "api_key"
  | "azure_openai"
  | "aws_credentials"
  | "gcp_service_account"
  | "github_oauth_app"
  | "google_oauth_app"
  | "mcp_oauth_client"
  | "slack_oauth_app"
  | "git_token"
  | "entra_app"
  | "dropbox_app"
  | "http_credential"
  | "webhook_credentials"
  | "smtp_account"
  | "microsoft_oauth_app"
  | "openai_codex"
  | "openai_chatgpt";

/**
 * Every kind a person can save. `none` is not one of them: it says "there is no
 * credential", which is an answer a provider credential may give and a secret
 * may not - `POST /secrets` refuses it with a 422.
 */
export type StorableSecretKind = Exclude<SecretKind, "none">;

/**
 * A secret a capability declares it cannot work without. Mirrors
 * `SecretRequirement` in `app/core/secret_kinds.py`.
 *
 * A capability names a *kind*, never an instance: the code says "I need an API
 * key", the binding says which one. `none` is not among the kinds it may name -
 * the server refuses that declaration outright - which is what lets a picker
 * compare this against a stored secret's own kind directly.
 */
export interface SecretRequirement {
  kind: StorableSecretKind;
  /**
   * Further kinds that satisfy it besides `kind` - the coding agent takes an API
   * key or a ChatGPT sign-in. Optional here, always on the wire.
   */
  also_accepts?: StorableSecretKind[];
  /** What the capability's author said it is for, shown beside the picker. */
  description: string;
  /**
   * When the key is actually needed, or null for "always".
   *
   * A capability can offer several providers where only some authenticate - web
   * search takes a key for Tavily and none for DuckDuckGo. The rule is data
   * rather than a predicate precisely so this side can evaluate the same one
   * the server does: asking for a key the server will not demand is as wrong as
   * not asking for one it will.
   */
  required_when: SecretCondition | null;
  /**
   * Configurations that may use a key without needing one - a browser's proxy
   * that may or may not sign in. The picker is offered with a "none" choice.
   */
  optional_when?: SecretCondition | null;
  /**
   * Which service in the catalog the key is for - a `services.json` id such as
   * `llamaparse` - or null where `required_when` already names it.
   *
   * The two are the same question asked of different capabilities. Web search
   * offers several providers and the chosen one *is* the service, so the
   * condition answers it. A capability with one service and an unconditional key
   * has no condition to read, and without this it falls back to "any key of the
   * right kind", which is every API key in the vault.
   */
  purpose: string | null;
  /**
   * Which services a key may be for, by a config field whose values are not
   * service ids - the coding agent's `claude_code` takes an `anthropic` key,
   * `codex` an `openai` key or an `openai_codex` sign-in. Read before
   * `required_when` and `purpose`. Optional here, always on the wire.
   */
  purposes_by?: PurposesByValue | null;
  /**
   * Config fields naming an address the key is sent to - the coding agent's
   * gateway, a browser's hosted service or proxy. The key goes there only when
   * it is stored for it. Optional here, always on the wire.
   */
  sent_to?: SentTo[];
}

/** A config field holding an address the key goes to. Mirrors `SentTo`. */
export interface SentTo {
  field: string;
  when: SecretCondition | null;
}

/** Purposes per value of one config field. Mirrors `PurposesByValue`. */
export interface PurposesByValue {
  field: string;
  purposes: Record<string, string[]>;
  /**
   * Per value, a config field that, once set, points the key at an endpoint the
   * platform cannot name - Claude Code's `base_url` - so any key fits.
   */
  open_when_set: Record<string, string>;
}

/** "This config field is one of these values." Mirrors `SecretCondition`. */
export interface SecretCondition {
  field: string;
  equals: string[];
}

/** Whether a binding's current configuration needs the declared secret. */
export function secretIsRequired(
  requirement: SecretRequirement,
  config: Record<string, unknown>,
): boolean {
  const condition = requirement.required_when;
  if (!condition) return true;
  return condition.equals.includes(String(config[condition.field]));
}

/** Whether a secret of `kind` satisfies the requirement, as the server checks at publish. */
export function acceptsKind(requirement: SecretRequirement, kind: string): boolean {
  return (
    kind === requirement.kind || (requirement.also_accepts ?? []).some((also) => also === kind)
  );
}

/** Whether the picker belongs on the form: the key is needed, or merely usable. */
export function secretIsOffered(
  requirement: SecretRequirement,
  config: Record<string, unknown>,
): boolean {
  const optional = requirement.optional_when;
  return (
    secretIsRequired(requirement, config) ||
    (optional != null && optional.equals.includes(String(config[optional.field])))
  );
}

/**
 * A secret on its way to the server: the kind, plus whatever that kind declares.
 *
 * The fields are deliberately not enumerated. `GET /secrets/kinds` serves the
 * JSON Schema each form is generated from, and a second copy of those five
 * shapes written out here is a copy that drifts - which is the reason the
 * endpoint exists at all. What the shapes have in common is the discriminator,
 * and that is what this type states.
 */
export interface SecretPayload {
  kind: SecretKind;
  [field: string]: unknown;
}

/** One kind as the forms render it, with the schema they are generated from. */
export interface SecretKindInfo {
  kind: StorableSecretKind;
  name: string;
  description: string;
  json_schema: JsonSchema;
}

export interface SecretKindList {
  items: SecretKindInfo[];
  total: number;
}

/** A stored secret, identified by everything except what it holds. */
/**
 * One place a secret is used, so "can I delete this" has an answer. Something in a
 * member's own space comes with its kind alone: no id, name or parent.
 */
export interface SecretUsage {
  kind:
    | "agent"
    | "agent_environment"
    | "routine"
    | "workflow"
    | "knowledge_base"
    | "sync_source"
    | "model_profile"
    | "mcp_connection"
    | "channel_bot"
    | "service_connection"
    | "sandbox_connection"
    | "external_agent"
    | "organization"
    | "watch"
    | "conversation_task";
  id: string | null;
  name: string | null;
  /** The page that shows it when it has none of its own: a sync source's knowledge base, an environment's agent. */
  parent_id?: string | null;
}

/** One thing a secret can be for. Mirrors `app/core/secret_purposes.py`. */
export interface SecretPurpose {
  id: string;
  label: string;
  // `connector` was missing here while the server sent it and the dialog grouped
  // by it - the same stale-union shape as the portal card's blocked reason.
  category: "model_provider" | "search" | "observability" | "connector" | "other";
  /** The shape of credential this service takes - the form follows from it. */
  kind: StorableSecretKind;
  help_url: string | null;
  description: string;
  /**
   * The brand mark to draw, as the console's glyph table names them. Empty for a
   * model provider - whose id already is a key - and for a service whose brand
   * has no mark, which falls back to a monogram.
   */
  icon: string;
}

export interface SecretPurposeList {
  items: SecretPurpose[];
  total: number;
}

/** How far a secret reaches. The same scale every shared resource here uses. */
export type SecretVisibility = "private" | "team" | "org";

/**
 * What the server did about the Dropbox authorization a rotation replaced; see
 * `PATCH /secrets/{id}`. `revoking`: a background job asks Dropbox once the change
 * is saved. `kept`: another credential here still uses it.
 */
export type PreviousAuthorization = "revoking" | "kept";

export interface Secret {
  /** Effective edit access in listings; absent on older deployments or write responses. */
  can_edit?: boolean;
  /** Effective credential rotation access in vault listings. */
  can_rotate?: boolean;
  id: string;
  name: string;
  description: string | null;
  kind: StorableSecretKind;
  /**
   * Four characters of the field that *identifies* the credential rather than
   * the one that authenticates it, where the two differ - an AWS access key id
   * is not confidential and its secret access key is.
   */
  hint: string;
  /** What the key is for - a provider id, a service id, or `custom`. */
  purpose?: string;
  visibility?: SecretVisibility;
  owner_user_id?: string | null;
  /** Whose key it is, when it belongs to one person rather than the team. */
  owner_email?: string | null;
  /**
   * Base URLs a member may point this key at - a gateway, a self-hosted server.
   * Set only together with the value; a provider's own API needs none.
   */
  endpoints?: string[];
  /**
   * Who stored it, by id - the seed the fallback avatar's colour comes from, so
   * the author wears the same hue here as in member and run lists. Still set once
   * they have left the organization, when `created_by_email` is null.
   */
  created_by_user_id?: string | null;
  /** Who stored it; null once that account has left the organization. */
  created_by_email?: string | null;
  created_by_avatar_url?: string | null;
  /**
   * How many people hold an explicit grant on this key.
   *
   * Read next to `visibility`, never instead of it: an org-wide key reaches
   * everybody whatever this says, and a private one shared with four people is
   * a different thing from a private one shared with nobody.
   */
  shared_with?: number;
  /**
   * What breaks if this is deleted. Empty is the interesting case: a key
   * nothing binds is one nobody can account for.
   */
  used_by?: SecretUsage[];
  created_at?: string;
  updated_at?: string;
}

export interface SecretList {
  items: Secret[];
  total: number;
}

/** What `POST /secrets` takes. */
export interface NewSecret {
  name: string;
  description?: string | null;
  value: SecretPayload;
  /** What it is for. Drives which providers the model picker can offer. */
  purpose?: string;
  visibility?: SecretVisibility;
  /** Where the key may be sent when a member types the address. */
  endpoints?: string[];
}

/**
 * What `PATCH /secrets/{id}` takes.
 *
 * Rotation keeps the id, which is the point: every agent binding names a secret
 * by id, so replacing the value leaves all of them working. The kind cannot
 * change - the server answers 400 - so it is not offered.
 */
/** A saved secret as `PATCH /secrets/{id}` answers it. */
export interface SecretUpdated extends Secret {
  /** Set when a Dropbox credential's refresh token changed. */
  previous_authorization?: PreviousAuthorization | null;
}

export interface SecretEdit {
  id: string;
  name?: string;
  description?: string | null;
  value?: SecretPayload;
  /** Sent only with `value`: a key's addresses change only with its value. */
  endpoints?: string[];
}

export type ChatGPTSignInKind = "openai_codex" | "openai_chatgpt";

export function isChatGPTSignInKind(value: unknown): value is ChatGPTSignInKind {
  return value === "openai_codex" || value === "openai_chatgpt";
}

/** The address a binding's configuration sends its key to, when it names one. */
export function addressOf(
  requirement: SecretRequirement,
  config: Readonly<Record<string, unknown>>,
): string | undefined {
  for (const target of requirement.sent_to ?? []) {
    if (target.when && !target.when.equals.includes(String(config[target.when.field]))) continue;
    const address = config[target.field];
    if (typeof address === "string" && address.trim()) return address.trim();
  }
  return undefined;
}
