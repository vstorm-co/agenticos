/**
 * The shell's commands, typed, and what they answer, checked.
 *
 * Each function is one command from `console.rs`. What comes back crosses a
 * process boundary from a binary that may be older or newer than this page, so
 * it is decoded here rather than cast: a shape this console does not know is a
 * `ShellError`, not a settings page drawn from `undefined`.
 */

import { deviceIdentitySchema, type DeviceIdentity } from "@/lib/desktop/routine-work";

import { isLook, type Look } from "@/lib/appearance";
import { invokeShell, ShellError } from "@/lib/desktop/shell";
import type { Theme } from "@/stores/theme-store";

export interface Appearance {
  look: Look;
  mode: Theme;
}

export type BlobbyCharacter =
  | { kind: "cast"; id: string }
  | { kind: "agent"; agent_id: string; slug: string; name: string; color_slot: number | null }
  | { kind: "custom"; seed: string; color_slot: number | null };

export const CHATTER = ["quiet", "normal", "chatty"] as const;
export type Chatter = (typeof CHATTER)[number];

/** How small and how large blobby may be made - the shell holds it to the same range. */
export const BLOBBY_SIZE = { min: 0.6, max: 1.6 } as const;

export interface BlobbySettings {
  enabled: boolean;
  character: BlobbyCharacter;
  chatter: Chatter;
  /** Bubbles about runs, approvals and questions. */
  activity: boolean;
  /** Strolls along the bottom of the screen when idle. */
  roams: boolean;
  /** How big it is, as a multiple of its natural size (`BLOBBY_SIZE`). */
  size: number;
  position: { x: number; y: number } | null;
}

export const SHORTCUT_ACTIONS = [
  "open_console",
  "quick_ask",
  "screenshot_chat",
  "dictate",
  "voice_call",
] as const;
export type ShortcutAction = (typeof SHORTCUT_ACTIONS)[number];

export interface ShortcutBinding {
  action: ShortcutAction;
  accelerator: string | null;
  /** Set when the binding could not be taken, because another application holds it. */
  problem: string | null;
}

export interface WindowPreferences {
  keep_running: boolean;
  badge: boolean;
  launch_at_login: boolean;
}

/** An agent in the tray's and the Dock's "New Chat With" (`pinned.rs`). */
export interface PinnedAgent {
  id: string;
  name: string;
}

export interface DesktopState {
  connection_revision?: string;
  appearance: Appearance;
  blobby: BlobbySettings;
  pinned: PinnedAgent[];
  shortcuts: ShortcutBinding[];
  window: WindowPreferences;
}

export type Notice =
  | { kind: "inbox"; title: string; body: string; path: string }
  | {
      kind: "approval";
      title: string;
      body: string;
      path: string;
      approval_id: string;
      approve_label: string;
      reject_label: string;
    };

export interface ApprovalDecision {
  approval_id: string;
  approved: boolean;
}

type Fields = Record<string, unknown>;

function record(value: unknown, what: string): Fields {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new ShellError("malformed", what);
  }
  return value as Fields;
}

function field<T>(fields: Fields, key: string, guard: (value: unknown) => value is T): T {
  const value = fields[key];
  if (!guard(value)) throw new ShellError("malformed", key);
  return value;
}

const isString = (value: unknown): value is string => typeof value === "string";
const isBoolean = (value: unknown): value is boolean => typeof value === "boolean";
const isNumber = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value);
const isSlot = (value: unknown): value is number | null => value === null || isNumber(value);
const isMode = (value: unknown): value is Theme =>
  value === "light" || value === "dark" || value === "system";
const isChatter = (value: unknown): value is Chatter =>
  (CHATTER as readonly unknown[]).includes(value);
const isAction = (value: unknown): value is ShortcutAction =>
  (SHORTCUT_ACTIONS as readonly unknown[]).includes(value);
const isNullableString = (value: unknown): value is string | null =>
  value === null || isString(value);

function parseCharacter(value: unknown): BlobbyCharacter {
  const fields = record(value, "a character");
  switch (fields.kind) {
    case "cast":
      return { kind: "cast", id: field(fields, "id", isString) };
    case "agent":
      return {
        kind: "agent",
        agent_id: field(fields, "agent_id", isString),
        slug: field(fields, "slug", isString),
        name: field(fields, "name", isString),
        color_slot: field(fields, "color_slot", isSlot),
      };
    case "custom":
      return {
        kind: "custom",
        seed: field(fields, "seed", isString),
        color_slot: field(fields, "color_slot", isSlot),
      };
    default:
      throw new ShellError("malformed", "character");
  }
}

