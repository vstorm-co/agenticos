"use client";

import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { formatSize } from "@/components/skills/skill-files";
import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  FormField,
  Input,
  NativeDisclosure,
} from "@/components/ui";
import { useTenantGuard, useTenantId } from "@/hooks/use-organizations";
import { NO_FAILURE, submitFailure } from "@/lib/api-error";
import { DIALOG_BODY, DIALOG_BROAD, DIALOG_COLUMN } from "@/lib/dialog-sizes";
import { qk } from "@/lib/query-keys";
import { gitHubAddress, importGitHubSkills, previewGitHubSkills } from "@/lib/skill-github-api";
import { cn } from "@/lib/utils";
import type { GitHubSkillPreview, GitHubSkillsPreview } from "@/types/skill-github";

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The imported skill, when it was one: what there is to look at next. */
  onImported: (id: string) => void;
}

/** Find the skills in a public GitHub repository, choose some, and follow them. */
export function ImportGitHubDialog(props: Props) {
  const tenant = useTenantId();
  return <GitHubDialog key={`${tenant}:${props.open}`} {...props} />;
}

function GitHubDialog({ open, onOpenChange, onImported }: Props) {
  const t = useTranslations("skills.github");
  const tErrors = useTranslations("errors");
  const tenant = useTenantId();
  const current = useTenantGuard();
  const client = useQueryClient();
  const [repository, setRepository] = useState("");
  const [branch, setBranch] = useState("");
  const [found, setFound] = useState<GitHubSkillsPreview | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState<"looking" | "importing" | null>(null);
  const [failure, setFailure] = useState(NO_FAILURE);
  const refused = failure.fields.paths ?? failure.toast;

  // What was found belongs to the address it was found at.
  function forget() {
    setFound(null);
    setChosen([]);
    setFailure(NO_FAILURE);
  }

  async function run(what: "looking" | "importing", work: () => Promise<void>) {
    setBusy(what);
    setFailure(NO_FAILURE);
    try {
      await work();
    } catch (error) {
      if (current(tenant))
        setFailure(submitFailure(error, { fields: ["repository", "branch", "paths"] }, tErrors));
    } finally {
      if (current(tenant)) setBusy(null);
    }
  }

  function look(event: FormEvent) {
    event.preventDefault();
    forget();
    void run("looking", async () => {
      const preview = await previewGitHubSkills(repository, branch.trim() || null);
      if (current(tenant)) setFound(preview);
    });
  }

  function link(from: GitHubSkillsPreview) {
    void run("importing", async () => {
      const { skills } = await importGitHubSkills(from, chosen);
      if (!current(tenant)) return;
      await client.invalidateQueries({ queryKey: qk.skills.all() });
      if (!current(tenant)) return;
      toast.success(t("imported", { count: skills.length }));
      onOpenChange(false);
      if (skills.length === 1) onImported(skills[0]!.id);
    });
  }

  return (
    <Dialog open={open} onOpenChange={(value) => busy === null && onOpenChange(value)}>
      <DialogContent className={cn(DIALOG_COLUMN, DIALOG_BROAD)} data-tour="skills-github-import">
        <DialogHeader>
          <DialogTitle>{t("import")}</DialogTitle>
          <DialogDescription>{t("importHint")}</DialogDescription>
        </DialogHeader>
        <div className={cn(DIALOG_BODY, "space-y-4")}>
          <form className="flex flex-wrap items-start gap-3" onSubmit={look}>
            <FormField
              label={t("repository")}
              htmlFor="github-repository"
              error={failure.fields.repository}
              className="min-w-0 flex-1 basis-72"
            >
              <Input
                id="github-repository"
                value={repository}
                placeholder="https://github.com/owner/name"
                disabled={busy !== null}
                onChange={(event) => {
                  setRepository(event.target.value);
                  forget();
                }}
              />
            </FormField>
            <FormField
              label={t("branch")}
              htmlFor="github-branch"
              error={failure.fields.branch}
              className="min-w-0 flex-1 basis-40"
            >
              <Input
                id="github-branch"
                value={branch}
                placeholder={t("defaultBranch")}
                disabled={busy !== null}
                onChange={(event) => {
                  setBranch(event.target.value);
                  forget();
                }}
              />
            </FormField>
            <Button
              type="submit"
              variant="outline"
              className="sm:mt-7.5 sm:h-10"
              loading={busy === "looking"}
              disabled={busy !== null || !repository.trim()}
            >
              {t("find")}
            </Button>
          </form>
          {refused && (
            <p role="alert" className="text-destructive-ink text-sm">
              {refused}
            </p>
          )}
          {found && (
            <section className="space-y-3" aria-labelledby="github-found">
              <div className="space-y-1">
                <h3 id="github-found" className="text-sm font-medium">
                  {t("found", { count: found.total })}
                </h3>
                <p className="text-muted-foreground text-xs">
                  {found.repository} · {found.branch} ·{" "}
                  <a
                    className="font-mono underline underline-offset-4"
                    href={gitHubAddress("tree", found.repository, found.commit_sha, "")}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {found.commit_sha.slice(0, 7)}
                  </a>
                </p>
                {found.total > found.skills.length && (
                  <p className="text-muted-foreground text-xs">
                    {t("foundMore", { count: found.skills.length })}
                  </p>
                )}
              </div>
              <ul className="divide-y rounded-xl border">
                {found.skills.map((skill) => (
                  <FoundSkill
                    key={skill.path}
                    skill={skill}
                    checked={chosen.includes(skill.path)}
                    disabled={busy !== null}
                    onChange={(on) =>
                      setChosen((picked) =>
                        on ? [...picked, skill.path] : picked.filter((path) => path !== skill.path),
                      )
                    }
                  />
                ))}
              </ul>
              <p className="text-muted-foreground text-xs">{t("importedPrivate")}</p>
            </section>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={busy !== null} onClick={() => onOpenChange(false)}>
            {t("cancel")}
          </Button>
          <Button
            loading={busy === "importing"}
            disabled={busy !== null || found === null || chosen.length === 0}
            onClick={found === null ? undefined : () => link(found)}
          >
            {t("importChosen", { count: chosen.length })}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function FoundSkill({
  skill,
  checked,
  disabled,
  onChange,
}: {
  skill: GitHubSkillPreview;
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
}) {
  const t = useTranslations("skills.github");
  const id = `github-skill:${skill.path}`;
  const size = skill.files.reduce((sum, file) => sum + file.size_bytes, 0);
  return (
    <li className="flex items-start gap-3 p-3">
      <Checkbox
        id={id}
        className="mt-0.5"
        checked={checked}
        disabled={disabled || skill.problem !== null}
        aria-describedby={`${id}:about`}
        onCheckedChange={(value) => onChange(value === true)}
      />
      <div className="min-w-0 flex-1 space-y-1">
        <label htmlFor={id} className="text-sm font-medium [overflow-wrap:anywhere]">
          {skill.name ?? (skill.path || t("root"))}
        </label>
        <div id={`${id}:about`} className="space-y-1">
          {skill.problem !== null && (
            <p className="text-warning-ink text-xs">{t(`problem.${skill.problem}`)}</p>
          )}
          {skill.description && (
            <p className="text-muted-foreground text-sm">{skill.description}</p>
          )}
        </div>
        <NativeDisclosure className="text-muted-foreground text-xs">
          <summary className="cursor-pointer">
            <span className="font-mono whitespace-pre-wrap">{skill.path || t("root")}</span> ·{" "}
            {t("files", { count: skill.files.length, size: formatSize(size) })}
          </summary>
          <ul className="mt-1 max-h-52 space-y-0.5 overflow-auto">
            {skill.files.map((file) => (
              <li key={file.name} className="flex justify-between gap-3">
                <span className="min-w-0 font-mono break-all whitespace-pre-wrap">{file.name}</span>
                <span className="shrink-0">{formatSize(file.size_bytes)}</span>
              </li>
            ))}
          </ul>
        </NativeDisclosure>
      </div>
    </li>
  );
}
