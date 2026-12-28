"use client";

import { toast } from "sonner";
import { Check, Copy } from "lucide-react";
import { useTranslations } from "next-intl";

import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";

/** A block of code with a button that copies it - a curl call, a base URL. */
export function CopyCode({ code }: { code: string }) {
  const t = useTranslations("common");
  const { copy: write, copied } = useCopyToClipboard(1500);

  async function copy() {
    if (!(await write(code))) toast.error(t("copyFailed"));
  }

  return (
    <div className="bg-muted relative min-w-0 rounded-lg max-md:grid max-md:grid-cols-[minmax(0,1fr)_auto] max-md:items-start max-md:gap-1 max-md:p-1.5">
      <pre className="overflow-x-auto px-3 py-2.5 pr-20 font-mono text-xs leading-relaxed whitespace-pre max-md:px-1.5 max-md:py-2 max-md:[overflow-wrap:anywhere] max-md:whitespace-pre-wrap">
        {code}
      </pre>
      <button
        type="button"
        onClick={copy}
        className="text-muted-foreground hover:text-foreground bg-background touch-hit absolute top-1.5 right-1.5 inline-flex h-7 touch-manipulation items-center gap-1 rounded-md border px-2 text-xs max-md:relative max-md:inset-auto max-md:min-h-11"
      >
        {copied ? (
          <Check className="h-3.5 w-3.5" aria-hidden />
        ) : (
          <Copy className="h-3.5 w-3.5" aria-hidden />
        )}
        {copied ? t("copied") : t("copy")}
      </button>
    </div>
  );
}