function parsePosition(value: unknown): BlobbySettings["position"] {
  if (value === null) return null;
  const fields = record(value, "a position");
  return { x: field(fields, "x", isNumber), y: field(fields, "y", isNumber) };
}

export function parseBlobbySettings(value: unknown): BlobbySettings {
  const fields = record(value, "blobby's settings");
  return {
    enabled: field(fields, "enabled", isBoolean),
    character: parseCharacter(fields.character),
    chatter: field(fields, "chatter", isChatter),
    activity: field(fields, "activity", isBoolean),
    roams: field(fields, "roams", isBoolean),
    // A shell from before blobby could be resized sends none: its natural size.
    size: fields.size === undefined ? 1 : field(fields, "size", isNumber),
    position: parsePosition(fields.position ?? null),
  };
}

function parseBinding(value: unknown): ShortcutBinding {
  const fields = record(value, "a shortcut");
  return {
    action: field(fields, "action", isAction),
    accelerator: field(fields, "accelerator", isNullableString),
    problem: field(fields, "problem", isNullableString),
  };
}

/** The shell's pinned agents; none from a shell older than pinning. */
function parsePinned(value: unknown): PinnedAgent[] {
  if (value === undefined) return [];
  if (!Array.isArray(value)) throw new ShellError("malformed", "the pinned agents");
  return value.map((item: unknown) => {
    const agent = record(item, "a pinned agent");
    return { id: field(agent, "id", isString), name: field(agent, "name", isString) };
  });
}

export function parseDesktopState(value: unknown): DesktopState {
  const fields = record(value, "its state");
  const appearance = record(fields.appearance, "an appearance");
  const window = record(fields.window, "window preferences");
  if (!Array.isArray(fields.shortcuts)) throw new ShellError("malformed", "shortcuts");
  return {
    ...(fields.connection_revision === undefined
      ? {}
      : { connection_revision: field(fields, "connection_revision", isString) }),
    appearance: {
      look: field(appearance, "look", isLook),
      mode: field(appearance, "mode", isMode),
    },
    blobby: parseBlobbySettings(fields.blobby),
    pinned: parsePinned(fields.pinned),
    // An action this console does not know - a newer shell's - is left out
    // rather than failing the whole page.
    shortcuts: fields.shortcuts
      .filter((binding: unknown) => isAction(record(binding, "a shortcut").action))
      .map(parseBinding),
    window: {
      keep_running: field(window, "keep_running", isBoolean),
      badge: field(window, "badge", isBoolean),
      launch_at_login: field(window, "launch_at_login", isBoolean),
    },
  };
}

export function parseApprovalDecision(value: unknown): ApprovalDecision {
  const fields = record(value, "a decision");
  return {
    approval_id: field(fields, "approval_id", isString),
    approved: field(fields, "approved", isBoolean),
  };
}

export async function getDesktopState(): Promise<DesktopState> {
  return parseDesktopState(await invokeShell("desktop_state"));
}

export async function setAppearance(appearance: Appearance): Promise<void> {
  await invokeShell("set_appearance", { appearance });
}

export async function setBlobby(blobby: BlobbySettings): Promise<void> {
  await invokeShell("set_blobby", { blobby });
}

/** Rebind a shortcut, or switch it off with `null`. Resolves to what is now bound. */
export async function setShortcut(
  action: ShortcutAction,
  accelerator: string | null,
): Promise<string | null> {
  const bound = await invokeShell("set_shortcut", { action, accelerator });
  if (!isNullableString(bound)) throw new ShellError("malformed", "binding");
  return bound;
}

export async function setWindowPreferences(preferences: WindowPreferences): Promise<void> {
  await invokeShell("set_window_preferences", { preferences });
}

export async function notify(notice: Notice): Promise<void> {
  await invokeShell("notify", { notice });
}

export async function setBadge(count: number): Promise<void> {
  await invokeShell("set_badge", { count: Math.max(0, Math.floor(count)) });
}

/** Pin an agent to "New Chat With", or rename it there. Resolves to the list as it now stands. */
export async function pinAgent(agent: PinnedAgent): Promise<PinnedAgent[]> {
  return parsePinned(await invokeShell("pin_agent", { agent }));
}

