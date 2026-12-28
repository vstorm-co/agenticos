"use client";

import { useId } from "react";
import Link from "next/link";
import {
  Archive,
  ArchiveRestore,
  BookOpen,
  ExternalLink,
  GitBranch,
  GitMerge,
  Pencil,
  Sparkles,
  Trash2,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { useAudienceAccess } from "@/components/sharing/audience-chip";
import {
  Badge,
  Button,
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui";
import { usePermissions } from "@/hooks/use-permissions";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";
import type { Skill } from "@/types/providers";

/**
 * A skill's name and what it is for, with main's newest version beside it.
 *
 * Edit opens the skill's editor on the line the page is showing; a reader without
 * edit access gets it read-only as Open. Improve reads the line's runs, so it is
 * offered to an editor who may also read them, and so are catching the fork shown up
 * with main and moving it to main, which are checked the same way. Returning an empty
 * fork's agents to main checks nothing. New fork starts a line of its own from main's
 * newest version.
 *
 * The bar keeps what is done often - Improve, Catch up, Edit - and the rare ones
 * (moving a fork to main, returning its agents, a new fork, archiving or deleting the
 * skill) wait in the header's menu, on main as on a fork, so the bar fits a phone's width in one row.
 */
/** Where the fork shown merges with main. */
export interface Merges {
  fork: string;
  catchUp: string | null;
  toMain: string | null;
  /** The fork has no version of its own, so neither merge has anything to carry. */
  empty?: boolean;
}

export function SkillPageHeader({
  skill,
  inDialog = false,
  fullViewHref,
  line,
  improveHref,
  merges = null,
  onReturn = null,
  onEdit,
  opening = false,
  onFork,
  onDelete = null,
  onArchive = null,
  onRestore = null,
}: {
  skill: Skill;
  inDialog?: boolean;
  fullViewHref?: string;
  /** The fork the page is showing, by name; null for main. */
  line: string | null;
  /** Where Improve opens the wizard for that line. */
  improveHref: string;
  /**
   * Where the wizard merges the fork shown with main; each null where there is nothing
   * to merge. A fork with no version of its own has nothing yet, and says so.
   */
  merges?: Merges | null;
  /**
   * Returns the fork shown to main when it has nothing of its own to merge; offered
   * whenever given, since it moves each agent with the reader's own permissions.
   */
  onReturn?: { fork: string; open: () => void } | null;
  onEdit: () => void;
  /** The editor is on its way after a press of Edit. */
  opening?: boolean;
  /** Offered to an editor once main has a version to start from. */
  onFork: (() => void) | null;
  /** Deletes the whole skill, every line with it; offered to an editor. */
  onDelete?: (() => void) | null;
  /** Asks to archive the skill; offered to an editor while it is in use. */
  onArchive?: (() => void) | null;
  /** Restores an archived skill; offered to an editor while it is archived. */
  onRestore?: (() => void) | null;
}) {
  const t = useTranslations("skills.page");
  const access = useAudienceAccess(skill.visibility);
  const { can } = usePermissions();
  // Improving and merging read the line's runs, so they are an editor's who may read them.
  const merger = skill.can_edit === true && can(Perm.runsView);
  // GitHub is the only writer of a main that follows it; a fork is edited as any other.
  const followed = Boolean(skill.github);
  const locked = followed && line === null;
  return (
    <PageHeader
      title={<span className="md:font-mono">{skill.name}</span>}
      phoneIcon={<BookOpen />}
      access={access}
      description={skill.description}
      descriptionMode="summary"
      breadcrumbs={
        inDialog ? undefined : [{ label: t("skills"), href: ROUTES.SKILLS }, { label: skill.name }]
      }
      badges={
        <>
          <Badge variant="outline">{t("mainVersion", { number: skill.version })}</Badge>
          {skill.forks ? (
            <Badge variant="outline">{t("forkCount", { count: skill.forks })}</Badge>
          ) : null}
          {skill.archived_at ? <Badge variant="secondary">{t("archivedBadge")}</Badge> : null}
        </>
      }
      menu={[
        merger &&
          !followed &&
          merges?.toMain && {
            kind: "link",
            label: t("toMain", { name: merges.fork }),
            icon: GitMerge,
            href: merges.toMain,
          },
        merger &&
          !followed &&
          merges?.empty && {
            kind: "item",
            label: t("toMain", { name: merges.fork }),
            icon: GitMerge,
            onSelect: () => undefined,
            disabled: true,
            hint: t("nothingToMerge"),
          },
        onReturn && {
          kind: "item",
          label: t("returnFork.button", { name: onReturn.fork }),
          icon: GitMerge,
          onSelect: onReturn.open,
        },
        onFork && { kind: "item", label: t("newFork.button"), icon: GitBranch, onSelect: onFork },
        line === null &&
          onArchive && { kind: "item", label: t("archive"), icon: Archive, onSelect: onArchive },
        onDelete && {
          kind: "item",
          label: t("deleteSkill.button"),
          icon: Trash2,
          onSelect: onDelete,
          destructive: true,
        },
      ]}
      // The tour's fork stop points at the "…": New fork lives in it.
      menuTour={onFork ? "skill-new-fork" : undefined}
      secondaryActions={
        (fullViewHref || merger) && (
          <>
            {fullViewHref && (
              <Button variant="outline" asChild>
                <Link href={fullViewHref}>
                  <ExternalLink className="size-4" aria-hidden />
                  {t("openFullView")}
                </Link>
              </Button>
            )}
            {merger && !locked && (
              <Button variant="outline" asChild data-tour="skill-improve">
                <Link href={improveHref}>
                  <Sparkles className="h-4 w-4" aria-hidden />
                  {line === null ? t("improve") : t("improveFork", { name: line })}
                </Link>
              </Button>
            )}
            {merger && merges?.empty && (
              <Held
                icon={GitMerge}
                label={t("catchUp", { name: merges.fork })}
                reason={t("nothingToMerge")}
              />
            )}
            {merger && merges?.catchUp && (
              <Button variant="outline" asChild data-tour="skill-catch-up">
                <Link href={merges.catchUp}>
                  <GitMerge className="h-4 w-4" aria-hidden />
                  {t("catchUp", { name: merges.fork })}
                </Link>
              </Button>
            )}
          </>
        )
      }
      actions={
        <>
          {line === null && onRestore && (
            <Button variant="outline" onClick={onRestore}>
              <ArchiveRestore className="h-4 w-4" aria-hidden />
              {t("restore")}
            </Button>
          )}
          <Button data-tour="skill-edit" loading={opening} onClick={onEdit}>
            <Pencil className="h-4 w-4" aria-hidden />
            <span className="max-md:sr-only">
              {skill.can_edit && !locked
                ? line === null
                  ? t("editSkill")
                  : t("editFork", { name: line })
                : t("open")}
            </span>
          </Button>
        </>
      }
    />
  );
}

/**
 * An action held back, with why: a fork with nothing of its own to merge yet. Marked
 * rather than disabled, so the pointer and the keyboard both reach the reason.
 */
function Held({
  icon: Icon,
  label,
  reason,
}: {
  icon: typeof GitMerge;
  label: string;
  reason: string;
}) {
  const hint = useId();
  return (
    <TooltipProvider>
      <span id={hint} className="sr-only">
        {reason}
      </span>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            variant="outline"
            aria-disabled
            aria-describedby={hint}
            className="cursor-not-allowed opacity-50"
          >
            <Icon className="h-4 w-4" aria-hidden />
            {label}
          </Button>
        </TooltipTrigger>
        <TooltipContent>{reason}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}
