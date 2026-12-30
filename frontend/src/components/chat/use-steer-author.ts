"use client";

import { useTranslations } from "next-intl";

import { accountName, namedAccount } from "@/lib/channel-account";
import { useAuthStore } from "@/stores/auth-store";
import type { SteerSender } from "@/types";

/** Whose words an addition to a running turn is, and whether they are the reader's own. */
export function useSteerAuthor(by: SteerSender | undefined) {
  const t = useTranslations("chat.rail");
  const tActivity = useTranslations("pages.runs");
  const me = useAuthStore((state) => state.user?.id);
  const sender = by?.sender ?? null;
  const account = namedAccount({ sender: sender ?? undefined, account: by?.account }, me);
  const own = sender ? sender.user_id === me : by?.account !== undefined && account === null;
  const name = own
    ? t("you")
    : (sender?.name ??
      accountName(account, tActivity) ??
      t(by?.sender_gone ? "formerMember" : "someone"));
  return {
    own,
    sender,
    name,
    /** Set where the name is what a chat account calls itself, which nobody has checked. */
    unverified: account === null ? null : tActivity("unverifiedSender"),
  };
}
