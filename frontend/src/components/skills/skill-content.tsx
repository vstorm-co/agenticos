"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import { ErrorState } from "@/components/states";
import { Skeleton } from "@/components/ui";
import { useSkillVersion } from "@/hooks/use-skill-versions";
import { getErrorMessage } from "@/lib/api-error";
import { VersionDocument, VersionFiles } from "./version-sections";

/**
 * What the line shown serves now, read as the document it is, with what belongs to
 * it in a column beside: who uses it, its files, its test questions, its versions.
 */
export function SkillContent({
  skillId,
  versionId,
  label,
  users,
  children,
}: {
  skillId: string;
  /** The version the line serves: main's newest, or the fork's (its base until it has one). */
  versionId: string | null;
  /** That version as the page names it: "v3", "Prints v1". */
  label: string;
  /** Who uses it, above the files. */
  users?: ReactNode;
  /** What follows the files in the column. */
  children?: ReactNode;
}) {
  const t = useTranslations("skills.page.content");
  const tErrors = useTranslations("errors");
  const { version, error } = useSkillVersion(skillId, versionId);
  return (
    <div className="grid gap-x-12 gap-y-10 pt-2 lg:grid-cols-[minmax(0,1fr)_18rem]">
      {error ? (
        <ErrorState description={getErrorMessage(error, tErrors)} />
      ) : version === undefined ? (
        <Skeleton className="h-72 w-full" />
      ) : (
        <VersionDocument key={version.id} version={version} label={label} />
      )}
      <div className="min-w-0 space-y-8">
        {users}
        {version !== undefined && !error && (
          <SkillAsideSection title={t("files")}>
            <VersionFiles version={version} />
          </SkillAsideSection>
        )}
        {children}
      </div>
    </div>
  );
}

/** One heading of the column beside a skill's text, with the way to all of it. */
export function SkillAsideSection({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="space-y-3" aria-label={title}>
      <div className="flex min-h-8 items-center justify-between gap-3">
        <h2 className="text-sm font-semibold">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}
