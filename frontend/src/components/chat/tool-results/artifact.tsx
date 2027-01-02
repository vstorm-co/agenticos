"use client";

import { useMemo, useRef } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { ExternalLink, PanelRightClose, PanelRightOpen } from "lucide-react";
import { useTranslations } from "next-intl";

import { PREVIEW_CARD_ACTION, PreviewCard } from "@/components/ui/preview-card";
import { AppIcon } from "@/components/icons/product-icons";
import { useShell } from "@/hooks/use-shell";
import { isMobileShell } from "@/lib/desktop/shell";
import { appLinkFromChat } from "@/lib/app-return";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { ToolCall } from "@/types";
import { ArtifactThumbnail, PageSketch, useSeen } from "@/components/artifacts/artifact-thumbnail";
import { useOwnSession } from "@/hooks/use-own-session";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { AppActions } from "../chat-app-panel";
import { ChatAppPreview, useAppPreview } from "../chat-app-preview";
import { appsOfTurn, type ChatApp } from "../chat-apps";
import { useChatWorkspace } from "../chat-workspace-context";
import { useFreshAnswer } from "../fresh-answer";

export { parsePublishedArtifact } from "@/lib/published-artifact";

export function publishedApps(toolCalls: ToolCall[]) {
  return appsOfTurn(toolCalls).flatMap((app) => (app.published ? [app.published] : []));
}

/** The preview button's hit area spans the card. The link sits above it
 * so opening the full App never changes the workspace behind it. */
export function ChatAppCard({
  app,
  returnTo,
  live = false,
}: {
  app: ChatApp;
  returnTo?: string;
  /** Run the App under its name, for the person whose session can open it. */
  live?: boolean;
}) {
  const t = useTranslations("chat");
  const own = useOwnSession();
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
  // Drawn in the answer from the first word of it, and running there once published.
  const inline = live && (data !== null || !expanded);
  const cover = useRef<HTMLSpanElement>(null);
  const reduced = useReducedMotion();
  const open = (host: NonNullable<ReturnType<typeof useChatWorkspace>>, from: HTMLElement) => {
    const start = reduced ? undefined : cover.current?.getBoundingClientRect();
    host.showApp(app.id, from);
    if (start) requestAnimationFrame(() => growFrom(start, `${host.id}-panel-apps`));
  };
  const card = (
    <PreviewCard
      title={label}
      detail={version}
      icon={<AppIcon className="size-[18px]" aria-hidden />}
      cover={
        own && data && !live ? (
          <span ref={cover} className="block h-full">
            <ArtifactThumbnail
              artifactId={data.artifactId}
              versionId={data.versionId}
              title={label}
            />
          </span>
        ) : undefined
      }
      className={cn(
        !data &&
          "motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-1 motion-safe:duration-200",
        inline && "my-0 max-w-none rounded-none border-0",
      )}
      preview={
        toggle
          ? {
              label: `${t("answerMedia.preview")} · ${label} · ${version}`,
              expanded,
              controls: `${host.id}-panel-apps`,
              onClick: (event) => (expanded ? host.close() : open(host, event.currentTarget)),
            }
          : undefined
      }
      indicator={
        !data && <PanelIcon className="text-muted-foreground size-4 shrink-0" aria-hidden />
      }
    >
      {live && data && (
        <span className="relative z-10">
          <AppActions app={data} origin={origin} brief />
        </span>
      )}
      {data && !live && (
        <Link
          href={appLinkFromChat(
            `${ROUTES.ARTIFACT_DETAIL(data.artifactId)}?version=${encodeURIComponent(data.versionId)}`,
            origin,
          )}
          target={phone ? undefined : "_blank"}
          rel="noopener noreferrer"
          title={t("openApp")}
          className={cn(
            PREVIEW_CARD_ACTION,
            toggle ? "relative z-10" : "after:absolute after:inset-0",
          )}
        >
          <span className="sr-only md:@sm:not-sr-only">{t("openApp")}</span>
          <ExternalLink className="size-4" aria-hidden />
        </Link>
      )}
    </PreviewCard>
  );
  if (!inline) return card;
  return (
    <div className="bg-card my-1 w-full max-w-3xl overflow-hidden rounded-2xl border">
      {card}
      {/* One copy at a time: beside the chat it runs in the panel instead. */}
      {!expanded && <InlineApp app={app} />}
    </div>
  );
}

/** The panel opens out of the cover that was pressed, so it is seen to be the same App. */
function growFrom(from: DOMRect, panelId: string) {
  const panel = document.getElementById(panelId);
  if (!panel?.animate) return;
  const to = panel.getBoundingClientRect();
  if (to.width === 0 || to.height === 0) return;
  panel.animate(
    [
      {
        transformOrigin: "0 0",
        transform: `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})`,
        opacity: 0.5,
      },
      { transformOrigin: "0 0", transform: "none", opacity: 1 },
    ],
    { duration: 340, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" },
  );
}

function InlineApp({ app }: { app: ChatApp }) {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useSeen(ref);
  const { content, format } = useAppPreview(app);
  const { fresh } = useFreshAnswer();
  const changes = useMemo(() => ({ flash: fresh }), [fresh]);
  return (
    <div ref={ref} className="relative h-[22rem] border-t max-md:h-80">
      {!app.published && !content ? (
        <div data-app-sketch className="h-full">
          <PageSketch />
        </div>
      ) : (
        seen && (
          <ChatAppPreview
            published={app.published}
            content={content}
            format={format}
            changes={changes}
          />
        )
      )}
    </div>
  );
}
