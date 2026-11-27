/** Something that acts as the person without a session. */
export type CredentialKind =
  | "api_key"
  | "connected_app"
  | "chat_account"
  | "routine_secret"
  | "workflow_secret"
  | "event_source"
  | "source_subscription";

/** Something that acts as the signed-in person without a session. */
export interface ActingCredential {
  kind: CredentialKind;
  id: string;
  name: string;
  /** The key's prefix, the chat platform, or the routine's agent. */
  detail: string | null;
  /** Null for a chat account, which belongs to no organization. */
  organization_id: string | null;
  organization_name: string | null;
  created_at: string | null;
  last_used_at: string | null;
}

export interface ActingCredentialList {
  items: ActingCredential[];
  total: number;
}

export interface CredentialsRevoked {
  api_keys: number;
  connected_apps: number;
  chat_accounts: number;
  routine_secrets: number;
  workflow_secrets: number;
  event_sources: number;
  source_subscriptions: number;
}
