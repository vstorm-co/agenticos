"use client";

import { lazy, Suspense, useEffect, useMemo, useRef } from "react";
import { ExternalLink } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ArtifactFrame } from "@/components/artifacts/artifact-frame";
import { AppIcon } from "@/components/icons/product-icons";
import { appLinkFromChat } from "@/lib/app-return";
import { ROUTES } from "@/lib/constants";
import { partialArgs } from "@/lib/partial-args";
import { useVisualStreamStore } from "@/stores/visual-stream-store";
import { MAX_PREVIEW_CHARS, type ChatApp } from "./chat-apps";
import { useRequiredChatWorkspace } from "./chat-workspace-context";
import { ChatWorkspaceFrame } from "./chat-workspace-frame";

const LiveAppPreview = lazy(() => import("./live-app-preview"));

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

function AppView({ app: { agentId, call, published }, agents }: { app: ChatApp; agents: Agents }) {
  const t = useTranslations("chat");
  const path = usePathname();
  const params = useSearchParams();
  const agent = agentId ? agents.get(agentId) : undefined;
  const incoming = useVisualStreamStore((state) => state.args[call.id]);
  const { content, title, format } = useMemo(() => {
    const source = call.status === "pending" ? incoming : call.args;
    const fields =
      typeof source === "string" ? partialArgs(source.slice(0, MAX_PREVIEW_CHARS)) : null;
    const field = (key: string) => {
      const value = typeof source === "string" ? fields?.[key]?.value : source?.[key];
      return typeof value === "string" ? value : "";
    };
    return {
      content: field("content").slice(0, MAX_PREVIEW_CHARS),
      format: field("format"),
      title: field("title") || field("name"),
    };
  }, [incoming, call.args, call.status]);
  const label = published?.title || title || t("workspace.livePreview");
  const loading = (
    <div aria-busy="true" className="space-y-5 p-7 motion-safe:animate-pulse">
      <div className="bg-foreground/10 h-6 w-2/3 rounded-md" />
      <div className="bg-foreground/5 h-3 rounded" />
      <div className="bg-foreground/5 h-3 w-5/6 rounded" />
    </div>
  );
  return (
    <>
      <div className="border-foreground/10 flex shrink-0 items-center gap-3 border-b px-4 py-3">
        {published ? (
          <AppIcon aria-hidden className="size-5 shrink-0" />
        ) : (
          <span className="relative shrink-0">
            <AgentAvatar
              agentId={agentId ?? ""}
              slug={agent?.slug ?? agentId ?? "agent"}
              hasAvatar={agent?.hasAvatar ?? false}
              size="row"
              mood="working"
            />
            <span
              aria-hidden
              className="ring-background absolute right-0 bottom-0 size-2 rounded-full bg-emerald-500 ring-2 motion-safe:animate-pulse"
            />
          </span>
        )}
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
        {published && (
          <Link
            className="hover:bg-foreground/5 focus-visible:ring-ring flex size-9 shrink-0 items-center justify-center rounded-full focus-visible:ring-2"
            href={appLinkFromChat(
              `${ROUTES.ARTIFACT_DETAIL(published.artifactId)}?version=${encodeURIComponent(published.versionId)}`,
              `${path}?${params.toString()}`,
            )}
            title={t("openApp")}
            aria-label={t("openApp")}
          >
            <ExternalLink aria-hidden className="size-4" />
          </Link>
        )}
      </div>
      {published ? (
        <ArtifactFrame
          artifactId={published.artifactId}
          versionId={published.versionId}
          title={published.title}
          className="min-h-0 flex-1 rounded-none border-0"
        />
      ) : content ? (
        <Suspense fallback={loading}>
          <LiveAppPreview content={content} format={format} title={t("workspace.livePreview")} />
        </Suspense>
      ) : (
        loading
      )}
    </>
  );
}
