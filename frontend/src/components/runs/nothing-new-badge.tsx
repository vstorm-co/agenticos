import { useTranslations } from "next-intl";

import { Badge } from "@/components/ui";

/** "Nothing new": marks a watch's check that had nothing for anybody, beside its status. */
export function NothingNewBadge({ foundNothing }: { foundNothing?: boolean }) {
  const t = useTranslations("pages.runs");
  if (!foundNothing) return null;
  return (
    <Badge variant="outline" className="text-muted-foreground whitespace-nowrap">
      {t("nothingNew")}
    </Badge>
  );
}
