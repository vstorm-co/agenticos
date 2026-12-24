"use client";

import { useState } from "react";
import { Layers } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button, NativeSelect } from "@/components/ui";
import { DocumentGroupDialog, type GroupingTarget } from "@/components/rag/document-group-dialog";
import { GroupByNameDialog } from "@/components/rag/group-by-name-dialog";
import { WaitingFilesDialog } from "@/components/rag/waiting-files-dialog";
import { useEditions } from "@/hooks/use-editions";
import { getErrorMessage } from "@/lib/api-error";
import { getKBDocument } from "@/lib/rag-api";
import type { KBDocument, KBDocumentQuery } from "@/types";

type VersionFilter = NonNullable<KBDocumentQuery["versions"]>;

const FILTERS: Record<VersionFilter, string> = {
  current: "filterCurrent",
  older: "filterOlder",
  ungrouped: "filterUngrouped",
};

/**
 * What a knowledge base keeps in several versions, above its files, and the dialogs
 * that say so.
 *
 * A base nobody grouped shows only the way to start, and to those who may.
 */
export function EditionsBar({
  kbId,
  mayEdit,
  filter,
  onFilter,
  target,
  onTarget,
  onOpenFile,
}: {
  kbId: string;
  mayEdit: boolean;
  /** Which files the table below shows; all of them without it. */
  filter: VersionFilter | undefined;
  onFilter: (filter: VersionFilter | undefined) => void;
  /** What the table asked to group or to change, until that dialog closes. */
  target: GroupingTarget | null;
  onTarget: (target: GroupingTarget | null) => void;
  onOpenFile: (doc: KBDocument) => void;
}) {
  const t = useTranslations("editions");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const [open, setOpen] = useState<"pattern" | "waiting" | null>(null);
  const { data, error, refetch } = useEditions(kbId, { limit: 1, waiting_limit: 0 });
  const used = data !== undefined && (data.groups_total > 0 || data.patterns.length > 0);

  const openFile = async (documentId: string) => {
    try {
      onOpenFile(await getKBDocument(kbId, documentId));
    } catch (reason) {
      toast.error(getErrorMessage(reason, tErrors));
    }
  };

  return (
    <>
      {(error || used || mayEdit) && (
        <div
          className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm"
          data-tour="kb-versions"
        >
          {error ? (
            <p className="text-muted-foreground" role="alert">
              {t("loadFailed")}{" "}
              <Button
                variant="link"
                size="sm"
                className="h-auto p-0"
                onClick={() => void refetch()}
              >
                {tc("retry")}
              </Button>
            </p>
          ) : (
            used && (
              <>
                <span className="flex items-center gap-1.5">
                  <Layers className="text-muted-foreground size-4" aria-hidden />
                  {t("summary", { count: data.groups_total })}
                </span>
                {data.waiting_total > 0 && (
                  <Button
                    variant="link"
                    size="sm"
                    className="touch:min-h-10 h-auto p-0"
                    onClick={() => setOpen("waiting")}
                  >
                    {t("waitingCount", { count: data.waiting_total })}
                  </Button>
                )}
                <NativeSelect
                  aria-label={t("filter")}
                  className="w-auto py-0 text-sm md:h-8"
                  value={filter ?? ""}
                  onChange={(event) =>
                    onFilter(
                      (Object.keys(FILTERS) as VersionFilter[]).find(
                        (key) => key === event.target.value,
                      ),
                    )
                  }
                >
                  <option value="">{t("filterAll")}</option>
                  {Object.entries(FILTERS).map(([key, label]) => (
                    <option key={key} value={key}>
                      {t(label)}
                    </option>
                  ))}
                </NativeSelect>
              </>
            )
          )}
          {mayEdit && data && !error && (
            <Button
              variant="outline"
              size="sm"
              className="ms-auto"
              onClick={() => setOpen("pattern")}
            >
              {data.patterns.length > 0
                ? t("editPatterns", { count: data.patterns.length })
                : t("groupByName")}
            </Button>
          )}
        </div>
      )}
      {open === "pattern" && data && (
        <GroupByNameDialog
          kbId={kbId}
          patterns={data.patterns}
          onClose={() => setOpen(null)}
          onOpenFile={(documentId) => void openFile(documentId)}
        />
      )}
      {open === "waiting" && (
        <WaitingFilesDialog
          kbId={kbId}
          mayEdit={mayEdit}
          onClose={() => setOpen(null)}
          onOpenFile={(documentId) => void openFile(documentId)}
          onAdd={(files) => {
            setOpen(null);
            onTarget({ groupId: null, files });
          }}
        />
      )}
      {target && (
        <DocumentGroupDialog
          kbId={kbId}
          target={target}
          onClose={() => onTarget(null)}
          onOpenFile={(documentId) => void openFile(documentId)}
        />
      )}
    </>
  );
}
