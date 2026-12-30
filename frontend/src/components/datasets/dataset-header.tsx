"use client";

import { useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import {
  ClipboardCheck,
  Download,
  FlaskConical,
  GitBranch,
  History,
  MoreHorizontal,
  Pencil,
  SearchCheck,
  Settings2,
  Share2,
  Trash2,
  Upload,
  type LucideIcon,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { ScoreRing } from "@/components/evals/score-ring";
import { visibilityAccess } from "@/components/sharing/audience-chip";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import type { Dataset } from "@/types/datasets";
import { ImportCasesDialog } from "./import-cases-dialog";
import { useDatasetFiles } from "./use-dataset-files";

/** What a dataset's menu opens in place of its questions. */
export type DatasetView = "evals" | "review" | "coverage" | "settings";

/** How the agent did on these questions the last time they were asked. */
export interface DatasetStanding {
  agentName: string;
  rate: number;
  passed: number;
  cases: number;
}

interface DatasetHeaderProps {
  dataset: Dataset;
  /** The version on screen, which is the one exported; null is the newest. */
  version: number | null;
  /** The newest finished run's result, where there is one the reader may see. */
  standing?: DatasetStanding;
  /** The views this reader may open, and the one on screen in place of the questions. */
  views: readonly DatasetView[];
  view: DatasetView | null;
  onView: (view: DatasetView) => void;
  /** Whether a change in the settings is not saved yet. */
  unsaved?: boolean;
  /** Absent while the dataset has had one version only. */
  onVersions?: () => void;
  /** The dataset's own run controls, drawn beside the menu. */
  actions?: ReactNode;
  /** Absent when no case can be added: an older version, or no right to edit. */
  onImport?: (file: File) => Promise<unknown>;
  onEditDetails: () => void;
  onShare: () => void;
  /** Asks for the deletion; the page owns the confirmation and the call. */
  onDelete: () => void;
}

const VIEW = {
  evals: { icon: FlaskConical, label: "workspace.testRuns", tour: "datasets-evals-tab" },
  review: { icon: ClipboardCheck, label: "workspace.reviewAnswers", tour: "datasets-review-tab" },
  coverage: { icon: SearchCheck, label: "workspace.keyCoverage", tour: "datasets-coverage-tab" },
  settings: { icon: Settings2, label: "settingsTab", tour: "datasets-settings-tab" },
} as const satisfies Record<DatasetView, { icon: LucideIcon; label: string; tour: string }>;

/** What a view is called, over it and in the menu. */
export const datasetViewLabel = (view: DatasetView) => VIEW[view].label;

/**
 * A dataset's name with its last result, the actions it is opened for, and the
 * rest behind a menu.
 *
 * The questions are the page; test runs, reviews, key coverage and settings open
 * from the menu in their place, with renaming, sharing, files and deleting. On a phone
 * the actions take a line under the name. Edit details and Delete are drawn only for a
 * caller who may edit the dataset. Export is off while the dataset holds no case.
 */
export function DatasetHeader({
  dataset,
  version,
  standing,
  views,
  view,
  onView,
  unsaved = false,
  onVersions,
  actions,
  onImport,
  onEditDetails,
  onShare,
  onDelete,
}: DatasetHeaderProps) {
  const t = useTranslations("datasets");
  const picker = useRef<HTMLInputElement>(null);
  const [importing, setImporting] = useState(false);
  const { download, upload } = useDatasetFiles(dataset.id, version);
  const empty = dataset.case_count === 0;

  return (
    <PageHeader
      title={dataset.name}
      icon={standing && <ScoreRing share={standing.rate} />}
      access={visibilityAccess(dataset.visibility, (key) => t(`visibility.${key}`))}
      description={
        standing
          ? t("standing", {
              agent: standing.agentName,
              passed: standing.passed,
              cases: standing.cases,
            })
          : (dataset.description ?? undefined)
      }
      descriptionMode={standing ? "summary" : "help"}
      help={standing ? (dataset.description ?? undefined) : undefined}
      breadcrumbs={[{ label: t("title"), href: ROUTES.DATASETS }, { label: dataset.name }]}
      actions={
        <div className="contents">
          <div data-heading-controls className="flex flex-wrap items-center gap-2 md:contents">
            {actions}
          </div>
          {onImport !== undefined && (
            <>
              <input
                ref={picker}
                type="file"
                accept=".csv,.jsonl,.ndjson"
                className="hidden"
                aria-label={t("importFile")}
                onChange={(event) => void upload(event.currentTarget, onImport)}
              />
              <ImportCasesDialog
                open={importing}
                onOpenChange={setImporting}
                onChoose={() => picker.current?.click()}
                maxBytes={dataset.import_max_bytes}
              />
            </>
          )}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="outline"
                size="icon"
                aria-label={t("moreActions")}
                data-tour="datasets-menu"
              >
                <MoreHorizontal className="h-4 w-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent data-phone-actions align="end">
              {views.map((name) => {
                const { icon: Icon, label, tour } = VIEW[name];
                return (
                  <DropdownMenuItem
                    key={name}
                    data-tour={tour}
                    aria-current={name === view ? "page" : undefined}
                    onSelect={() => onView(name)}
                  >
                    <Icon className="h-4 w-4" />
                    {t(label)}
                    {name === "settings" && unsaved && (
                      <span
                        className="bg-primary ms-auto size-1.5 rounded-full"
                        role="img"
                        aria-label={t("scoring.unsaved")}
                      />
                    )}
                  </DropdownMenuItem>
                );
              })}
              {onVersions && (
                <DropdownMenuItem onSelect={onVersions}>
                  <GitBranch className="h-4 w-4" />
                  {t("version")}
                </DropdownMenuItem>
              )}
              <DropdownMenuSeparator />
              {dataset.can_edit && (
                <DropdownMenuItem onSelect={onEditDetails}>
                  <Pencil className="h-4 w-4" />
                  {t("editDetails")}
                </DropdownMenuItem>
              )}
              <DropdownMenuItem onSelect={onShare}>
                <Share2 className="h-4 w-4" />
                {t("share")}
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              {onImport !== undefined && (
                <DropdownMenuItem onSelect={() => setImporting(true)}>
                  <Upload className="h-4 w-4" />
                  {t("import")}
                </DropdownMenuItem>
              )}
              {onImport !== undefined && (
                <DropdownMenuItem asChild>
                  <Link href={`${ROUTES.RUNS}?${new URLSearchParams({ dataset: dataset.id })}`}>
                    <History className="h-4 w-4" />
                    {t("addFromActivity")}
                  </Link>
                </DropdownMenuItem>
              )}
              <DropdownMenuItem disabled={empty} onSelect={() => void download("csv")}>
                <Download className="h-4 w-4" />
                {t("exportCsv")}
              </DropdownMenuItem>
              <DropdownMenuItem disabled={empty} onSelect={() => void download("jsonl")}>
                <Download className="h-4 w-4" />
                {t("exportJsonl")}
              </DropdownMenuItem>
              {dataset.can_edit && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    className="text-destructive-ink focus:text-destructive-ink"
                    onSelect={onDelete}
                  >
                    <Trash2 className="h-4 w-4" />
                    {t("delete")}
                  </DropdownMenuItem>
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      }
    />
  );
}
