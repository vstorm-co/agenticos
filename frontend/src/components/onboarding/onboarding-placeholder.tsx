"use client";

import { useSearchParams } from "next/navigation";

import { AuthGuard } from "@/components/layout/auth-guard";
import { OrganizationMfaGate } from "@/components/layout/mfa-policy-gate";
import { ActiveOrgGuard } from "@/components/layout/active-org-guard";
import { AccountAppearance } from "@/components/layout/account-appearance";
import { AccountLocale } from "@/components/layout/account-locale";
import { StartExperience } from "./start-experience";
import { StartEntry } from "./start-entry";
import { StartQuickSkeleton } from "./start-quick-skeleton";

/** Kept as the route boundary for historical /onboarding links. */
export function OnboardingPlaceholder() {
  return (
    // Every first run is a conversation, so the session check already draws one.
    <AuthGuard pending={<PendingConversation />}>
      <ActiveOrgGuard />
      <AccountLocale />
      <AccountAppearance />
      <main className="bg-background text-foreground min-h-[calc(var(--app-height,100dvh)-var(--shell-inset-top,0px))]">
        <OrganizationMfaGate>
          <StartExperience>
            <StartEntry />
          </StartExperience>
        </OrganizationMfaGate>
      </main>
    </AuthGuard>
  );
}

/** The conversation the address resumes, drawn before anybody is known. */
function PendingConversation() {
  const member = useSearchParams().get("start-step")?.startsWith("member.") === true;
  return <StartQuickSkeleton conversation={member ? "member" : "quick"} />;
}
