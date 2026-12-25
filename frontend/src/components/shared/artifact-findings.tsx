"use client";

import { ShieldAlert } from "lucide-react";
import { useTranslations } from "next-intl";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui";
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
    <Alert variant="warning" className={className}>
      <ShieldAlert className="size-4" aria-hidden />
      <AlertTitle>{t("title", { count: scan.findings.length })}</AlertTitle>
      <AlertDescription className="space-y-2">
        <p>{t("intro")}</p>
        <ul className="max-h-48 space-y-1.5 overflow-auto">
          {scan.findings.map((finding, index) => (
            <li
              key={`${finding.location}-${finding.pattern}-${index}`}
              className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-xs"
            >
              <span className="text-foreground font-medium">{t(`threat.${finding.threat}`)}</span>
              <span className="text-muted-foreground font-mono break-all">{finding.location}</span>
              <code className="bg-muted/60 rounded px-1 py-0.5 font-mono break-all">
                {finding.excerpt}
              </code>
            </li>
          ))}
        </ul>
        {!scan.complete && <p className="text-xs">{t("incomplete")}</p>}
      </AlertDescription>
    </Alert>
  );
}
