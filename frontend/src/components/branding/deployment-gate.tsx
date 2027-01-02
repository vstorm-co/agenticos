"use client";

import type { ReactNode } from "react";
import { Wrench } from "lucide-react";
import { useTranslations } from "next-intl";

import { AnnouncementBanner } from "@/components/branding/announcement-banner";
import { useBranding } from "@/components/branding/branding-provider";
import noticeStyles from "./deployment-notice.module.css";
import { MaintenanceScreen } from "@/components/branding/maintenance-screen";
import { useAuth } from "@/hooks";
import { useBrandingNotice } from "@/hooks/use-branding-notice";
import { PAGE_CLEARANCE } from "@/lib/page-clearance";
import { cn } from "@/lib/utils";

/**
 * What a maintenance window does to the page under it.
 *
 * The window hides the product from everybody **except** the deployment's
 * administrator, who gets a strip instead (`DeploymentNotices`). They are the only person who can turn
 * it off, and a maintenance mode that also hides the switch is an outage. The API
 * agrees with that split on its own terms - the admin endpoints are on its allow-list
 * - so this is the same rule drawn rather than a second, looser one.
 *
 * **The verdict is polled, not the layout's.** `useBranding` is resolved once by
 * the root server layout and never changes for the life of the page, so a window
 * opened afterwards left every open tab on a dashboard whose every request had
 * begun answering 503, and closing one left a tab on the maintenance screen until
 * somebody reloaded it. The context is still the *first* answer - it is there
 * before any request - and the poll takes over the moment it has one.
 */
export function DeploymentGate({ children }: { children: ReactNode }) {
  const { maintenanceMode } = useBranding();
  const { user } = useAuth();
  const { data: notice } = useBrandingNotice(Boolean(user));
  const closed = notice?.maintenance_mode ?? maintenanceMode;

  if (closed && !user?.is_app_admin) {
    // The clearance is here rather than on the screen, and it is the gate's
    // because the gate is what knows this *is* the whole page. Every other page
    // gets it from `PageTransition`, which this branch returns instead of - so
    // a long custom maintenance message used to end under the mobile tab bar,
    // with nothing below it to scroll to (#1241). One token, so the safe-area
    // inset cannot be forgotten in one of the two places.
    //
    // And no `min-h-0`, for the same reason `PageTransition`'s unconstrained
    // branch has none: the floor is what lets this box grow with its content, so
    // the padding paints after the message rather than at a box the message
    // overflows. With it, a message taller than the viewport left `main` with a
    // `scrollHeight` of exactly its own height - measured 400px against 900px of
    // message, scrollTop stuck at 0 in Chromium 151 and WebKit 26.5, so the end
    // of it could not be reached at all.
    return (
      <div className={cn("flex flex-1 flex-col", PAGE_CLEARANCE)}>
        <MaintenanceScreen
          message={user ? notice?.maintenance_message : undefined}
          plannedEnd={user ? notice?.maintenance_planned_end_at : undefined}
        />
      </div>
    );
  }

  return <div className="flex min-h-0 flex-1 flex-col">{children}</div>;
}

/**
 * The administrator's announcement and, for the administrator, the strip saying
 * maintenance is on: one full-width bar across the top of the window, above the
 * navigation and the page alike, rather than a card inside the page's padding
 * that only the content column carried.
 *
 * The same polled answer as `DeploymentGate` (one query key, so one request and
 * one interval). Nothing while the window hides the product from this reader:
 * the maintenance screen says it all.
 */
export function DeploymentNotices() {
  const t = useTranslations("pages.maintenance");
  const { maintenanceMode } = useBranding();
  const { user } = useAuth();
  const { data: notice } = useBrandingNotice(Boolean(user));
  const closed = notice?.maintenance_mode ?? maintenanceMode;
  if (closed && !user?.is_app_admin) return null;

  return (
    <>
      {closed && (
        <div
          role="status"
          className={noticeStyles.notice}
          data-level="warning"
          data-shell-strip
          data-tauri-drag-region="deep"
        >
          <span className={noticeStyles.mark} aria-hidden>
            <Wrench className="size-4" />
          </span>
          <p className={noticeStyles.message}>{t("adminStrip")}</p>
        </div>
      )}
      <AnnouncementBanner notice={notice} />
    </>
  );
}
