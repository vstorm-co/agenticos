"use client";

import { useState } from "react";
import { ChevronDown, RefreshCw } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { DiffView } from "@/components/authoring/diff-view";
import { formatSize } from "@/components/skills/skill-files";
import { ErrorState } from "@/components/states";
import { Button, ConfirmDialog, FormField, ListCard, Skeleton, Switch } from "@/components/ui";
import { useGitHubFileDiff, useSkillGitHub, useSkillGitHubWrites } from "@/hooks/use-skill-github";
import { getErrorMessage } from "@/lib/api-error";
import { gitHubAddress } from "@/lib/skill-github-api";
import { formatDateTime } from "@/lib/utils";
import type { GitHubFileChange, GitHubUpdate, SkillGitHub } from "@/types/skill-github";

/**
 * What a linked skill follows, how the last look at GitHub went, and the update waiting.
 *
 * Every reader of the skill sees all of it; publishing, checking and unlinking are an
 * editor's, and letting updates publish by themselves an owner's or administrator's.
 */
export function SkillGitHubPanel({ skillId, canEdit }: { skillId: string; canEdit: boolean }) {
  const t = useTranslations("skills.github");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const { github, error, refetch } = useSkillGitHub(skillId);
  const { check, publish, autoPublish, unlink } = useSkillGitHubWrites(skillId);
  const [unlinking, setUnlinking] = useState(false);

  return (
    <ListCard
      title={t("title")}
      headerTour="skill-github"
      controls={
        canEdit && (
          <>
            <Button
              variant="outline"
              size="sm"
              loading={check.isPending}
              onClick={() => check.mutate()}
            >
              <RefreshCw className="size-4" aria-hidden />
              {t("check")}
            </Button>
            <Button variant="outline" size="sm" onClick={() => setUnlinking(true)}>
              {t("unlink.button")}
            </Button>
          </>
        )
      }
    >
      {error ? (
        <ErrorState
          description={getErrorMessage(error, tErrors)}
          cta={{ label: t("retry"), onClick: () => void refetch() }}
        />
      ) : github === undefined ? (
        <Skeleton className="h-24 w-full" />
      ) : (
        <div className="space-y-4">
          <div className="space-y-1">
            <p className="text-sm [overflow-wrap:anywhere]">
              <Source github={github} />
            </p>
            <p className="text-muted-foreground text-xs">
              {t("checked", { when: formatDateTime(github.last_checked_at, locale) })}
            </p>
          </div>
          {github.problem !== null && (
            <div role="alert" className="text-warning-ink space-y-0.5 text-sm">
              <p>{t(`problem.${github.problem}`)}</p>
              <p className="text-muted-foreground text-xs">{t("keptAsIs")}</p>
            </div>
          )}
          {github.update !== null ? (
            <WaitingUpdate
              key={github.update.commit_sha}
              skillId={skillId}
              github={github}
              update={github.update}
              onPublish={canEdit ? (commitSha) => publish.mutate(commitSha) : null}
              publishing={publish.isPending}
            />
          ) : (
            github.problem === null && (
              <p className="text-muted-foreground text-sm">{t("noUpdate")}</p>
            )
          )}
          {(github.can_enable_auto_publish || github.auto_publish !== "off") && (
            <FormField
              layout="switch"
              htmlFor="github-auto-publish"
              label={t("auto.label")}
              description={
                github.auto_publish === "paused" ? t("auto.paused") : t("auto.description")
              }
            >
              <Switch
                id="github-auto-publish"
                checked={github.auto_publish === "on"}
                // Anybody who may edit the skill may stop it; starting it is the narrower right.
                disabled={
                  autoPublish.isPending ||
                  !(github.can_enable_auto_publish || (canEdit && github.auto_publish === "on"))
                }
                onCheckedChange={(enabled) => autoPublish.mutate(enabled)}
              />
            </FormField>
          )}
        </div>
      )}
      <ConfirmDialog
        open={unlinking}
        onOpenChange={setUnlinking}
        title={t("unlink.title")}
        description={t("unlink.description")}
        confirmLabel={t("unlink.button")}
        loading={unlink.isPending}
        onConfirm={() => unlink.mutate(undefined, { onError: () => setUnlinking(false) })}
      />
    </ListCard>
  );
}

/** `octo/skills · main · review`, at the commit published now. */
function Source({ github }: { github: SkillGitHub }) {
  return (
    <>
      <span className="font-medium">{github.repository}</span> · {github.branch}
      {github.path !== "" && (
        <>
          {" "}
          · <span className="font-mono text-xs whitespace-pre-wrap">{github.path}</span>
        </>
      )}{" "}
      ·{" "}
      <Commit
        repository={github.repository}
        commitSha={github.published_commit_sha}
        path={github.path}
      />
    </>
  );
}