export async function unpinAgent(id: string): Promise<PinnedAgent[]> {
  return parsePinned(await invokeShell("unpin_agent", { id }));
}

/** Open an MCP provider's consent page in the person's own browser. */
export async function openConsent(url: string): Promise<void> {
  await invokeShell("open_consent", { url });
}

export async function openInConsole(path: string): Promise<void> {
  await invokeShell("open_in_console", { path });
}

export async function openChat(): Promise<void> {
  await invokeShell("open_chat");
}

export async function showConsole(): Promise<void> {
  await invokeShell("show_console");
}

/** Open the shell's own server picker; only its local form may choose an address. */
export async function changeServer(): Promise<void> {
  await invokeShell("change_server");
}

export async function saveBlobbyPosition(x: number, y: number): Promise<void> {
  await invokeShell("save_blobby_position", { x, y });
}

export async function resizeBlobby(size: number): Promise<void> {
  await invokeShell("resize_blobby", {
    size: Math.min(BLOBBY_SIZE.max, Math.max(BLOBBY_SIZE.min, size)),
  });
}

export async function showBlobbyMenu(): Promise<void> {
  await invokeShell("blobby_menu");
}

export async function resizeQuickAsk(height: number): Promise<void> {
  await invokeShell("resize_quick_ask", { height });
}

/** The desktop welcome is through; from now on the app opens on the console itself. */
export async function finishOnboarding(): Promise<void> {
  await invokeShell("finish_onboarding");
}

export async function hideQuickAsk(): Promise<void> {
  await invokeShell("hide_quick_ask");
}

/** This computer's own connection to the server, as the shell reports it (#2305). */
export interface DeviceStatus {
  identity?: DeviceIdentity | null;
  /** The app holds a session of its own for this server. */
  linked: boolean;
  /** Its socket is open right now: the person's runs can reach this computer. */
  connected: boolean;
}

/** What the shell emits whenever the connection opens, drops or is unlinked. */
export const DEVICE_STATUS_EVENT = "device-status";

export function parseDeviceStatus(value: unknown): DeviceStatus {
  const fields = record(value, "a device status");
  const identity = fields.identity == null ? null : deviceIdentitySchema.safeParse(fields.identity);
  if (identity !== null && !identity.success) throw new ShellError("malformed", "device identity");
  return {
    ...(identity === null ? {} : { identity: identity.data }),
    linked: field(fields, "linked", isBoolean),
    connected: field(fields, "connected", isBoolean),
  };
}

export async function getDeviceStatus(): Promise<DeviceStatus> {
  return parseDeviceStatus(await invokeShell("device_status"));
}

/** Link this computer with a pairing code; the shell asks the person to confirm. */
export async function linkDevice(code: string): Promise<DeviceStatus> {
  return parseDeviceStatus(await invokeShell("device_link", { code }));
}

export async function unlinkDevice(): Promise<DeviceStatus> {
  return parseDeviceStatus(await invokeShell("device_unlink"));
}

/** How far a run may reach in a folder on this computer, server-side names. */
export type LocalMode = "read_only" | "workspace_write" | "full_access";

const LOCAL_MODES: readonly LocalMode[] = ["read_only", "workspace_write", "full_access"];
const isLocalMode = (value: unknown): value is LocalMode =>
  LOCAL_MODES.some((mode) => mode === value);

/** Where a run works on the person's own computer: a granted folder and a mode within it. */
/** Where skills live on a computer, in the order that settles a name clash. */
export type SkillSource = "agents" | "claude" | "codex";
export const SKILL_SOURCES: readonly SkillSource[] = ["agents", "claude", "codex"];

export interface LocalTarget {
  device_id?: string;
  routine_grant?: string;
  operations?: { read: boolean; write: boolean; execute: boolean };
  folder: string;
  /** The skill folders a chat reads in place; empty or absent uses none. */
  skills?: SkillSource[];
  mode: LocalMode;
  computer_grant?: string;
  /** Native consent owner; absent on older desktop apps. Never inferred from the request. */
  computer_grant_agent?: string;
  browser?: boolean;
  computer?: boolean;
  coding_agent?: "claude_code" | "codex";
  coding_model?: string | null;
  coding_effort?: string | null;
  conversation_runtime?: {
    harness: "codex" | "claude_code" | "external";
    session_epoch: string;
    access: "read_only" | "edit";
    model_id?: string | null;
    /** The Desktop ACP registration an external runtime launches; builtin harnesses have none. */
    registration_id?: string | null;
    /** A vault Gemini key for an Antigravity key registration; empty uses Desktop's own key. */
    secret_id?: string | null;
  } | null;
  model_service?: string | null;
  mcp_services?: string[];
}

