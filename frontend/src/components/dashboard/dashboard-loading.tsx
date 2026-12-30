import { useTranslations } from "next-intl";
import { EMPTY_CARDS } from "@/lib/dashboard/next-steps";
import {
  ARRANGED_GRID_CLASS,
  SPAN_CLASS,
  type LayoutEntry,
  type SectionDef,
} from "@/lib/dashboard/layouts";
import { CARD_SURFACE } from "@/lib/dashboard/system";
import { cn } from "@/lib/utils";
import { WidgetOutline } from "./widget-outline";

/** The page's own cards at their own widths, before anything is known about them. */
export function DashboardLoading({ sections }: { sections: SectionDef[] }) {
  const t = useTranslations("states");
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label={t("loading")}
      data-dashboard-loading
      className={ARRANGED_GRID_CLASS}
    >
      {sections
        .flatMap((section) => section.entries)
        .map((entry, index) => (
          <CardShell key={index} entry={entry} />
        ))}
    </div>
  );
}

function CardShell({ entry }: { entry: LayoutEntry }) {
  return (
    <div
      aria-hidden
      data-ui-card
      className={cn(
        CARD_SURFACE,
        "@container/widget flex min-h-64 flex-col rounded-2xl p-5",
        SPAN_CLASS[entry.span],
      )}
    >
      <div className="flex flex-1 animate-pulse flex-col motion-reduce:animate-none">
        <span className="bg-foreground/[0.07] mb-4 block h-3.5 w-28 rounded" />
        <WidgetOutline shape={EMPTY_CARDS[entry.widget].shape ?? "list"} fade={false} />
      </div>
    </div>
  );
}
