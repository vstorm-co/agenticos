import type { ReactNode } from "react";

import { AccountAppearance } from "@/components/layout/account-appearance";
import { AccountLocale } from "@/components/layout/account-locale";
import { ActiveOrgGuard } from "@/components/layout/active-org-guard";
import { AuthGuard } from "@/components/layout/auth-guard";

/**
 * An invitation is answered before the person is anywhere in the console, and
 * whoever accepts goes straight on to setup, which has no sidebar either. Inside
 * the console's shell the page flashed a sidebar with no organization in it,
 * then a full one, between the sign-up form and the setup conversation.
 *
 * The tenant guard stays, though it draws nothing: accepting switches the
 * organization, and only a guard already watching the previous one drops that
 * organization's cached agents, models and stores instead of showing them as
 * the new one's.
 */
export default function InvitationLayout({ children }: { children: ReactNode }) {
  return (
    <AuthGuard>
      <ActiveOrgGuard />
      <AccountLocale />
      <AccountAppearance />
      <main className="bg-background text-foreground min-h-app-view">{children}</main>
    </AuthGuard>
  );
}