/** A folder the person allowed their agents to work in, and the most they may do there. */
export interface LocalGrant {
  path: string;
  mode: LocalMode;
  /** The person said the folder's AGENTS.md and CLAUDE.md are their own; absent means not. */
  own_instructions?: true;
}

/** The granted folders, and the modes this computer's sandbox can offer for a new one. */
export interface LocalState {
  grants: LocalGrant[];
  modes: LocalMode[];
  computer_grants?: string[];
}

function parseLocalGrant(value: unknown): LocalGrant {
  const fields = record(value, "a folder grant");
  return {
    path: field(fields, "path", isString),
    mode: field(fields, "mode", isLocalMode),
    ...(fields.own_instructions === true ? { own_instructions: true } : {}),
  };
}

export function parseLocalState(value: unknown): LocalState {
  const fields = record(value, "the granted folders");
  if (!Array.isArray(fields.grants) || !Array.isArray(fields.modes))
    throw new ShellError("malformed", "the granted folders");
  const grants = fields.grants;
  const modes = fields.modes;
  return {
    grants: grants.map(parseLocalGrant),
    modes: modes.filter(isLocalMode),
    ...(Array.isArray(fields.computer_grants) && fields.computer_grants.every(isString)
      ? { computer_grants: fields.computer_grants }
      : {}),
  };
}

export async function getLocalState(): Promise<LocalState> {
  return parseLocalState(await invokeShell("local_grants"));
}

/** The native folder picker; null when the person closed it without choosing. */
export async function pickLocalFolder(mode: LocalMode): Promise<LocalGrant | null> {
  const picked = await invokeShell("local_pick_folder", { mode });
  return picked === null ? null : parseLocalGrant(picked);
}

/**
 * Ask the person, natively, to let agents use the whole computer.
 *
 * With an agent, the consent holds for that agent in every conversation, so the
 * person is asked once per agent; without one it belongs to this conversation.
 */
export async function allowWholeComputer(
  conversationId: string | null,
  agent?: { id: string; name: string },
): Promise<LocalTarget | null> {
  const result = await invokeShell("local_allow_computer", {
    conversationId,
    agentId: agent?.id ?? null,
    agentName: agent?.name ?? null,
  });
  if (result === null) return null;
  const grant = record(result, "whole-computer consent");
  return {
    folder: field(grant, "path", isString),
    mode: "full_access",
    computer_grant: field(grant, "id", isString),
    ...(typeof grant.agent_id === "string" ? { computer_grant_agent: grant.agent_id } : {}),
  };
}

export async function revokeWholeComputer(id: string): Promise<void> {
  await invokeShell("local_revoke_computer", { id });
}

/** Say whether a granted folder's instruction files are the person's own. */
export async function setLocalOwnInstructions(path: string, own: boolean): Promise<LocalState> {
  return parseLocalState(await invokeShell("local_set_own_instructions", { path, own }));
}

export async function revokeLocalFolder(path: string): Promise<LocalState> {
  return parseLocalState(await invokeShell("local_revoke", { path }));
}

/** A file or folder in a granted folder, as the app lists it for the chat's file panel. */
export interface LocalFile {
  path: string;
  size: number | null;
  is_dir: boolean;
  /** Seconds since the epoch. */
  modified: number | null;
}

const isNumberOrNull = (value: unknown): value is number | null =>
  value === null || typeof value === "number";

function parseLocalFile(value: unknown): LocalFile {
  const fields = record(value, "a local file");
  return {
    path: field(fields, "path", isString),
    size: field(fields, "size", isNumberOrNull),
    is_dir: field(fields, "is_dir", isBoolean),
    modified: field(fields, "modified", isNumberOrNull),
  };
}

/** What is in a folder the person granted, newest first; refused for any other. */
export async function listLocalFiles(root: string): Promise<LocalFile[]> {
  const answer = await invokeShell("local_files", { root });
  if (!Array.isArray(answer)) throw new ShellError("malformed", "a folder's files");
  return answer.map(parseLocalFile);
}

