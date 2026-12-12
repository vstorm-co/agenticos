import { CalendarDays, ChartGantt, List, SquareKanban, type LucideIcon } from "lucide-react";
import { TableIcon } from "@/components/icons/product-icons";
import type { ViewKind } from "@/types/tables";

/** The icon each kind of view is shown by, on a table's view tabs and on the Tables home. */
export const VIEW_KIND_ICON: Record<ViewKind, LucideIcon> = {
  table: TableIcon,
  kanban: SquareKanban,
  list: List,
  calendar: CalendarDays,
  timeline: ChartGantt,
};
