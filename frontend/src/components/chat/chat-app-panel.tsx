"use client";

import { useEffect, useRef } from "react";
import {
  ExternalLink,
  MousePointer2,
  Pencil,
  MessageSquare,
  Share2,
  type LucideIcon,
} from "lucide-react";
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
import { useRequiredChatWorkspace } from "./chat-workspace-context";
import { ChatWorkspaceFrame } from "./chat-workspace-frame";

type Agents = ReadonlyMap<string, { name: string; slug: string; hasAvatar?: boolean }>;

export function ChatAppPanel({
  agents,
  contained,
  autoOpen,
}: {
  agents: Agents;
  contained: boolean;
  autoOpen: boolean;
}) {
  const { activePanel, apps, selectedApp, showApp } = useRequiredChatWorkspace();
  // Track only the calls still in flight. Closing or switching tabs must
  // stick even when two Apps are written in parallel and one completes.
  const seen = useRef(new Set<string>());
  useEffect(() => {
    const current = apps.filter((app) => !app.published);
    const latest = current.find((app) => !seen.current.has(app.id));
    seen.current = new Set(current.map((app) => app.id));
    if (autoOpen && latest) showApp(latest.id);
  }, [autoOpen, apps, showApp]);
  if (activePanel !== "apps" || !selectedApp) return null;
  return (
    <ChatWorkspaceFrame panel="apps" contained={contained}>
      <AppView key={selectedApp.id} app={selectedApp} agents={agents} />
    </ChatWorkspaceFrame>
  );
}

function AppView({ app, agents }: { app: ChatApp; agents: Agents }) {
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
  };
  const label = title || t("workspace.livePreview");
  return (
    <>
      <div className="border-foreground/10 flex shrink-0 items-center gap-2 border-b px-3 py-2">
        <span className="relative shrink-0" title={agent?.name}>
          <AgentAvatar {...avatar} size="row" mood={published ? "done" : "working"} />
          {!published && (
            <span
              aria-hidden
              className="ring-background absolute right-0 bottom-0 size-2 rounded-full bg-emerald-500 ring-2"
            />
          )}
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-sm font-semibold" title={label}>
            {label}
          </h2>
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
        {published && <AppActions app={published} origin={path + "?" + params.toString()} />}
      </div>
      <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
        <ChatAppPreview published={published} content={content} format={format} />
        {!published && (
          <span
            data-app-cursor
            aria-hidden
            className="pointer-events-none absolute z-10 size-12 drop-shadow-md motion-safe:transition-[left,top] motion-safe:duration-300 motion-safe:ease-out motion-reduce:hidden"
            style={writingPosition(content, call.status === "running")}
          >
            <MousePointer2 className="size-5 fill-indigo-600 text-white" strokeWidth={1.5} />
            <span className="absolute top-3.5 left-3.5 rounded-full bg-white p-0.5 shadow-sm">
              <AgentAvatar {...avatar} size="sm" mood="working" />
            </span>
          </span>
        )}
      </div>
    </>
  );
}

/** A visual cue for streamed work. The sandbox exposes no DOM coordinates,
 * so estimate the pen position from line breaks and the current line length. */
function writingPosition(content: string, publishing: boolean) {
  if (!content) return publishing ? { left: "55%", top: "32%" } : { left: "12%", top: "8%" };
  const lines = content
    .replace(/<\/(?:p|h[1-6]|li|div|tr|section)>/gi, "\n")
    .replace(/<[^<>]*>/g, "")
    .trim()
    .split(/\n+/);
  const last = lines.at(-1)?.length ?? 0;
  const rows = lines.length - 1 + Math.floor(last / 66);
  return {
    left: `min(100% - 52px, ${7 + (last % 66) * 1.14}%)`,
    top: `min(100% - 52px, ${48 + Math.min(rows, 22) * 37}px)`,
  };
}

/** Resolve permissions only for the open panel, never once per transcript card. */
function AppActions({ app, origin }: { app: PublishedArtifactPayload; origin: string }) {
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
      className="hover:bg-foreground/5 focus-visible:ring-ring inline-flex size-8 shrink-0 items-center justify-center rounded-full transition-colors focus-visible:ring-2 max-md:size-10"
      title={label}
      aria-label={label}
    >
      <Icon aria-hidden className="size-4" />
    </Link>
  );
  return (
    <div className="flex shrink-0 items-center gap-0.5">
      {current &&
        page.can_edit &&
        page.discussion === "edit" &&
        action(Pencil, t("edit"), "?draft=1")}
      {available &&
        page.discussion &&
        page.discussion !== "hidden" &&
        (current || page.can_edit) &&
        action(MessageSquare, t("comments"), version + "&comments=open")}
      {current && action(Share2, t("share"), version + "&requests=open")}
      {action(ExternalLink, chat("openApp"), version)}
    </div>
  );
}