/** One file in a granted folder, as bytes. */
export async function readLocalFile(root: string, path: string): Promise<Uint8Array<ArrayBuffer>> {
  const answer = await invokeShell("local_file", { root, path });
  if (typeof answer !== "string") throw new ShellError("malformed", "a file");
  return Uint8Array.from(atob(answer), (char) => char.charCodeAt(0));
}

export interface LocalService {
  id: string;
  name: string;
  kind: "model" | "mcp";
  endpoint: string;
  model: string | null;
}

function parseLocalService(value: unknown): LocalService {
  const fields = record(value, "a local service");
  const kind = fields.kind;
  if (kind !== "model" && kind !== "mcp") throw new ShellError("malformed", "a service kind");
  return {
    id: field(fields, "id", isString),
    name: field(fields, "name", isString),
    kind,
    endpoint: field(fields, "endpoint", isString),
    model: field(
      fields,
      "model",
      (value): value is string | null => value === null || isString(value),
    ),
  };
}

function parseLocalServices(value: unknown): LocalService[] {
  if (!Array.isArray(value)) throw new ShellError("malformed", "local services");
  return value.map(parseLocalService);
}

export async function getLocalServices(): Promise<LocalService[]> {
  return parseLocalServices(await invokeShell("local_services"));
}

export async function saveLocalService(service: LocalService): Promise<LocalService[]> {
  return parseLocalServices(await invokeShell("local_save_service", { service }));
}

export async function removeLocalService(id: string): Promise<LocalService[]> {
  return parseLocalServices(await invokeShell("local_remove_service", { id }));
}

/** A coding agent installed on this computer, as the app found it (#2576). */
export interface LocalAgent {
  id: "claude_code" | "codex";
  name: string;
  installed: boolean;
  path: string | null;
  version: string | null;
  /** `null` when the agent is missing or its answer was not understood. */
  signed_in: boolean | null;
}

const isStringOrNull = (value: unknown): value is string | null =>
  value === null || isString(value);
const isBooleanOrNull = (value: unknown): value is boolean | null =>
  value === null || isBoolean(value);

function parseLocalAgent(value: unknown): LocalAgent {
  const fields = record(value, "a local agent");
  const id = fields.id;
  if (id !== "claude_code" && id !== "codex") throw new ShellError("malformed", "an agent id");
  return {
    id,
    name: field(fields, "name", isString),
    installed: field(fields, "installed", isBoolean),
    path: field(fields, "path", isStringOrNull),
    version: field(fields, "version", isStringOrNull),
    signed_in: field(fields, "signed_in", isBooleanOrNull),
  };
}

/** The agent returned by a sign-out, or every agent from a status check. */
export function parseLocalAgents(value: unknown): LocalAgent[] {
  if (!Array.isArray(value)) throw new ShellError("malformed", "local agents");
  return value.map(parseLocalAgent);
}

export async function getLocalAgents(): Promise<LocalAgent[]> {
  return parseLocalAgents(await invokeShell("local_agents"));
}

export interface CodingChoice {
  value: string;
  name: string;
}

export interface CodingModelChoice extends CodingChoice {
  efforts: CodingChoice[];
}

export interface LocalCodingOptions {
  models: CodingModelChoice[];
  current_model: string | null;
  current_effort: string | null;
}

function parseCodingChoice(value: unknown): CodingChoice {
  const fields = record(value, "a coding agent setting");
  return { value: field(fields, "value", isString), name: field(fields, "name", isString) };
}

export function parseLocalCodingOptions(value: unknown): LocalCodingOptions {
  const fields = record(value, "coding agent settings");
  const models = fields.models;
  if (!Array.isArray(models) || models.length === 0 || models.length > 128)
    throw new ShellError("malformed", "coding model choices");
  return {
    current_model: field(fields, "current_model", isStringOrNull),
    current_effort: field(fields, "current_effort", isStringOrNull),
    models: models.map((model: unknown) => {
      const entry = record(model, "a coding model");
      if (!Array.isArray(entry.efforts) || entry.efforts.length > 16)
        throw new ShellError("malformed", "coding reasoning choices");
      return { ...parseCodingChoice(model), efforts: entry.efforts.map(parseCodingChoice) };
    }),
  };
}

