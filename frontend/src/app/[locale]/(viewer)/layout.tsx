import { DeploymentGate, DeploymentNotices } from "@/components/branding/deployment-gate";
import { UnsavedChangesGuard } from "@/components/layout/unsaved-changes-guard";
import { ActiveOrgGuard } from "@/components/layout/active-org-guard";
import { AuthGuard } from "@/components/layout/auth-guard";
import { OnScreenKeyboard } from "@/components/layout/on-screen-keyboard";
import { ImpersonationBanner } from "@/components/layout/impersonation-banner";
import { OnboardingTour } from "@/components/onboarding/onboarding-tour";

/**
 * A signed-in page that is the whole window, with none of the console around it.
 *
 * An artifact is a page somebody opens to read, the way they would open its
 * public link - so the sidebar, the tab bar and the page padding of
 * `(dashboard)` would only shrink it. What stays is what decides whether it may
 * be shown at all: the session, the active organization every request is scoped
 * to, the maintenance gate, and the strip saying this browser is acting as
 * somebody else, which must never be hidden by a page that fills the screen.
 * The walkthrough is mounted too, for the strip's "?" - never opened here on
 * its own, since the first-run tour starts only on the dashboard.
 */
export default function ViewerLayout({ children }: { children: React.ReactNode }) {
  return (
    <AuthGuard>
      <ActiveOrgGuard />
      <UnsavedChangesGuard />
      <OnboardingTour />
      <OnScreenKeyboard />
      <div data-drawer-viewport>
        <div
          data-phone-back-surface
          className="bg-background h-app-view relative top-[var(--app-top,0px)] flex flex-col pb-[max(0px,calc(var(--safe-bottom,0px)-var(--keyboard-lift,0px)))]"
        >
          {/* This layout replaces the sidebar, including its native controls row.
            Keep the traffic lights above the viewer's back button and title. */}
          <div aria-hidden className="macos-window-controls" data-tauri-drag-region />
          <ImpersonationBanner />
          <DeploymentNotices />
          <main id="main" tabIndex={-1} className="flex min-h-0 flex-1 flex-col">
            <DeploymentGate>{children}</DeploymentGate>
          </main>
        </div>
      </div>
    </AuthGuard>
  );
}
