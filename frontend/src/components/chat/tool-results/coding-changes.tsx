"use client";

import { Check, Copy, Folder } from "lucide-react";
import { useTranslations } from "next-intl";
import { useMemo } from "react";

import { Button } from "@/components/ui";
import { useCodingChanges } from "@/hooks/use-coding-changes";
import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";
import type { ChangedFile, CodingTaskChanges } from "@/lib/coding-changes-api";
import { capChangeSet, type Hunk } from "@/lib/patch";
import { cn } from "@/lib/utils";
import { CollapsibleBlock } from "../collapsible-block";
import { RevertTask } from "./coding-task-revert";

/**
 * What a coding task changed in the sandbox (#2480): the files first, then each
 * file's hunks - the part a person reviews before keeping the work.
 */
export function TaskChanges({
  changeId,
  conversationId,
}: {
  changeId: string;
  conversationId?: string;
}) {
  const t = useTranslations("chat.tools.codingAgent");
  const { changes, isLoading, failed } = useCodingChanges(changeId);
  const diffs = useMemo(() => (changes === null ? [] : capChangeSet(changes.files)), [changes]);

  if (isLoading) return <p className="text-muted-foreground text-xs">{t("changesLoading")}</p>;
  if (failed || changes === null) {
    return <p className="text-muted-foreground text-xs">{t("changesUnavailable")}</p>;
  }
  if (changes.files.length === 0 && changes.omitted === 0) {
    return <p className="text-muted-foreground text-xs">{t("noChanges")}</p>;
  }
  const count = changes.files.length + changes.omitted;
  return (
    <CollapsibleBlock label={t("changes", { count })} open>
      <div className="space-y-3 p-3">
        <FileList changes={changes} />
        <RevertTask changes={changes} conversationId={conversationId} />
        {diffs.map(({ file, hunks, hidden }) => (
          <FileDiff
            key={`${file.old_path ?? ""}:${file.path}`}
            file={file}
            hunks={hunks}
            hidden={hidden}
          />
        ))}
      </div>
    </CollapsibleBlock>
  );
}

function FileList({ changes }: { changes: CodingTaskChanges }) {
  const t = useTranslations("chat.tools.codingAgent");
  const { copy, copied } = useCopyToClipboard();
  const patch = changes.files.map((file) => file.patch ?? "").join("");
  // A file cut part way, or one past the cut with no part at all.
  const cut = changes.files.some((file) => file.truncated || file.patch === null);
  return (
    <div className="space-y-2">
      <FileTree files={changes.files} />
      {cut && <p className="text-muted-foreground text-xs italic">{t("patchCut")}</p>}
      {changes.omitted > 0 && (
        <p className="text-muted-foreground text-xs italic">
          {t("filesOmitted", { count: changes.omitted })}
        </p>
      )}
      {patch !== "" && (
        <Button
          variant="outline"
          size="sm"
          className="h-7 gap-2 text-xs"
          onClick={() => copy(patch)}
        >
          {copied ? (
            <Check className="size-3.5" aria-hidden />
          ) : (
            <Copy className="size-3.5" aria-hidden />
          )}
          {copied ? t("patchCopied") : t("copyPatch")}
        </Button>
      )}
    </div>
  );
}

const DOT: Record<ChangedFile["status"], string> = {
  added: "bg-success",
  modified: "bg-warning",
  renamed: "bg-warning",
  deleted: "bg-destructive",
};

