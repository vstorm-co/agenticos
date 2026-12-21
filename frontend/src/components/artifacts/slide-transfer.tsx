"use client";

import { useMutation } from "@tanstack/react-query";
import { Download, Ellipsis, FileCode2, Upload } from "lucide-react";
import { useTranslations } from "next-intl";
import { useRef } from "react";
import { toast } from "sonner";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  IconButton,
} from "@/components/ui";
import { usePermissions } from "@/hooks/use-permissions";
import { exportPowerPoint, importPowerPoint } from "@/lib/artifact-slides-api";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { saveBlob } from "@/lib/file-access";
import type { SlideDeck } from "@/types/artifact-slides";
import { Perm } from "@/types/permissions";

import { serializeDeck } from "./slide-format";

// Do not embed private, expiring media URLs in an exported presentation.
function printable(deck: SlideDeck): SlideDeck {
  return {
    slides: deck.slides.map((page) => ({
      ...page,
      items: page.items.map((item) => {
        if (item.kind !== "file") return item;
        const { id, x, y, w, h, file } = item;
        return {
          id,
          x,
          y,
          w,
          h,
          kind: "text" as const,
          text: file.name,
          color: "#202638",
          size: 20,
          bold: false,
        };
      }),
    })),
  };
}

export function SlideTransfer({
  deck,
  preview,
  onImport,
}: {
  deck: SlideDeck;
  preview: SlideDeck;
  onImport: (deck: SlideDeck) => void;
}) {
  const t = useTranslations("appSlides");
  const { can } = usePermissions();
  const canConvert = can(Perm.artifactsView);
  const input = useRef<HTMLInputElement>(null);
  const incoming = useMutation({
    networkMode: "always",
    gcTime: 0,
    mutationFn: importPowerPoint,
    onError: () => toast.error(t("importFailed")),
    retry: false,
  });
  const outgoing = useMutation({
    mutationFn: exportPowerPoint,
    networkMode: "always",
    gcTime: 0,
    onError: () => toast.error(t("exportFailed")),
    retry: false,
  });
  const busy = incoming.isPending || outgoing.isPending;
  const unresolved = preview.slides.some((page) =>
    page.items.some(
      (item) =>
        item.kind === "chart" && item.points.some((point) => typeof point.value === "string"),
    ),
  );
  return (
    <>
      {canConvert && (
        <input
          ref={input}
          hidden
          type="file"
          accept=".pptx"
          aria-label={t("import")}
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) incoming.mutate(file);
          }}
        />
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <IconButton
            type="button"
            aria-label={t("files")}
            loading={busy}
            size="icon"
            variant="outline"
          >
            <Ellipsis />
          </IconButton>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {canConvert && (
            <>
              <DropdownMenuItem onSelect={() => input.current?.click()}>
                <Upload />
                {t("import")}
              </DropdownMenuItem>
              <DropdownMenuItem
                onSelect={() => {
                  if (unresolved) toast.error(t("missingData"));
                  else outgoing.mutate(printable(preview));
                }}
              >
                <Download />
                {t("export")}
              </DropdownMenuItem>
            </>
          )}
          <DropdownMenuItem
            onSelect={() =>
              saveBlob(new Blob([serializeDeck(deck)], { type: "text/html" }), "template.html")
            }
          >
            <FileCode2 />
            {t("downloadTemplate")}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog
        open={canConvert && Boolean(incoming.data)}
        onOpenChange={(open) => {
          if (!open) incoming.reset();
        }}
      >
        <DialogContent className={DIALOG_CONFIRM}>
          <DialogHeader>
            <DialogTitle>{t("replace")}</DialogTitle>
            <DialogDescription>{t("limits")}</DialogDescription>
          </DialogHeader>
          {incoming.data && (
            <p className="text-sm">
              {t("report", {
                count: incoming.data.deck.slides.length,
                skipped: incoming.data.skipped,
              })}
            </p>
          )}
          <DialogFooter>
            <Button variant="outline" type="button" onClick={() => incoming.reset()}>
              {t("cancel")}
            </Button>
            <Button
              type="button"
              onClick={() => {
                if (incoming.data) {
                  onImport(incoming.data.deck);
                  incoming.reset();
                }
              }}
            >
              {t("import")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
