"use client";

import { useState } from "react";
import { Check, Copy, Download } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";
import { saveBlob } from "@/lib/file-access";

/** Export the one-time recovery display locally, without another credential request. */
export function RecoveryCodeActions({ codes }: { codes: readonly string[] }) {
  const t = useTranslations("auth.mfa");
  const common = useTranslations("common");
  const { copy, copied } = useCopyToClipboard();
  const [error, setError] = useState("");
  const text = `${codes.join("\n")}\n`;

  async function copyAll() {
    setError("");
    if (!(await copy(text))) setError(common("copyFailed"));
  }

  function download() {
    setError("");
    try {
      saveBlob(
        new Blob([text], { type: "text/plain;charset=utf-8" }),
        "agenticos-recovery-codes.txt",
      );
    } catch {
      setError(t("recoveryDownloadFailed"));
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" onClick={download}>
          <Download className="size-4" aria-hidden />
          {t("recoveryDownload")}
        </Button>
        <Button type="button" variant="outline" onClick={() => void copyAll()}>
          {copied && !error ? (
            <Check className="size-4" aria-hidden />
          ) : (
            <Copy className="size-4" aria-hidden />
          )}
          {t("recoveryCopyAll")}
        </Button>
      </div>
      <p role="status" className="text-muted-foreground text-sm">
        {copied && !error ? common("copied") : ""}
      </p>
      {error && (
        <p role="alert" className="text-destructive-ink text-sm">
          {error}
        </p>
      )}
    </div>
  );
}
