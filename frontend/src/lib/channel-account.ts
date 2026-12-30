import type { ChannelAccount, ChatMessage } from "@/types";

/**
 * The chat account to name above a person's message, or null where there is a
 * better name: the member who is known to have written it, or the reader, whose
 * own linked account it is.
 */
export function namedAccount(
  message: Pick<ChatMessage, "sender" | "account">,
  meId: string | null | undefined,
): ChannelAccount | null {
  const { sender, account } = message;
  if (sender || !account) return null;
  return account.userId !== undefined && account.userId === meId ? null : account;
}

/** What to call that account; null for none. */
export function accountName(
  account: ChannelAccount | null,
  t: (key: "anonymousRequester") => string,
): string | null {
  return account && (account.name ?? t("anonymousRequester"));
}
