"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { BinarySkillFile } from "./skill-files";
import { DiffView } from "@/components/authoring/diff-view";
import { MarkdownContent } from "@/components/chat/markdown-content";
import { MarkdownModeToggle, type MarkdownMode } from "@/components/ui";
import type { SkillVersionRead } from "@/types/skill-versions";

/** A saved version, read as a document: what it is for, then its instructions. */
export function VersionDocument({ version, label }: { version: SkillVersionRead; label: string }) {
  const t = useTranslations("skills.page.content");
  const [mode, setMode] = useState<MarkdownMode>("preview");
  return (
    <article className="min-w-0 space-y-6" aria-label={t("title")}>
      <header className="flex items-start justify-between gap-4" data-tour="skill-content">
        <p className="text-muted-foreground max-w-2xl text-sm leading-relaxed">
          {version.description}
        </p>
        <span className="flex shrink-0 items-center gap-3">
          <span className="text-muted-foreground text-sm tabular-nums">{label}</span>
          <MarkdownModeToggle mode={mode} onChange={setMode} />
        </span>
      </header>
      {mode === "preview" ? (
        <div className="max-w-3xl">
          <MarkdownContent content={version.content} inertImages />
        </div>
      ) : (
        <DiffView before={version.content} after={version.content} modes={false} />
      )}
    </article>
  );
}

/** The files a version carries beside its instructions. */
export function VersionFiles({ version }: { version: SkillVersionRead }) {
  const t = useTranslations("skills.page.content");
  if (version.resources.length === 0)
    return <p className="text-muted-foreground text-sm">{t("noFiles")}</p>;
  return (
    <ul className="space-y-3">
      {version.resources.map((file) => (
        <li key={file.name} className="text-sm [overflow-wrap:anywhere]">
          {file.encoding === "base64" ? (
            <BinarySkillFile
              skillId={version.skill_id}
              name={file.name}
              size={file.size_bytes}
              source={{ versionId: version.id }}
            />
          ) : (
            <span className="font-mono text-xs">{file.name}</span>
          )}
          {file.description && (
            <p className="text-muted-foreground mt-1 text-xs">{file.description}</p>
          )}
        </li>
      ))}
    </ul>
  );
}
