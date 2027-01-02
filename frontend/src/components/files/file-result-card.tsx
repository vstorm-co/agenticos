"use client";

import { Spinner } from "@/components/ui/spinner";
import { useState } from "react";
import { Download, FileX2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { PREVIEW_CARD_ACTION, PreviewCard } from "@/components/ui/preview-card";
import { useFileActions } from "@/hooks";
import type { FileAccess } from "@/lib/file-access";
import { cn } from "@/lib/utils";
import { FileIcon } from "./file-icon";
import { FileViewer, type ViewerFile, type ViewerNavigation } from "./file-viewer";

export interface FilePreview {
  file: ViewerFile;
  access: FileAccess;
}

/** A host that can keep the file open beside the content that produced it. */
export interface FilePanel {
  id: string;
  active: boolean;
  current: FilePreview | null;
  navigation?: ViewerNavigation;
  open: (preview: FilePreview, from: HTMLElement, group?: FilePreview[]) => void;
  back: () => void;
  close: () => void;
}

interface FileResultProps {
  file: ViewerFile;
  detail: string;
  access: FileAccess | null;
  panel?: FilePanel | null;
  checking?: boolean;
  missing?: boolean;
}

export function FileResultCard({
  file,
  detail,
  access,
  panel,
  checking,
  missing,
}: FileResultProps) {
  const t = useTranslations("chat");
  const expanded = !!(
    panel?.active &&
    panel.current &&
    access &&
    JSON.stringify(panel.current.access.textKey) === JSON.stringify(access.textKey)
  );
  const icon = missing ? (
    <FileX2 className="size-4" aria-hidden />
  ) : (
    <FileIcon name={file.name} className="size-[18px]" />
  );
  const actions = checking ? (
    <Spinner
      aria-hidden
      className="text-muted-foreground mx-2 size-4 shrink-0 motion-safe:animate-spin"
    />
  ) : (
    access && (
      <FileResultActions
        key={JSON.stringify(access.textKey)}
        file={file}
        access={access}
        docked={!!panel}
      />
    )
  );

  if (panel) {
    return (
      <PreviewCard
        title={file.name}
        detail={detail}
        icon={icon}
        preview={
          access
            ? {
                label: t("openFile", { name: file.name }),
                expanded,
                controls: panel.id,
                onClick: (event) =>
                  expanded ? panel.close() : panel.open({ file, access }, event.currentTarget),
              }
            : undefined
        }
      >
        {actions}
      </PreviewCard>
    );
  }

  return (
    <div className="border-foreground/12 flex items-center gap-3 rounded-xl border p-3">
      <span className="bg-foreground/5 text-foreground/60 flex size-9 shrink-0 items-center justify-center rounded-lg">
        {icon}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium">{file.name}</span>
        <span className="text-muted-foreground block truncate text-xs">{detail}</span>
      </span>
      {actions}
    </div>
  );
}

function FileResultActions({ file, access, docked }: FilePreview & { docked: boolean }) {
  const t = useTranslations("files");
  const common = useTranslations("common");
  const [opened, setOpened] = useState(false);
  const { download, error } = useFileActions(access);
  return (
    <>
      {error !== null && (
        <span role="alert" className="text-destructive-ink max-w-[40%] text-xs">
          {error}
        </span>
      )}
      {!docked && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-7 text-xs"
          onClick={() => setOpened(true)}
        >
          {t("open")}
        </Button>
      )}
      <button
        type="button"
        className={cn(PREVIEW_CARD_ACTION, "relative z-10")}
        aria-label={common("downloadNamed", { name: file.name })}
        title={t("download")}
        onClick={download}
      >
        <Download className="size-4" aria-hidden />
        <span className={docked ? "sr-only md:@sm:not-sr-only" : undefined}>{t("download")}</span>
      </button>
      {opened && !docked && (
        <FileViewer file={file} access={access} onClose={() => setOpened(false)} />
      )}
    </>
  );
}
