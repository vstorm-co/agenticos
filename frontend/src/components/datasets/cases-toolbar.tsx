"use client";

import { Plus, Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";

/** Case creation belongs with the table, and stays discoverable after its first row. */
export function CasesToolbar({
  disabled = false,
  onAdd,
  onGenerate,
}: {
  disabled?: boolean;
  onAdd: () => void;
  onGenerate: () => void;
}) {
  const t = useTranslations("datasets");
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2" data-tour="datasets-case-tools">
      <Button
        data-phone-create
        data-tour="datasets-add-case"
        size="sm"
        variant="outline"
        disabled={disabled}
        onClick={onAdd}
      >
        <Plus className="size-4" />
        <span className="max-md:sr-only">{t("addCase")}</span>
      </Button>
      <Button
        size="sm"
        variant="outline"
        disabled={disabled}
        onClick={onGenerate}
        title={t("generateCases")}
        data-tour="datasets-generate-action"
      >
        <Sparkles className="size-4" aria-hidden />
        <span className="md:sr-only">{t("generateCases")}</span>
      </Button>
    </div>
  );
}
