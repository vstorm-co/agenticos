/**
 * API client for the places this organization's sandboxes run.
 *
 * The same shape as the organization's MCP servers and its model profiles, for
 * the same reason: an agent names one by id, so changing where sandboxes run is
 * one edit here rather than a republish of every agent.
 *
 * No function in this file sends or receives a credential. `secret_id` points at
 * a vault entry; the token behind it authorises opening a session, and a session
 * runs commands on the host holding the Docker socket - so it never leaves the
 * backend. The policy call is proxied through our own API for exactly that
 * reason: reaching the sandbox service needs the token, and a browser must not
 * have it.
 */

import { apiClient } from "./api-client";

/** What a sandbox connection points at. */
export type SandboxConnectionKind = "docker" | "daytona" | "e2b" | "opensandbox" | "boxd";

export interface SandboxConnectionRecord {
  id: string;
  name: string;
  kind: SandboxConnectionKind;
  /** Where a `docker` service answers. Null for Daytona, which has its own. */
  base_url: string | null;
  /** The vault entry holding the token. An id - never the value. */
  secret_id: string | null;
  default_runtime: string | null;
  /** New OpenSandbox workspaces require the Kubernetes gateway when enabled. */
  secure_access?: boolean;
  /** Which connection an agent naming none resolves to. One per organization. */
  is_default: boolean;
  is_active: boolean;
  created_at: string;
  updated_at: string | null;
}

interface SandboxConnectionList {
  items: SandboxConnectionRecord[];
  total: number;
}

export interface SandboxConnectionInput {
  name: string;
  kind: SandboxConnectionKind;
  base_url?: string | null;
  secret_id?: string | null;
  default_runtime?: string | null;
  secure_access?: boolean;
  is_default?: boolean;
}

export interface SandboxConnectionPatch {
  name?: string;
  kind?: SandboxConnectionKind;
  base_url?: string | null;
  secret_id?: string | null;
  default_runtime?: string | null;
  secure_access?: boolean;
  is_default?: boolean;
  is_active?: boolean;
}

/**
 * One runtime the service will accept, with the ceilings in force behind it.
 *
 * Read from the service on every call rather than stored: these are its own boot
 * configuration, so a copy would disagree the first time an operator restarted
 * it with a different limit. There is deliberately no endpoint to write them - a
 * browser that could reconfigure the process holding the Docker socket would own
 * the host.
 */
export interface SandboxRuntime {
  alias: string;
  image: string | null;
  description: string;
  builds: boolean;
  mem_limit: string | null;
  cpus: number | null;
  network_mode: string | null;
}

export interface SandboxPolicy {
  kind: string;
  runtimes: SandboxRuntime[];
  default_runtime: string | null;
  max_sessions: number | null;
  max_open_sessions: number | null;
  max_sessions_per_tenant: number | null;
  idle_timeout: number | null;
  max_read_bytes?: number | null;
  workspace_root: string | null;
  persist_containers: boolean | null;
  interactive_environments?: boolean;
  persist_browser_profiles?: boolean;
  persist_desktop_home?: boolean;
}

/**
 * One sandbox open on a connection.
 *
 * `tenant` is deliberately absent: the backend drops every session belonging to
 * another organization before answering, so a field here would be a second place
 * for that to be believed. The attribution fields come from `agent_workspaces`
 * and are absent for a run-scoped sandbox, which has no row by design.
 */
export interface SandboxSession {
  session_id: string;
  runtime: string;
  alive: boolean;
  state: string;
  created_at: number;
  last_activity: number;
  idle_seconds: number;
  usage: {
    memory_bytes?: number | null;
    memory_limit_bytes?: number | null;
    cpu_percent?: number | null;
    pids?: number | null;
  } | null;
  agent_id: string | null;
  conversation_id: string | null;
  /**
   * Whether that conversation is the reader's own.
   *
   * The chat page lists its owner's threads, so a link to anybody else's lands on
   * an empty sidebar dressed as the conversation - and this listing is
   * organization-wide, so most rows are somebody else's.
   */
  conversation_is_callers: boolean;
  scope: string | null;
}

export interface SandboxSessionList {
  sessions: SandboxSession[];
  limit: number | null;
  open_limit: number | null;
  tenant_limit: number | null;
}

/** One operation against a sandbox. Never file contents, never command output. */
export interface SandboxEvent {
  seq: number;
  at: number;
  op: string;
  target: string;
  ok: boolean;
  detail: string;
  duration_ms: number;
}

export interface SandboxEventList {
  events: SandboxEvent[];
  latest_seq: number;
}

/**
 * One runtime this deployment ships.
 *
 * The catalog, not the allowlist: every `sandboxd` is built from these, so a form
 * can offer them with no address and no credential. Whether a particular service
 * permits one is a separate question only that service answers, and
 * `probeSandboxService` is what asks it.
 */
export interface SandboxRuntimeOption {
  alias: string;
  description: string;
  /** What it runs, or the base image a built runtime starts from. */
  image: string | null;
  /** Whether the first session builds an image - slower once, cached after. */
  builds: boolean;
}

/**
 * Whether this deployment is already running a sandbox service of its own.
 *
 * Asked of the backend rather than guessed here: the address is a row, not a
 * setting, so the only honest answer comes from something that can actually reach
 * it. `token_available` is a boolean and never the token - a form that received
 * one would have had it in a browser.
 */
export interface SandboxLocalService {
  url: string | null;
  token_available: boolean;
  registered_connection_id: string | null;
}

/** The vault entry now holding this deployment's own service token. */
export interface SandboxLocalCredential {
  secret_id: string;
  name: string;
  hint: string;
}

const ROOT = "/sandbox-connections";

