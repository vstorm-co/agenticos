"use client";

import { Eye, EyeOff, Folder, Hash, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui";
import { wikiColour, wikiGroup, type WikiGrouping } from "@/lib/wiki-flow";
import type { WikiPage } from "@/lib/wiki-graph";

export function WikiGroups({
  pages,
  groups,
  grouping,
  hidden,
  visible,
  onGrouping,
  onToggle,
  onReset,
  onClose,
}: {
  pages: readonly WikiPage[];
  groups: readonly string[];
  grouping: WikiGrouping;
  hidden: ReadonlySet<string>;
  visible: number;
  onGrouping: (mode: WikiGrouping) => void;
  onToggle: (group: string) => void;
  onReset: () => void;
  onClose: () => void;
}) {
  const t = useTranslations("wikiGraph");
  const common = useTranslations("common");
  return (
    <aside
      className="bg-card/95 w-72 overflow-hidden rounded-2xl border shadow-xl backdrop-blur-xl max-md:flex max-md:max-h-[calc(100dvh-16rem)] max-md:w-full max-md:flex-col"
      aria-label={t("groups")}
    >
      <div className="flex shrink-0 items-center gap-2 border-b px-4 py-3 max-md:py-1">
        <h3 className="me-auto text-xs font-semibold">{t("groups")}</h3>
        <Button size="sm" variant="ghost" onClick={onReset}>
          {t("resetFilters")}
        </Button>
        <Button
          size="icon"
          variant="ghost"
          aria-label={common("close")}
          className="max-md:size-11"
          onClick={onClose}
        >
          <X aria-hidden />
        </Button>
      </div>
      <div className="space-y-3 overflow-auto overscroll-contain p-3">
        <p className="text-muted-foreground text-[11px]">{t("groupBy")}</p>
        <div
          className="bg-muted/60 flex gap-1 rounded-lg p-1"
          role="group"
          aria-label={t("groupBy")}
        >
          <Button
            size="sm"
            className="flex-1"
            variant={grouping === "folder" ? "secondary" : "ghost"}
            aria-pressed={grouping === "folder"}
            onClick={() => onGrouping("folder")}
          >
            <Folder className="size-3.5" aria-hidden />
            {t("folders")}
          </Button>
          <Button
            size="sm"
            className="flex-1"
            variant={grouping === "tag" ? "secondary" : "ghost"}
            aria-pressed={grouping === "tag"}
            onClick={() => onGrouping("tag")}
          >
            <Hash className="size-3.5" aria-hidden />
            {t("tags")}
          </Button>
        </div>
        <ul className="space-y-1 md:max-h-[30dvh] md:overflow-auto">
          {groups.map((group) => (
            <li key={group}>
              <button
                type="button"
                aria-pressed={!hidden.has(group)}
                aria-label={t("toggleGroup", {
                  group:
                    group === "/" ? t(grouping === "folder" ? "rootFolder" : "untagged") : group,
                })}
                className="hover:bg-accent flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-xs"
                onClick={() => onToggle(group)}
              >
                <span
                  className="size-2 shrink-0 rounded-full"
                  style={{
                    background: wikiColour(group, groups),
                    opacity: hidden.has(group) ? 0.25 : 1,
                  }}
                />
                {grouping === "folder" ? (
                  <Folder className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
                ) : (
                  <Hash className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
                )}
                <span className="flex-1 truncate" title={group}>
                  {group === "/" ? t(grouping === "folder" ? "rootFolder" : "untagged") : group}
                </span>
                <span className="text-muted-foreground text-[10px]">
                  {pages.filter((page) => wikiGroup(page, grouping) === group).length}
                </span>
                {hidden.has(group) ? (
                  <EyeOff className="text-muted-foreground size-3" aria-hidden />
                ) : (
                  <Eye className="text-muted-foreground size-3" aria-hidden />
                )}
              </button>
            </li>
          ))}
        </ul>
        <p className="text-muted-foreground border-t pt-3 text-[11px]">
          {t("visibleNotes", { visible, total: pages.length })}
        </p>
      </div>
    </aside>
  );
}
