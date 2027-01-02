"use client";

import { useTranslations } from "next-intl";

import { FileIcon } from "@/components/files/file-icon";
import type { UploadProgress } from "@/hooks/use-knowledge-bases";
import { documentFill, uploadFill } from "@/lib/document-fill";
import type { KBDocument } from "@/types";

import styles from "./row-fill.module.css";

/** How far a document has got, drawn over the row it is in. */
export function RowFill({ value }: { value: number }) {
  return (
    <span aria-hidden data-row-fill className={styles.fill}>
      <span style={{ transform: `scaleX(${value})` }} />
    </span>
  );
}

export function DocumentFill({ doc }: { doc: KBDocument }) {
  const value = documentFill(doc);
  return value === null ? null : <RowFill value={value} />;
}

/**
 * The files on their way, each already in the list it is going to.
 *
 * A share only while the browser reports one. Past 100 the bytes have arrived
 * and the server is still taking the file in, which is a different wait.
 */
export function UploadingRows({ uploads }: { uploads: UploadProgress[] }) {
  const t = useTranslations("pages.kb");
  if (uploads.length === 0) return null;
  return (
    <ul role="status" data-uploading-rows>
      {uploads.map((upload) => (
        <li
          key={upload.uploadId}
          className="relative flex min-h-14 items-center gap-2 overflow-hidden border-b px-4"
        >
          <RowFill value={uploadFill(upload.percent)} />
          <FileIcon name={upload.filename} className="size-5 shrink-0" />
          <span className="min-w-0 flex-1 truncate text-sm font-medium" title={upload.filename}>
            {upload.filename}
          </span>
          <span className="text-muted-foreground shrink-0 text-xs tabular-nums">
            {upload.percent === null
              ? t("uploading2")
              : upload.percent >= 100
                ? t("processing")
                : `${t("uploading2")} ${upload.percent}%`}
          </span>
        </li>
      ))}
    </ul>
  );
}
