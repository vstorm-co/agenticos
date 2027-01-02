"use client";

import { useRef, useState } from "react";
import { FileCheck2, Upload } from "lucide-react";
import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";

/**
 * The one place a dialog asks for a file: click it to browse or drop the file on it.
 * Once chosen the file stands there by name, and the same area replaces it.
 */
export function FilePickArea({
  label,
  accept,
  fileName,
  disabled = false,
  onFile,
}: {
  /** What to choose, and the kinds taken. */
  label: string;
  accept: string;
  fileName: string | null;
  disabled?: boolean;
  onFile: (file: File) => void;
}) {
  const t = useTranslations("ui");
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const Icon = fileName === null ? Upload : FileCheck2;
  return (
    <>
      <button
        type="button"
        disabled={disabled}
        onClick={() => input.current?.click()}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          const file = event.dataTransfer.files[0];
          if (file && !disabled) onFile(file);
        }}
        className={cn(
          "bg-muted/50 enabled:hover:bg-muted focus-visible:ring-ring flex min-h-52 w-full flex-col items-center justify-center gap-4 rounded-2xl px-6 py-8 text-center transition-colors outline-none focus-visible:ring-2 disabled:opacity-60",
          over && "bg-muted ring-foreground/40 ring-2",
        )}
      >
        <span className="bg-card text-foreground grid size-14 place-items-center rounded-2xl border">
          <Icon className="size-6" aria-hidden />
        </span>
        <span className="space-y-1">
          <span className="text-foreground block text-base font-medium wrap-anywhere">
            {fileName ?? label}
          </span>
          <span className="text-muted-foreground block text-sm">
            {t(fileName === null ? "dropFile" : "replaceFile")}
          </span>
        </span>
      </button>
      <input
        ref={input}
        type="file"
        disabled={disabled}
        accept={accept}
        className="sr-only"
        tabIndex={-1}
        aria-label={label}
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) onFile(file);
          // The same file, corrected on disk, can be chosen again.
          event.target.value = "";
        }}
      />
    </>
  );
}
