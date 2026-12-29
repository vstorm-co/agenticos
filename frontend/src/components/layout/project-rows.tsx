"use client";

import { ProjectAvatar } from "@/components/projects/project-avatar";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { Check, MessageCircle, Plus } from "lucide-react";
import { usePathname } from "next/navigation";

import { NavCount } from "@/components/inbox/nav-count";
import { useProjects } from "@/hooks/use-projects";
import { usePermissions } from "@/hooks/use-permissions";
import { stripLocale } from "@/lib/active-route";
import { ROUTES } from "@/lib/constants";
import { SIDEBAR_NAV_LINK } from "@/components/ui/control-styles";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";

/** How many projects the column lists before "All projects" takes over. */
const SHOWN = 3;

/**
 * The reader's most recent projects, one row each, above "All projects".
 *
 * Each is a tile with its initial and its name. The rail has no room for them
 * and keeps the one Projects entry instead.
 */
export function ProjectRows({ onNavigate }: { onNavigate?: () => void }) {
  const t = useTranslations("chat.sidebar");
  const { can } = usePermissions();
  const pathname = stripLocale(usePathname());
  const { projects } = useProjects({ limit: SHOWN, enabled: can(Perm.projectsView) });

  return projects.slice(0, SHOWN).map((project) => {
    const href = ROUTES.PROJECT_DETAIL(project.id);
    const active = pathname === href || pathname.startsWith(`${href}/`);
    return (
      <Link
        key={project.id}
        href={href}
        onClick={onNavigate}
        aria-current={active ? "page" : undefined}
        className={cn(SIDEBAR_NAV_LINK, "min-w-0 gap-2 px-3")}
      >
        <ProjectAvatar name={project.name} />
        <span className="min-w-0 flex-1 truncate">{project.name}</span>
        {project.has_unread_chats && (
          <MessageCircle
            role="img"
            aria-label={t("unread")}
            className="text-info size-3.5 shrink-0"
          />
        )}
        {active && <Check className="phone-choice-check hidden" aria-hidden />}
      </Link>
    );
  });
}

/** Starts a project from the heading, for a person whose role may create one. */
export function NewProjectButton({ onNavigate }: { onNavigate?: () => void }) {
  const t = useTranslations("projects");
  const { can } = usePermissions();
  if (!can(Perm.projectsCreate)) return null;
  return (
    <Link
      href={`${ROUTES.PROJECTS}?new=1`}
      onClick={onNavigate}
      aria-label={t("newProject")}
      title={t("newProject")}
      className="text-muted-foreground hover:text-foreground hover:bg-control focus-visible:outline-ring touch-hit inline-flex size-7 shrink-0 items-center justify-center rounded-md transition-colors focus-visible:outline-2"
    >
      <Plus className="size-4" aria-hidden />
    </Link>
  );
}

/** The rail's Projects entry, marked when a recent project has an unseen answer. */
export function ProjectsUnreadDot() {
  const t = useTranslations("chat.sidebar");
  const { can } = usePermissions();
  const { projects } = useProjects({ limit: SHOWN, enabled: can(Perm.projectsView) });
  const unread = projects.slice(0, SHOWN).filter((project) => project.has_unread_chats).length;
  return <NavCount count={unread} label={t("unread")} collapsed />;
}