function Commit({
  repository,
  commitSha,
  path,
}: {
  repository: string;
  commitSha: string;
  path: string;
}) {
  return (
    <a
      className="font-mono text-xs underline underline-offset-4"
      href={gitHubAddress("tree", repository, commitSha, path)}
      target="_blank"
      rel="noreferrer"
    >
      {commitSha.slice(0, 7)}
    </a>
  );
}

/** One commit's changes, file by file, and the approval of exactly that commit. */
function WaitingUpdate({
  skillId,
  github,
  update,
  onPublish,
  publishing,
}: {
  skillId: string;
  github: SkillGitHub;
  update: GitHubUpdate;
  /** Null for a reader who may not publish it. */
  onPublish: ((commitSha: string) => void) | null;
  publishing: boolean;
}) {
  const t = useTranslations("skills.github");
  const locale = useLocale();
  return (
    <section className="space-y-3 rounded-xl border p-4" aria-labelledby="github-update">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h3 id="github-update" className="text-sm font-medium">
            {t("update.title")}
          </h3>
          <p className="text-muted-foreground text-xs">
            <Commit
              repository={github.repository}
              commitSha={update.commit_sha}
              path={github.path}
            />{" "}
            · {formatDateTime(update.found_at, locale)}
          </p>
        </div>
        {onPublish !== null && (
          <Button size="sm" loading={publishing} onClick={() => onPublish(update.commit_sha)}>
            {t("update.publish")}
          </Button>
        )}
      </div>
      <p className="text-muted-foreground text-xs">{t("update.reach")}</p>
      {github.auto_publish === "on" && !update.text_only && (
        <p className="text-warning-ink text-xs">{t("update.waits")}</p>
      )}
      <ul className="divide-y rounded-lg border">
        {update.files.map((file) => (
          <ChangedFile
            key={file.name}
            skillId={skillId}
            commitSha={update.commit_sha}
            file={file}
            address={gitHubAddress(
              "blob",
              github.repository,
              // A removed file is only in the commit published now.
              file.change === "removed" ? github.published_commit_sha : update.commit_sha,
              github.path === "" ? file.name : `${github.path}/${file.name}`,
            )}
          />
        ))}
      </ul>
    </section>
  );
}

function ChangedFile({
  skillId,
  commitSha,
  file,
  address,
}: {
  skillId: string;
  commitSha: string;
  file: GitHubFileChange;
  address: string;
}) {
  const t = useTranslations("skills.github.update");
  const [open, setOpen] = useState(false);
  const sizes = [file.previous_size_bytes, file.size_bytes].filter((size) => size !== null);
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        className="hover:bg-accent/60 flex min-h-11 w-full items-center gap-2 px-3 py-2 text-left text-xs"
        onClick={() => setOpen(!open)}
      >
        <ChevronDown className={open ? "size-4" : "size-4 -rotate-90"} aria-hidden />
        <span className="min-w-0 flex-1 font-mono break-all whitespace-pre-wrap">{file.name}</span>
        <span className="text-muted-foreground shrink-0">
          {t(`change.${file.change}`)} · {sizes.map(formatSize).join(" → ")}
        </span>
      </button>
      {open && (
        <div className="px-3 pb-3">
          <FileDiff skillId={skillId} commitSha={commitSha} name={file.name} address={address} />
        </div>
      )}
    </li>
  );
}

function FileDiff({
  skillId,
  commitSha,
  name,
  address,
}: {
  skillId: string;
  commitSha: string;
  name: string;
  address: string;
}) {
  const t = useTranslations("skills.github.update");
  const tErrors = useTranslations("errors");
  const { diff, error } = useGitHubFileDiff(skillId, commitSha, name);
  if (error)
    return <p className="text-destructive-ink text-sm">{getErrorMessage(error, tErrors)}</p>;
  if (diff === undefined) return <Skeleton className="h-16 w-full" />;
  if (!diff.comparable)
    return (
      <p className="text-muted-foreground text-xs">
        {t("notComparable")}{" "}
        <a className="underline underline-offset-4" href={address} target="_blank" rel="noreferrer">
          {t("onGitHub")}
        </a>
      </p>
    );
  return (
    <DiffView before={diff.before ?? ""} after={diff.after ?? ""} emptyLabel={t("emptyFile")} />
  );
}
