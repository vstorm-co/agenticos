"use client";

import { MENU_BUTTON_HOVER } from "@/components/ui/control-styles";
import Link from "next/link";
import { BookOpen, Check, Plus } from "lucide-react";

import {
  Button,
  Pager,
  PICKER_PAGE_SIZE,
  SearchInput,
  useChosenFirst,
  useListControls,
} from "@/components/ui";
import { GroupsChip } from "@/components/sharing/audience-chip";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { SkillSummary } from "@/types/providers";
import { useTranslations } from "next-intl";

export type SkillChoice = Pick<SkillSummary, "id" | "name" | "description" | "shared_groups">;

interface SkillGalleryProps {
  onCreate?: () => void;
  skills: SkillChoice[];
  /**
   * How many the organization has, which may exceed what was fetched. Only the
   * orphan warning depends on the difference - see below.
   */
  total: number;
  /** `spec.skill_ids`. */
  selectedIds: string[];
  onToggle: (skillId: string) => void;
  disabled?: boolean;
}

/**
 * Every skill the organization has written, as a gallery to pick from.
 *
 * A gallery rather than a checkbox list because a skill is chosen on what it
 * says: the description is the whole basis for deciding whether this agent
 * should have it, and a list that truncates it to fit a row makes the decision
 * on a name alone.
 *
 * Skills that no longer exist are named rather than dropped. An id that
 * silently vanishes from a form is an id that silently vanishes from the spec,
 * and this one refuses at publish rather than at edit - so the Builder has to
 * say it is there.
 */
export function SkillGallery({
  skills,
  total,
  selectedIds,
  onToggle,
  disabled,
  onCreate,
}: SkillGalleryProps) {
  const t = useTranslations("agents");
  const tCreate = useTranslations("skills");
  const chosen = new Set(selectedIds);
  const known = new Set(skills.map((skill) => skill.id));
  // Only when this is the whole set. Against a page of it, every skill the
  // caller did not fetch reads as one the organization deleted - an accusation
  // that publishing will be refused, made about a skill that is fine.
  const orphaned = skills.length >= total ? selectedIds.filter((id) => !known.has(id)) : [];

  const ordered = useChosenFirst(skills, selectedIds);
  const list = useListControls({
    items: ordered,
    pageSize: PICKER_PAGE_SIZE,
    matches: (skill, query) =>
      skill.name.toLowerCase().includes(query) || skill.description.toLowerCase().includes(query),
  });

  if (skills.length === 0) {
    return (
      <div className="border-border rounded-lg border border-dashed p-6 text-center">
        <BookOpen className="text-muted-foreground mx-auto h-6 w-6" />
        <p className="text-muted-foreground mt-2 text-sm">{t("organizationHasWrittenNo")}</p>
        {onCreate ? (
          <Button
            variant="outline"
            size="sm"
            className="mt-3"
            onClick={onCreate}
            disabled={disabled}
          >
            <Plus className="size-3.5" aria-hidden />
            {tCreate("newSkill")}
          </Button>
        ) : (
          <Link
            href={ROUTES.SKILLS}
            className="mt-3 inline-flex items-center gap-1.5 text-sm underline underline-offset-4"
          >
            <Plus className="h-3.5 w-3.5" />
            {t("writeOne")}
          </Link>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {(skills.length > 8 || onCreate) && (
        <div className="flex flex-wrap items-center justify-end gap-2">
          {skills.length > 8 && (
            <div className="min-w-40 flex-1">
              <SearchInput
                value={list.query}
                onChange={list.setQuery}
                placeholder={t("searchSkills")}
              />
            </div>
          )}
          {onCreate && (
            <Button variant="outline" size="sm" onClick={onCreate} disabled={disabled}>
              <Plus className="size-3.5" aria-hidden />
              {tCreate("newSkill")}
            </Button>
          )}
        </div>
      )}

      <ul className="divide-border divide-y">
        {list.visible.map((skill) => {
          const isOn = chosen.has(skill.id);
          return (
            <li key={skill.id}>
              <button
                type="button"
                role="checkbox"
                aria-checked={isOn}
                aria-label={skill.name}
                disabled={disabled}
                onClick={() => onToggle(skill.id)}
                className={cn(
                  "focus-visible:outline-ring flex min-h-12 w-full min-w-0 items-start gap-3 rounded-lg px-3 py-2.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-2px]",
                  MENU_BUTTON_HOVER,
                  disabled && "cursor-not-allowed opacity-60",
                )}
              >
                <span
                  className={cn(
                    "mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border",
                    isOn ? "border-brand bg-brand text-brand-foreground" : "border-input",
                  )}
                >
                  {isOn && <Check className="h-3 w-3" />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-medium">{skill.name}</span>
                    <GroupsChip groups={skill.shared_groups} />
                  </span>
                  <span className="text-muted-foreground mt-1 block text-sm">
                    {skill.description}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>

      <Pager
        page={list.page}
        pageCount={list.pageCount}
        matched={list.matched}
        total={list.total}
        onPage={list.setPage}
        counted={t("skillCount", { count: list.total })}
      />

      {orphaned.length > 0 && (
        <p className="text-muted-foreground text-xs">
          {t("orphanedSkills", { count: orphaned.length })}{" "}
          <span className="font-mono break-all">{orphaned.join(", ")}</span>
        </p>
      )}

      <p className="text-muted-foreground text-xs">
        {t.rich("skillLoadingHint", {
          link: (chunks) => (
            <Link href={ROUTES.SKILLS} className="underline underline-offset-4">
              {chunks}
            </Link>
          ),
        })}
      </p>
    </div>
  );
}
