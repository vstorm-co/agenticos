import type { SectionDef } from "./layouts";

/** The heading a section shows, from whichever of its two names it carries. */
export function sectionLabel(section: SectionDef, t: (key: string) => string): string {
  if (section.title?.trim()) return section.title;
  return section.titleKey ? t(`sections.${section.titleKey}`) : "";
}
