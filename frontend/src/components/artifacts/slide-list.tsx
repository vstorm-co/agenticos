"use client";

import { ArrowDown, ArrowUp, Copy, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  IconButton,
} from "@/components/ui";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import { MAX_PAGES, type SlidePage } from "@/types/artifact-slides";

import { Thumbnail } from "./slide-canvas";

export function SlideList({
  pages,
  active,
  onSelect,
  onOrder,
  onDuplicate,
  onDelete,
}: {
  pages: SlidePage[];
  active: SlidePage;
  onSelect: (page: SlidePage) => void;
  onOrder: (from: string, to: string) => void;
  onDuplicate: () => void;
  onDelete: () => void;
}) {
  const t = useTranslations("appSlides");
  const [deleting, setDeleting] = useState<string | null>(null);
  const [target, setTarget] = useState<string | null>(null);
  const index = pages.findIndex((page) => page.id === active.id);
  function shift(to: number) {
    const next = pages[to];
    if (next) onOrder(active.id, next.id);
  }
  return (
    <div className="flex min-w-0 items-center gap-2 sm:w-37 sm:flex-col sm:items-stretch">
      <ol
        aria-label={t("slides")}
        className="flex min-w-0 flex-1 gap-2 overflow-auto p-1 sm:max-h-[56vh] sm:flex-col"
      >
        {pages.map((page, i) => (
          <li key={page.id} className="w-24 shrink-0 sm:w-full">
            <button
              type="button"
              className={cn(
                "border-border relative block w-full cursor-grab rounded-lg border p-0.5 active:cursor-grabbing",
                active.id === page.id && "ring-foreground ring-2",
                target === page.id && "ring-brand ring-2",
              )}
              draggable
              aria-current={page.id === active.id ? "true" : undefined}
              aria-label={t("slide", { n: i + 1 })}
              onClick={() => onSelect(page)}
              onDragStart={(event) => {
                event.dataTransfer.setData("application/x-agenticos-slide", page.id);
                event.dataTransfer.effectAllowed = "move";
              }}
              onDragOver={(event) => {
                event.preventDefault();
                setTarget(page.id);
              }}
              onDrop={(event) => {
                event.preventDefault();
                setTarget(null);
                onOrder(event.dataTransfer.getData("application/x-agenticos-slide"), page.id);
              }}
              onDragEnd={() => setTarget(null)}
              onKeyDown={(event) => {
                if (!event.altKey) return;
                const next =
                  pages[i + (event.key === "ArrowUp" ? -1 : event.key === "ArrowDown" ? 1 : 0)];
                if (next && next !== page) {
                  event.preventDefault();
                  onOrder(page.id, next.id);
                }
              }}
            >
              <Thumbnail page={page} />
              <span className="absolute start-1.5 bottom-1.5 rounded bg-black/70 px-1 text-[10px] text-white tabular-nums">
                {i + 1}
              </span>
            </button>
          </li>
        ))}
      </ol>
      <div className="grid grid-cols-2 sm:grid-cols-4">
        <IconButton
          type="button"
          aria-label={t("earlier")}
          disabled={index === 0}
          onClick={() => shift(index - 1)}
        >
          <ArrowUp className="max-sm:-rotate-90" />
        </IconButton>
        <IconButton
          type="button"
          aria-label={t("later")}
          disabled={index === pages.length - 1}
          onClick={() => shift(index + 1)}
        >
          <ArrowDown className="max-sm:-rotate-90" />
        </IconButton>
        <IconButton
          type="button"
          aria-label={t("duplicate")}
          disabled={pages.length >= MAX_PAGES}
          onClick={onDuplicate}
        >
          <Copy />
        </IconButton>
        <IconButton
          type="button"
          aria-label={t("delete")}
          variant="destructive-ghost"
          disabled={pages.length === 1}
          onClick={() => setDeleting(active.id)}
        >
          <Trash2 />
        </IconButton>
      </div>
      <Dialog
        open={deleting === active.id}
        onOpenChange={(open) => {
          if (!open) setDeleting(null);
        }}
      >
        <DialogContent className={DIALOG_CONFIRM}>
          <DialogHeader>
            <DialogTitle>{t("delete")}</DialogTitle>
            <DialogDescription>{t("deleteQuestion", { n: index + 1 })}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setDeleting(null)}>
              {t("cancel")}
            </Button>
            <Button
              type="button"
              variant="destructive"
              onClick={() => {
                onDelete();
                setDeleting(null);
              }}
            >
              {t("delete")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