export async function getLocalCodingOptions(id: LocalAgent["id"]): Promise<LocalCodingOptions> {
  return parseLocalCodingOptions(await invokeShell("local_agent_options", { id }));
}

/** A registered ACP agent's models under its own sign-in, read without a model turn. */
export async function getExternalAgentOptions(id: string): Promise<LocalCodingOptions> {
  return parseLocalCodingOptions(await invokeShell("external_agent_options", { id }));
}

/** The agent opens browser OAuth; credentials stay with its native process. */
export async function signInLocalAgent(id: LocalAgent["id"]): Promise<void> {
  await invokeShell("local_agent_sign_in", { id });
}

export async function prepareLocalAgent(id: LocalAgent["id"]): Promise<LocalAgent> {
  return parseLocalAgent(await invokeShell("local_agent_prepare", { id }));
}

export async function signOutLocalAgent(id: LocalAgent["id"]): Promise<LocalAgent> {
  return parseLocalAgent(await invokeShell("local_agent_sign_out", { id }));
}

/** A skill found on this computer, as the app lists it (#2576). */
export interface LocalSkill {
  /** Local display identity: aliases share this without disclosing a home path. */
  shared_id?: string;
  name: string;
  description: string;
  source: SkillSource;
  /** The source whose skill of the same name this one lost to, if it lost. */
  shadowed_by: SkillSource | null;
}

const isSkillSource = (value: unknown): value is SkillSource =>
  value === "agents" || value === "claude" || value === "codex";
const isSkillSourceOrNull = (value: unknown): value is SkillSource | null =>
  value === null || isSkillSource(value);

function parseLocalSkill(value: unknown): LocalSkill {
  const fields = record(value, "a local skill");
  return {
    ...(fields.shared_id === undefined ? {} : { shared_id: field(fields, "shared_id", isString) }),
    name: field(fields, "name", isString),
    description: field(fields, "description", isString),
    source: field(fields, "source", isSkillSource),
    shadowed_by: field(fields, "shadowed_by", isSkillSourceOrNull),
  };
}

/** The skills in these sources, read in place; nothing is copied. */
export async function getLocalSkills(sources: readonly SkillSource[]): Promise<LocalSkill[]> {
  const answer = await invokeShell("local_skills", { sources });
  if (!Array.isArray(answer)) throw new ShellError("malformed", "local skills");
  return answer.map(parseLocalSkill);
}

/** Native focus policy: a pinned panel stays above other applications. */
export async function quickAskPinned(): Promise<boolean> {
  const result = await invokeShell("quick_ask_pinned");
  if (typeof result !== "boolean") throw new ShellError("malformed", "quick_ask_pinned");
  return result;
}

export async function setQuickAskPinned(pinned: boolean): Promise<void> {
  await invokeShell("set_quick_ask_pinned", { pinned });
}

export async function setQuickAskPickerOpen(open: boolean): Promise<void> {
  await invokeShell("set_quick_ask_picker_open", { open });
}

/** An executable registered and confirmed by the owner of this Desktop connection. */
export interface ExternalAgent {
  provider:
    | "custom"
    | "antigravity"
    | "antigravity_api_key"
    | "cursor"
    | "cursor_api_key"
    | "cline"
    | "cline_api_key"
    | "qwen_subscription"
    | "hermes"
    | "muse"
    | "muse_api_key"
    | "pi"
    | "pi_inception"
    | "pi_deepseek"
    | "pi_openrouter"
    | "devin"
    | "kimi"
    | "grok"
    | "grok_api_key"
    | "mistral_vibe"
    | "opencode"
    | "opencode_go";
  id: string;
  name: string;
  program: string;
  args: string[];
  revision: string;
}
export type ExternalAgentInput = Omit<ExternalAgent, "revision">;
const isStrings = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every(isString);

