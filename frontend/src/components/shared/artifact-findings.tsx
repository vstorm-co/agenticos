"use client";

import { ShieldAlert } from "lucide-react";
import { useTranslations } from "next-intl";
import { Alert, AlertDescription } from "@/components/ui";
import { NativeDisclosure } from "@/components/ui/native-disclosure";
import { cn } from "@/lib/utils";
import type { ArtifactScan } from "@/types/artifact-scan";

/**
 * Text in a skill or a context file that matches an attack pattern, for the
 * person about to import, edit or apply it. Draws nothing when there is no scan -
 * which is what a reader who may not edit receives - or a complete one with no
 * finding. A scan that stopped early says so even when it found nothing.
 */
export function ArtifactFindings({
  scan,
  className,
}: {
  scan: ArtifactScan | null | undefined;
  className?: string;
}) {
  const t = useTranslations("artifactFindings");
  if (!scan || (scan.complete && scan.findings.length === 0)) return null;
  if (scan.findings.length === 0) {
    return (
      <Alert variant="warning" className={className}>
        <ShieldAlert className="size-4" aria-hidden />
        <AlertDescription>{t("incomplete")}</AlertDescription>
      </Alert>
    );
  }
  return (
    // Folded: it is a note beside the text being read, not the page's subject.
    <NativeDisclosure className={cn("text-sm", className)}>
      <summary>
        <span className="inline-flex items-center gap-2">
          <ShieldAlert className="text-warning size-4 shrink-0" aria-hidden />
          {t("title", { count: scan.findings.length })}
        </span>
      </summary>
      <div className="text-muted-foreground max-h-56 space-y-3 overflow-auto pt-1 pb-3">
        <p>{t("intro")}</p>
        <ul className="space-y-2">
          {scan.findings.map((finding, index) => (
            <li
              key={`${finding.location}-${finding.pattern}-${index}`}
              className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-xs"
            >
              <span className="text-foreground font-medium">{t(`threat.${finding.threat}`)}</span>
              <span className="font-mono break-all">{finding.location}</span>
              <code className="bg-muted rounded px-1 py-0.5 font-mono break-all">
                {finding.excerpt}
              </code>
            </li>
          ))}
        </ul>
        {!scan.complete && <p className="text-xs">{t("incomplete")}</p>}
      </div>
    </NativeDisclosure>
  );
}