export async function listSandboxConnections(): Promise<SandboxConnectionRecord[]> {
  const data = await apiClient.get<SandboxConnectionList>(ROOT);
  return data.items;
}

export async function createSandboxConnection(
  input: SandboxConnectionInput,
): Promise<SandboxConnectionRecord> {
  return apiClient.post<SandboxConnectionRecord>(ROOT, input);
}

export async function updateSandboxConnection(
  id: string,
  patch: SandboxConnectionPatch,
): Promise<SandboxConnectionRecord> {
  return apiClient.patch<SandboxConnectionRecord>(`${ROOT}/${id}`, patch);
}

/**
 * `forgetPendingDestroys` says the sandboxes the platform could not remove were
 * deleted on the provider by hand: their records go with the connection (#2250).
 */
export async function deleteSandboxConnection(
  id: string,
  { forgetPendingDestroys = false }: { forgetPendingDestroys?: boolean } = {},
): Promise<void> {
  await apiClient.delete(`${ROOT}/${id}`, {
    params: forgetPendingDestroys ? { forget_pending_destroys: "true" } : undefined,
  });
}

/** What this deployment ships. Static — nothing is contacted to answer it. */
export async function listSandboxRuntimes(): Promise<SandboxRuntimeOption[]> {
  const data = await apiClient.get<{ items: SandboxRuntimeOption[]; total: number }>(
    `${ROOT}/runtimes`,
  );
  return data.items;
}

/** What this deployment can already see. Never throws for "nothing there". */
export async function readLocalSandboxService(): Promise<SandboxLocalService> {
  return apiClient.get<SandboxLocalService>(`${ROOT}/local`);
}

/**
 * Store this deployment's own service token in the vault and get its id.
 *
 * The value comes from the backend's own environment, which is the point: it was
 * generated by `make sandbox-token` into the file the service was started from, so
 * asking somebody to find and paste it was friction with nothing behind it.
 */
export async function storeLocalSandboxCredential(): Promise<SandboxLocalCredential> {
  return apiClient.post<SandboxLocalCredential>(`${ROOT}/local/credential`);
}

/**
 * Test an address and a key, and read what that service allows.
 *
 * The same answer as `readSandboxPolicy`, one step earlier - before a row exists
 * to name. It is what makes `Default runtime` a list of aliases the service will
 * accept rather than free text where a typo is refused at the first tool call.
 */
export interface OpenSandboxProbeOptions {
  kind: "opensandbox";
  image: string;
  secureAccess: boolean;
}

export async function probeSandboxService(
  baseUrl: string,
  secretId: string | null,
  options?: OpenSandboxProbeOptions,
): Promise<SandboxPolicy> {
  return apiClient.post<SandboxPolicy>(`${ROOT}/probe`, {
    base_url: baseUrl,
    secret_id: secretId,
    ...(options && {
      kind: options.kind,
      default_runtime: options.image,
      secure_access: options.secureAccess,
    }),
  });
}

/** What the service allows, asked of the service. Throws when it cannot answer. */
export async function readSandboxPolicy(id: string): Promise<SandboxPolicy> {
  return apiClient.get<SandboxPolicy>(`${ROOT}/${id}/policy`);
}

/**
 * The sandboxes this organization has open on one connection.
 *
 * `usage` costs the service a daemon round trip per sandbox, so it is opt-in
 * rather than something a listing pays for on load.
 */
export async function listSandboxSessions(id: string, usage = false): Promise<SandboxSessionList> {
  return apiClient.get<SandboxSessionList>(`${ROOT}/${id}/sessions?usage=${usage}`);
}

/**
 * One operation this platform recorded, from its own table.
 *
 * `agent_name` and `run_id` are the two facts the sandbox service's own log cannot
 * carry, and the two somebody auditing a sandbox actually asks for. Never a file's
 * contents and never a command's output - see the backend model's docstring.
 */
export interface SandboxOperation {
  id: string;
  at: string;
  op: string;
  target: string;
  ok: boolean;
  detail: string;
  duration_ms: number;
  session_key: string;
  agent_id: string | null;
  agent_name: string | null;
  run_id: string | null;
}

export interface SandboxOperationList {
  items: SandboxOperation[];
  /** How many match, which is what makes the pager honest. */
  total: number;
  /** The operations this log actually holds, for the filter. */
  operations: string[];
}

export interface SandboxOperationQuery {
  sessionKey?: string | null;
  op?: string | null;
  failedOnly?: boolean;
  query?: string;
  skip?: number;
  limit?: number;
}

/**
 * The durable record of what agents did in this organization's sandboxes.
 *
 * Read across sessions rather than under one connection: an operation is recorded
 * against the session an agent worked in, and a sandbox outlives the connection row
 * it was opened through (#1061).
 */
export async function readSandboxOperations(
  params: SandboxOperationQuery = {},
): Promise<SandboxOperationList> {
  const search = new URLSearchParams();
  if (params.sessionKey) search.set("session_key", params.sessionKey);
  if (params.op) search.set("op", params.op);
  if (params.failedOnly) search.set("failed_only", "true");
  if (params.query) search.set("query", params.query);
  search.set("skip", String(params.skip ?? 0));
  search.set("limit", String(params.limit ?? 50));
  return apiClient.get<SandboxOperationList>(`${ROOT}/operations?${search}`);
}

/** What has been done to one sandbox. `after` is the sequence already held. */
export async function readSandboxEvents(
  id: string,
  sessionId: string,
  after = 0,
): Promise<SandboxEventList> {
  return apiClient.get<SandboxEventList>(
    `${ROOT}/${id}/sessions/${sessionId}/events?after=${after}`,
  );
}