export function parseExternalAgents(value: unknown): ExternalAgent[] {
  if (!Array.isArray(value)) throw new ShellError("malformed", "external agents");
  return value.map((item: unknown) => {
    const fields = record(item, "an external agent");
    const provider = fields.provider ?? "custom";
    if (
      provider !== "custom" &&
      provider !== "antigravity" &&
      provider !== "antigravity_api_key" &&
      provider !== "cursor" &&
      provider !== "cursor_api_key" &&
      provider !== "cline" &&
      provider !== "cline_api_key" &&
      provider !== "mistral_vibe" &&
      provider !== "grok" &&
      provider !== "grok_api_key" &&
      provider !== "kimi" &&
      provider !== "hermes" &&
      provider !== "muse" &&
      provider !== "muse_api_key" &&
      provider !== "pi" &&
      provider !== "pi_inception" &&
      provider !== "pi_deepseek" &&
      provider !== "pi_openrouter" &&
      provider !== "devin" &&
      provider !== "qwen_subscription" &&
      provider !== "opencode" &&
      provider !== "opencode_go"
    )
      throw new ShellError("malformed", "an ACP provider");
    return {
      provider,
      id: field(fields, "id", isString),
      name: field(fields, "name", isString),
      program: field(fields, "program", isString),
      args: field(fields, "args", isStrings),
      revision: field(fields, "revision", isString),
    };
  });
}
export async function getExternalAgents(): Promise<ExternalAgent[]> {
  return parseExternalAgents(await invokeShell("external_agents"));
}
export async function saveExternalAgent(
  registration: ExternalAgentInput,
): Promise<ExternalAgent[]> {
  return parseExternalAgents(await invokeShell("external_save_agent", { registration }));
}
export async function removeExternalAgent(id: string): Promise<ExternalAgent[]> {
  return parseExternalAgents(await invokeShell("external_remove_agent", { id }));
}

export type MuseCredentialState = "envKey" | "apiKey" | "accountLogin" | "loggedOut";
export interface MuseAccountStatus {
  state: MuseCredentialState;
  credentialRequired: boolean;
}
export interface MuseAccountProgress {
  requestId: string;
  verificationUrl: string;
  userCode: string;
}

export function parseMuseAccountStatus(value: unknown): MuseAccountStatus {
  // i18n-exempt: internal schema diagnostic; the UI renders a translated failure
  const fields = record(value, "Muse account status");
  const state = fields.state;
  if (state !== "envKey" && state !== "apiKey" && state !== "accountLogin" && state !== "loggedOut")
    // i18n-exempt: internal schema diagnostic; the UI renders a translated failure
    throw new ShellError("malformed", "Muse credential source");
  return { state, credentialRequired: field(fields, "credentialRequired", isBoolean) };
}

export function parseMuseAccountProgress(value: unknown): MuseAccountProgress {
  // i18n-exempt: internal schema diagnostic; the UI renders a translated failure
  const fields = record(value, "Muse account progress");
  const verificationUrl = field(fields, "verificationUrl", isString);
  const userCode = field(fields, "userCode", isString);
  const requestId = field(fields, "requestId", isString);
  const url = new URL(verificationUrl);
  if (
    url.protocol !== "https:" ||
    url.username ||
    url.password ||
    verificationUrl.length > 2048 ||
    !userCode.trim() ||
    userCode.length > 128 ||
    /\p{C}/u.test(userCode)
  )
    // i18n-exempt: internal schema diagnostic; the UI renders a translated failure
    throw new ShellError("malformed", "Muse device sign-in");
  return { requestId, verificationUrl: url.href, userCode };
}

export async function manageMuseAccount(
  id: string,
  requestId: string,
  action: "status" | "sign_in" | "sign_out",
): Promise<MuseAccountStatus> {
  return parseMuseAccountStatus(
    await invokeShell("external_muse_account", { id, requestId, action }),
  );
}

export async function cancelMuseAccount(requestId: string): Promise<void> {
  await invokeShell("external_cancel_muse_account", { requestId });
}

export type CliAccountAction = "status" | "sign_in" | "reconnect" | "sign_out";
export interface CliAccountStatus {
  state: "signed_in" | "signed_out" | "environment_key" | "unknown";
  signOutAvailable: boolean;
}
export function parseCliAccountStatus(value: unknown): CliAccountStatus {
  const fields = record(value, "a CLI account status");
  const state = fields.state;
  if (
    state !== "signed_in" &&
    state !== "signed_out" &&
    state !== "environment_key" &&
    state !== "unknown"
  )
    throw new ShellError("malformed", "a CLI credential state");
  return { state, signOutAvailable: field(fields, "signOutAvailable", isBoolean) };
}
export async function manageCliAccount(
  id: string,
  requestId: string,
  action: CliAccountAction,
): Promise<CliAccountStatus> {
  return parseCliAccountStatus(
    await invokeShell("external_cli_account", { id, requestId, action }),
  );
}
