"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { ExternalLink, PanelRightClose, PanelRightOpen } from "lucide-react";
import { useTranslations } from "next-intl";

import { AppIcon } from "@/components/icons/product-icons";
import { ArtifactThumbnail } from "@/components/artifacts/artifact-thumbnail";
import { useShell } from "@/hooks/use-shell";
import { isMobileShell } from "@/lib/desktop/shell";
import { appLinkFromChat } from "@/lib/app-return";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { ToolCall } from "@/types";
import { ChatAppPreview, useAppPreview } from "../chat-app-preview";
import { appsOfTurn, type ChatApp } from "../chat-apps";
import { useChatWorkspace } from "../chat-workspace-context";

export { parsePublishedArtifact } from "@/lib/published-artifact";

export function publishedApps(toolCalls: ToolCall[]) {
  return appsOfTurn(toolCalls).flatMap((app) => (app.published ? [app.published] : []));
}

/** The preview button's hit area spans the card. The link sits above it
 * so opening the full App never changes the workspace behind it. */
export function ChatAppCard({ app, returnTo }: { app: ChatApp; returnTo?: string }) {
  const t = useTranslations("chat");
  const phone = isMobileShell(useShell());
  const pathname = usePathname();
  const search = useSearchParams();
  const origin = returnTo ?? `${pathname}?${search.toString()}`;
  const host = useChatWorkspace();
  const { published: data } = app;
  const { content, title, format } = useAppPreview(app);
  const label = title || t("workspace.livePreview");
  const version = data
    ? t(data.unchanged ? "tools.artifactUnchanged" : "tools.artifactVersion", {
        version: data.version,
      })
    : t(app.call.status === "pending" ? "workspace.writing" : "workspace.publishing");
  const expanded = host?.activePanel === "apps" && host.selectedApp?.id === app.id;
  const toggle = host?.shared && host.apps.some((item) => item.id === app.id);
  const caption = (
    <>
      <span className="flex items-center gap-1.5">
        <AppIcon className="text-muted-foreground size-4 shrink-0" aria-hidden />
        {title || data ? (
          <span className="motion-safe:animate-in motion-safe:fade-in truncate text-sm font-medium">
            {label}
          </span>
        ) : (
          <span
            aria-hidden
            className="skeleton-sheen bg-foreground/10 pointer-events-none relative my-1 h-3 w-3/5 overflow-hidden rounded-full"
          />
        )}
        {toggle && (
          <span className="text-muted-foreground ms-auto shrink-0" aria-hidden>
            {expanded ? (
              <PanelRightClose className="size-4" />
            ) : (
              <PanelRightOpen className="size-4" />
            )}
          </span>
        )}
      </span>
      <span className="text-muted-foreground mt-0.5 block truncate text-xs">{version}</span>
    </>
  );
  return (
    <section
      aria-label={label}
      className={cn(
        "bg-card relative isolate my-1 flex w-full max-w-xl items-stretch overflow-hidden rounded-xl border transition-colors motion-reduce:transition-none max-md:rounded-2xl",
        expanded ? "border-foreground/30" : "border-foreground/10",
        !data &&
          "motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-1 motion-safe:duration-200",
      )}
    >
      <div
        aria-hidden
        inert
        className="bg-muted pointer-events-none relative h-28 w-44 shrink-0 overflow-hidden border-r max-md:w-1/3"
      >
        {data ? (
          <ArtifactThumbnail
            artifactId={data.artifactId}
            versionId={data.versionId}
            title={label}
          />
        ) : (
          <div className="absolute top-0 left-0 h-[300%] w-[300%] origin-top-left scale-[0.333333]">
            <ChatAppPreview published={null} content={content} format={format} />
          </div>
        )}
      </div>
      <div className="flex min-w-0 flex-1 flex-col justify-between gap-2 p-3 max-md:gap-1 max-md:p-2">
        {toggle ? (
          <button
            type="button"
            className="hover:after:bg-foreground/5 focus-visible:after:ring-ring min-w-0 cursor-pointer text-start outline-none after:absolute after:inset-0 after:rounded-xl after:transition-colors focus-visible:after:ring-2 focus-visible:after:ring-inset motion-reduce:after:transition-none"
            aria-label={`${t("answerMedia.preview")} · ${label} · ${version}`}
            aria-expanded={expanded}
            aria-controls={expanded ? `${host.id}-panel-apps` : undefined}
            onClick={(event) =>
              expanded ? host.close() : host.showApp(app.id, event.currentTarget)
            }
          >
            {caption}
          </button>
        ) : (
          <span className="min-w-0">{caption}</span>
        )}
        {data ? (
          <span>
            <Link
              href={appLinkFromChat(
                `${ROUTES.ARTIFACT_DETAIL(data.artifactId)}?version=${encodeURIComponent(data.versionId)}`,
                origin,
              )}
              target={phone ? undefined : "_blank"}
              rel="noopener noreferrer"
              className={cn(
                "bg-foreground text-background hover:bg-foreground/90 focus-visible:ring-ring motion-safe:animate-in motion-safe:fade-in inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-3 text-sm font-medium outline-none focus-visible:ring-2 max-md:min-h-11 max-md:rounded-full",
                toggle ? "relative z-10" : "max-md:after:absolute max-md:after:inset-0",
              )}
            >
              {t("openApp")}
              {!phone && <ExternalLink className="size-3.5" aria-hidden />}
            </Link>
          </span>
        ) : (
          <span
            aria-hidden
            className="skeleton-sheen bg-foreground/5 pointer-events-none relative h-8 w-28 max-w-full overflow-hidden rounded-lg max-md:h-11 max-md:rounded-full"
          />
        )}
      </div>
    </section>
  );
}