/** The changed files under their folders, each with a dot for what happened to it. */
function FileTree({ files }: { files: ChangedFile[] }) {
  const t = useTranslations("chat.tools.codingAgent");
  const folders = Map.groupBy(files, ({ path }) => path.slice(0, path.lastIndexOf("/") + 1));
  return (
    <ul className="space-y-2 text-sm">
      {[...folders].map(([folder, inside]) => (
        <li key={folder} className="min-w-0">
          {folder && (
            <p className="text-muted-foreground flex min-w-0 items-center gap-2 text-xs">
              <Folder className="size-3.5 shrink-0" aria-hidden />
              <span className="truncate font-mono">{folder.slice(0, -1)}</span>
            </p>
          )}
          <ul className={cn(folder && "ml-1.5 border-l pl-3.5")}>
            {inside.map((file) => (
              <li
                key={`${file.old_path ?? ""}:${file.path}`}
                className="flex min-w-0 items-center gap-2.5 py-1"
                title={file.path}
              >
                <span
                  role="img"
                  aria-label={t("changeStatus", { status: file.status })}
                  data-file-dot
                  className={cn("size-2 shrink-0 rounded-full", DOT[file.status])}
                />
                <span
                  className={cn(
                    "min-w-0 flex-1 truncate font-mono text-xs",
                    file.status === "deleted" && "text-muted-foreground line-through",
                  )}
                >
                  {file.old_path === null
                    ? file.path.slice(folder.length)
                    : t("renamedPath", { from: file.old_path, to: file.path })}
                </span>
                <span className="text-xs">
                  <Counts file={file} />
                </span>
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ul>
  );
}

function Counts({ file }: { file: ChangedFile }) {
  const t = useTranslations("chat.tools.codingAgent");
  if (file.binary) return <span className="text-muted-foreground shrink-0">{t("binary")}</span>;
  return (
    <span className="shrink-0 font-mono">
      <span className="text-success-ink">+{file.additions}</span>{" "}
      <span className="text-destructive">−{file.deletions}</span>
    </span>
  );
}

function FileDiff({ file, hunks, hidden }: { file: ChangedFile; hunks: Hunk[]; hidden: number }) {
  const t = useTranslations("chat.tools.codingAgent");
  // Cut before its first hunk is cut, not unchanged.
  const empty =
    file.patch === null || file.truncated
      ? t("patchOmitted")
      : file.binary
        ? t("binaryFile")
        : t("noTextChanges");
  return (
    <section className="overflow-hidden rounded-md border">
      <h4 className="bg-foreground/[0.04] truncate border-b px-3 py-1 font-mono text-xs">
        {file.path}
      </h4>
      {hunks.length === 0 ? (
        <p className="text-muted-foreground px-3 py-2 text-xs">
          {/* Lines past the change set's budget, not a file without any. */}
          {hidden > 0 ? t("moreLines", { count: hidden }) : empty}
        </p>
      ) : (
        <div className="max-h-96 overflow-auto">
          <table className="w-full border-collapse font-mono text-xs leading-5">
            <tbody>
              {hunks.map((hunk, index) => (
                <HunkRows key={index} header={hunk.header} lines={hunk.lines} />
              ))}
              {hidden > 0 && (
                <tr className="bg-muted/40">
                  <td colSpan={2} className="text-muted-foreground px-3 py-1 text-center">
                    {t("moreLines", { count: hidden })}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const MARK = { added: "+", removed: "−", context: "", note: "" } as const;

function HunkRows({ header, lines }: Hunk) {
  return (
    <>
      <tr className="bg-muted/60 text-muted-foreground">
        <td colSpan={2} className="px-3 py-0.5">
          {header}
        </td>
      </tr>
      {lines.map((line, index) => (
        <tr
          key={index}
          data-line-added={line.kind === "added" || undefined}
          className={cn(
            line.kind === "context" && "text-muted-foreground",
            line.kind === "note" && "text-muted-foreground italic",
            line.kind === "added" && "bg-success/12",
            line.kind === "removed" && "bg-destructive/10",
          )}
        >
          <td className="text-muted-foreground w-6 px-2 py-0.5 text-center select-none">
            {MARK[line.kind]}
          </td>
          <td className="w-full py-0.5 pr-2 whitespace-pre-wrap">{line.text}</td>
        </tr>
      ))}
    </>
  );
}
