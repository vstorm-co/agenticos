"use client";

import Link from "next/link";
import { ArrowRight, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { Button } from "@/components/ui";
import { usePermissions } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { Perm, type Permission } from "@/types/permissions";
import { WidgetFrame } from "./widget-frame";

interface Tip {
  id: string;
  href: string;
  gate?: Permission;
}

const TIPS: readonly Tip[] = [
  { id: "mentions", href: ROUTES.CHAT, gate: Perm.agentsRun },
  { id: "commands", href: ROUTES.CHAT, gate: Perm.agentsRun },
  { id: "subscriptions", href: ROUTES.SETTINGS_SUBSCRIPTIONS },
  { id: "connectedTools", href: ROUTES.MCP_SERVERS, gate: Perm.mcpPersonalUse },
  { id: "projects", href: ROUTES.PROJECTS, gate: Perm.projectsView },
  { id: "personalMemory", href: ROUTES.SETTINGS_MEMORY },
  { id: "apps", href: ROUTES.ARTIFACTS, gate: Perm.artifactsView },
  { id: "routines", href: ROUTES.ROUTINES, gate: Perm.agentsEdit },
  { id: "channels", href: ROUTES.CHANNELS, gate: Perm.channelsManage },
  { id: "knowledge", href: ROUTES.RAG, gate: Perm.agentsEdit },
  { id: "skills", href: ROUTES.SKILLS, gate: Perm.agentsEdit },
  { id: "subagents", href: ROUTES.AGENTS, gate: Perm.agentsEdit },
  { id: "sandbox", href: ROUTES.AGENTS, gate: Perm.agentsEdit },
  { id: "browser", href: ROUTES.AGENTS, gate: Perm.agentsEdit },
  { id: "mcp", href: ROUTES.SETTINGS_MCP },
];

const DISMISSED_KEY = "agenticos:discover-tips:dismissed";

/** What this browser has already put away. Anything unreadable is nothing. */
function readDismissed(): ReadonlySet<string> {
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(DISMISSED_KEY) ?? "[]");
    return new Set(Array.isArray(stored) ? stored.filter((id) => typeof id === "string") : []);
  } catch {
    return new Set();
  }
}

/** One thing the product can do, at a time. Null once every tip has been put away. */
export function TipCard({ className }: { className?: string }) {
  const t = useTranslations("dashboard.discover");
  const { can } = usePermissions();
  const [dismissed, setDismissed] = useState(readDismissed);
  const [index, setIndex] = useState(0);
  const tips = TIPS.filter((tip) => !dismissed.has(tip.id) && (!tip.gate || can(tip.gate)));
  const tip = tips[index % Math.max(tips.length, 1)];
  if (!tip) return null;

  const title = t(`tips.${tip.id}.title`);
  const dismiss = () => {
    const next = new Set([...dismissed, tip.id]);
    setDismissed(next);
    try {
      window.localStorage.setItem(DISMISSED_KEY, JSON.stringify([...next]));
    } catch {
      // Storage is full or closed: the tip is back on the next visit, which is no loss.
    }
  };

  return (
    <div className={className}>
      <WidgetFrame title={t("tip")}>
        <Button
          variant="ghost"
          size="icon"
          className="text-muted-foreground absolute end-3 top-3 size-8"
          aria-label={t("dismiss", { title })}
          onClick={dismiss}
        >
          <X aria-hidden />
        </Button>
        <p className="text-sm font-medium">{title}</p>
        <p className="text-muted-foreground mt-1 mb-6 text-sm">{t(`tips.${tip.id}.body`)}</p>
        <div className="mt-auto flex items-center justify-between">
          <Button asChild size="sm" variant="secondary">
            <Link href={tip.href}>{t(`tips.${tip.id}.cta`)}</Link>
          </Button>
          {tips.length > 1 ? (
            <Button
              variant="ghost"
              size="icon"
              className="text-muted-foreground size-8"
              aria-label={t("next")}
              onClick={() => setIndex((current) => (current + 1) % tips.length)}
            >
              <ArrowRight aria-hidden />
            </Button>
          ) : null}
        </div>
      </WidgetFrame>
    </div>
  );
}
