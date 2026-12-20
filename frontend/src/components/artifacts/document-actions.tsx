"use client";

import { FileDown, FileUp, FileText, Shapes } from "lucide-react";
import { useTranslations } from "next-intl";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useAppDocuments } from "@/hooks/use-app-documents";
import { usePermissions } from "@/hooks/use-permissions";
import { useRecentVisuals } from "@/hooks/use-recent-visuals";
import type { VisualPreview } from "@/lib/visuals-api";
import { Perm } from "@/types/permissions";

export function DocumentActions({
  content,
  resolveText,
  insert,
  embed,
}: {
  content: string;
  resolveText?: (text: string) => string;
  insert: (value: string) => void;
  embed: (visual: VisualPreview) => void;
}) {
  const t = useTranslations("appDocuments");
  const picker = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const { visuals, isLoading, error, refetch } = useRecentVisuals(24, open);
  const { can } = usePermissions();
  const { upload, download, preview } = useAppDocuments();
  return (
    <>
      <DropdownMenu open={open} onOpenChange={setOpen}>
        <DropdownMenuTrigger asChild>
          <Button
            type="button"
            size="icon-sm"
            variant="ghost"
            loading={preview.isPending}
            aria-label={t("insertVisual")}
          >
            <Shapes />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="max-h-80 w-64 overflow-y-auto">
          <p className="text-muted-foreground px-2 py-1.5 text-xs">{t("visualCopy")}</p>
          {isLoading ? (
            <DropdownMenuItem disabled>{t("loading")}</DropdownMenuItem>
          ) : error ? (
            <DropdownMenuItem
              onSelect={(event) => {
                event.preventDefault();
                void refetch();
              }}
            >
              {t("retry")}
            </DropdownMenuItem>
          ) : visuals.length ? (
            visuals.map((visual) => (
              <DropdownMenuItem
                key={visual.id}
                onSelect={() => preview.mutate(visual.id, { onSuccess: embed })}
              >
                <Shapes aria-hidden />
                <span className="truncate">{visual.title}</span>
              </DropdownMenuItem>
            ))
          ) : (
            <DropdownMenuItem disabled>{t("noVisuals")}</DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {can(Perm.artifactsView) && (
        <>
          <input
            type="file"
            accept=".docx"
            hidden
            aria-label={t("importDocx")}
            ref={picker}
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) upload.mutate(file, { onSuccess: insert });
            }}
          />
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                loading={upload.isPending || download.isPending}
              >
                <FileText aria-hidden />
                {t("docx")}
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
              <DropdownMenuItem onSelect={() => picker.current?.click()}>
                <FileUp aria-hidden />
                {t("importDocx")}
              </DropdownMenuItem>
              <DropdownMenuItem
                disabled={!content.trim()}
                onSelect={() => download.mutate(resolveText?.(content) ?? content)}
              >
                <FileDown aria-hidden />
                {t("exportDocx")}
              </DropdownMenuItem>
              <p className="text-muted-foreground px-2 py-1.5 text-xs">{t("conversion")}</p>
            </DropdownMenuContent>
          </DropdownMenu>
        </>
      )}
    </>
  );
}
