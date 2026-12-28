"use client";

import { Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { useAskAgenticOS } from "@/hooks/use-ask-agenticos";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";

/** Describe the agent to AgenticOS in a new chat, rather than filling the form. */
export function DescribeWithAgenticOS({ onAsked }: { onAsked: () => void }) {
  const t = useTranslations("authoring.describe");
  const { can } = usePermissions();
  const ask = useAskAgenticOS();
  if (!can(Perm.agentsRun)) return null;

  return (
    <Button
      data-dialog-alternative
      variant="ghost"
      onClick={() => {
        onAsked();
        ask(t("ask"));
      }}
    >
      <Sparkles aria-hidden />
      {t("open", { name: "AgenticOS" })}
    </Button>
  );
}
