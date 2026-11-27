/** An API key, a connected application, a linked chat account or a routine's signing secret. */
export type CredentialKind = "api_key" | "connected_app" | "chat_account" | "routine_secret";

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
}
