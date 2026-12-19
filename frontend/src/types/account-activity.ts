/** What happens to an account rather than in an organization; the backend's `ACCOUNT_ACTIONS`. */
export type AccountAction =
  | "session.signed_in"
  | "session.revoked"
  | "session.revoked_all"
  | "session.refresh_token_reused"
  | "session.pairing_code_issued"
  | "session.device_paired"
  | "user.password_changed"
  | "user.password_reset"
  | "user.email_change_requested"
  | "user.email_change_cancelled"
  | "user.email_changed"
  | "user.email_verified"
  | "user.credentials_revoked"
  | "channel.account_linked"
  | "channel.account_unlinked"
  | "mcp_connection.created"
  | "mcp_connection.updated"
  | "mcp_connection.deleted";

/** One thing that happened to an account: a sign-in, a password change, a revocation. */
export interface AccountActivity {
  id: string;
  user_id: string;
  user_email: string;
  action: AccountAction;
  /** The sign-in method, how the address was confirmed, or the chat platform. */
  method: string | null;
  /** An administrator did it while acting as the person. */
  by_administrator: boolean;
  /** Where a sign-in came from; only in the person's own list. */
  ip_address: string | null;
  created_at: string;
}

export interface AccountActivityList {
  items: AccountActivity[];
  total: number;
}
