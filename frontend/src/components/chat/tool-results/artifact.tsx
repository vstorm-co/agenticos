"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { ExternalLink, PanelRightClose, PanelRightOpen } from "lucide-react";
import { useTranslations } from "next-intl";

import { AppIcon } from "@/components/icons/product-icons";
import { useShell } from "@/hooks/use-shell";
import { isMobileShell } from "@/lib/desktop/shell";
import { appLinkFromChat } from "@/lib/app-return";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { ToolCall } from "@/types";
import { useAppPreview } from "../chat-app-preview";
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
  const { title } = useAppPreview(app);
  const label = title || t("workspace.livePreview");
  const version = data
    ? t(data.unchanged ? "tools.artifactUnchanged" : "tools.artifactVersion", {
        version: data.version,
      })
    : t(app.call.status === "pending" ? "workspace.writing" : "workspace.publishing");
  const expanded = host?.activePanel === "apps" && host.selectedApp?.id === app.id;
  const toggle = host?.shared && host.apps.some((item) => item.id === app.id);
  const PanelIcon = expanded ? PanelRightClose : PanelRightOpen;
  const caption = (
    <>
      <span className="text-document-link flex size-9 shrink-0 items-center justify-center rounded-lg bg-blue-500/10">
        <AppIcon className="size-[18px]" aria-hidden />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[0.9375rem] leading-5 font-normal" title={label}>
          {label}
        </span>
        <span className="text-muted-foreground mt-0.5 block truncate text-[0.8125rem] leading-4">
          {version}
        </span>
      </span>
    </>
  );
  return (
    <section
      aria-label={label}
      className={cn(
        "font-body @container relative isolate my-1 flex w-full max-w-lg items-center gap-2 overflow-hidden rounded-xl border p-3 transition-colors motion-reduce:transition-none max-md:py-2",
        expanded ? "border-transparent bg-blue-500/10" : "bg-card border-foreground/10",
        !data &&
          "motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-1 motion-safe:duration-200",
      )}
    >
      {toggle ? (
        <button
          type="button"
          data-press-feedback="quiet"
          className="hover:after:bg-foreground/5 active:after:bg-foreground/10 focus-visible:after:ring-ring flex min-w-0 flex-1 cursor-pointer items-center gap-3 text-start outline-none select-none after:absolute after:inset-0 after:rounded-xl after:transition-colors focus-visible:after:ring-2 focus-visible:after:ring-inset motion-reduce:after:transition-none"
          aria-label={`${t("answerMedia.preview")} · ${label} · ${version}`}
          aria-expanded={expanded}
          aria-controls={expanded ? `${host.id}-panel-apps` : undefined}
          onClick={(event) => (expanded ? host.close() : host.showApp(app.id, event.currentTarget))}
        >
          {caption}
          {!data && <PanelIcon className="text-muted-foreground size-4 shrink-0" aria-hidden />}
        </button>
      ) : (
        <span className="flex min-w-0 flex-1 items-center gap-3">{caption}</span>
      )}
      {data && (
        <Link
          href={appLinkFromChat(
            `${ROUTES.ARTIFACT_DETAIL(data.artifactId)}?version=${encodeURIComponent(data.versionId)}`,
            origin,
          )}
          target={phone ? undefined : "_blank"}
          rel="noopener noreferrer"
          title={t("openApp")}
          className={cn(
            "bg-foreground/10 text-foreground hover:bg-foreground/15 focus-visible:ring-ring inline-flex h-8 min-w-8 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2 text-[0.8125rem] font-normal outline-none focus-visible:ring-2 max-md:size-11 max-md:rounded-full",
            toggle ? "relative z-10" : "after:absolute after:inset-0",
          )}
        >
          <span className="sr-only md:@sm:not-sr-only">{t("openApp")}</span>
          <ExternalLink className="size-4" aria-hidden />
        </Link>
      )}
    </section>
  );
}
