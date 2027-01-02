"use client";

import { useEffect, useRef } from "react";
import { ExternalLink, Pencil, MessageSquare, Share2, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";

import { useArtifactDetail } from "@/hooks/use-artifacts";
import type { PublishedArtifactPayload } from "@/lib/published-artifact";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ChatAppPreview, useAppPreview } from "./chat-app-preview";
import { appLinkFromChat } from "@/lib/app-return";
import { ROUTES } from "@/lib/constants";
import type { ChatApp } from "./chat-apps";
import { ChatAppSwitcher } from "./chat-app-switcher";
import { useRequiredChatWorkspace } from "./chat-workspace-context";
import { ChatWorkspaceFrame } from "./chat-workspace-frame";

type Agents = ReadonlyMap<
  string,
  { name: string; slug: string; hasAvatar?: boolean; colorSlot?: number | null }
>;

export function ChatAppPanel({
  agents,
  contained,
  autoOpen,
}: {
  agents: Agents;
  contained: boolean;
  autoOpen: boolean;
}) {
  const { activePanel, apps, selectedApp, showApp, desktopPinned } = useRequiredChatWorkspace();
  // Track only the calls still in flight. Closing or switching tabs must
  // stick even when two Apps are written in parallel and one completes.
  const seen = useRef(new Set<string>());
  useEffect(() => {
    const current = apps.filter((app) => !app.published);
    const latest = current.find((app) => !seen.current.has(app.id));
    seen.current = new Set(current.map((app) => app.id));
    // A pinned Desktop stays in front; the App still streams in the transcript.
    if (autoOpen && latest && !desktopPinned) showApp(latest.id);
  }, [autoOpen, apps, desktopPinned, showApp]);
  if (activePanel !== "apps" || !selectedApp) return null;
  return <AppView app={selectedApp} agents={agents} contained={contained} />;
}

function AppView({ app, agents, contained }: { app: ChatApp; agents: Agents; contained: boolean }) {
  const t = useTranslations("chat");
  const path = usePathname();
  const params = useSearchParams();
  const { content, title, format } = useAppPreview(app);
  const { agentId, call, published } = app;
  const agent = agentId ? agents.get(agentId) : undefined;
  const avatar = {
    agentId: agentId ?? "",
    slug: agent?.slug ?? agentId ?? "agent",
    hasAvatar: agent?.hasAvatar ?? false,
    colorSlot: agent?.colorSlot,
  };
  const label = title || t("workspace.livePreview");
  return (
    <ChatWorkspaceFrame
      panel="apps"
      contained={contained}
      title={
        <div className="flex min-w-0 items-center gap-2">
          <span className="relative shrink-0" title={agent?.name}>
            <AgentAvatar {...avatar} size="row" mood={published ? "done" : "working"} />
            {!published && (
              <span
                aria-hidden
                className="ring-background bg-online absolute right-0 bottom-0 size-2 rounded-full ring-2"
              />
            )}
          </span>
          <div className="relative min-w-0 flex-1">
            <ChatAppSwitcher app={app} label={label} />
            <div role="status" className="text-muted-foreground truncate text-xs">
              {published ? (
                t("tools.artifactVersion", { version: published.version })
              ) : (
                <>
                  {agent?.name ?? t("rail.agent")} ·{" "}
                  {t(call.status === "pending" ? "workspace.writing" : "workspace.publishing")}
                </>
              )}
            </div>
          </div>
        </div>
      }
      actions={published && <AppActions app={published} origin={path + "?" + params.toString()} />}
    >
      <ChatAppPreview
        key={app.id}
        published={published}
        content={content}
        format={format}
        cursor={
          <span className="absolute -top-3 left-0.5 flex h-6 items-center gap-1">
            <span className="bg-document-link h-5 w-0.5 rounded-full" />
            <span className="bg-card ring-border flex rounded-full shadow-sm ring-1 group-data-end/cursor:absolute group-data-end/cursor:right-1 group-data-end/cursor:bottom-full">
              <AgentAvatar {...avatar} size="sm" className="size-5" />
            </span>
          </span>
        }
      />
    </ChatWorkspaceFrame>
  );
}

/** Resolve permissions only where the App itself is shown, never once per transcript card. */
export function AppActions({
  app,
  origin,
  brief = false,
}: {
  app: PublishedArtifactPayload;
  origin: string;
  /** Sharing and opening alone, where the App's name needs the room. */
  brief?: boolean;
}) {
  const t = useTranslations("appWorkspace");
  const chat = useTranslations("chat");
  const detail = useArtifactDetail(app.artifactId);
  const page = detail.isError ? undefined : detail.data;
  const available = page && page.archived_at === null && page.current_version;
  const current = available && page.current_version?.id === app.versionId;
  const base = ROUTES.ARTIFACT_DETAIL(app.artifactId);
  const version = "?version=" + encodeURIComponent(app.versionId);
  const action = (Icon: LucideIcon, label: string, query: string) => (
    <Link
      href={appLinkFromChat(base + query, origin)}
      prefetch={false}
      className="pressable-icon hover:bg-foreground/5 active:bg-accent focus-visible:ring-ring inline-flex size-8 shrink-0 items-center justify-center rounded-full transition-colors focus-visible:ring-2 max-md:size-11"
      title={label}
      aria-label={label}
    >
      <Icon aria-hidden className="size-4" />
    </Link>
  );
  return (
    <div className="flex shrink-0 items-center md:gap-0.5">
      {!brief &&
        current &&
        page.can_edit &&
        page.discussion === "edit" &&
        action(Pencil, t("edit"), "?draft=1")}
      {!brief &&
        available &&
        page.discussion &&
        page.discussion !== "hidden" &&
        (current || page.can_edit) &&
        action(MessageSquare, t("comments"), version + "&comments=open")}
      {current && action(Share2, t("share"), version + "&requests=open")}
      {action(ExternalLink, chat("openApp"), version)}
    </div>
  );
}
