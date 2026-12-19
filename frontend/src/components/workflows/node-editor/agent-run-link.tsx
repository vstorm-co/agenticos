"use client";

import Link from "next/link";
import { ExternalLink } from "lucide-react";
import { useTranslations } from "next-intl";

import { CopyButton } from "@/components/chat/copy-button";
import { Button } from "@/components/ui";
import type { StepData } from "@/lib/workflows/step-data";

/**
 * For a step of a run that started an agent run: a way to open it, and on a
 * failure the step's own id in the run, to quote when asking about it.
 */
export function AgentRunLink({ data }: { data: StepData | undefined }) {
  const t = useTranslations("workflows");
  if (!data?.agentRunId) return null;
  const failed = data.error !== null && data.nodeRunId !== undefined;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1 text-xs">
      <Button asChild size="sm" variant="outline">
        <Link href={`/runs?run=${encodeURIComponent(data.agentRunId)}`}>
          <ExternalLink aria-hidden="true" className="size-3.5" />
          {t("stepOpenAgentRun")}
        </Link>
      </Button>
      {failed && (
        <span className="text-muted-foreground inline-flex items-center gap-1">
          {t("stepErrorReference")}
          <code className="font-mono">{data.nodeRunId}</code>
          <CopyButton
            text={data.nodeRunId as string}
            label={t("stepErrorReferenceCopy")}
            className="opacity-100"
          />
        </span>
      )}
    </div>
  );
}
