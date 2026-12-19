"use client";

import { useTranslations } from "next-intl";

import { Badge } from "@/components/ui";
import type { AppTaskStatus } from "@/types/app-task";

const VARIANT: Record<AppTaskStatus, "secondary" | "warning" | "success" | "destructive"> = {
  draft: "secondary",
  waiting_for_answers: "warning",
  queued: "secondary",
  running: "secondary",
  completed: "success",
  failed: "destructive",
  cancelled: "secondary",
};

/** Where a task stands overall, in its latest run's words. */
export function AppTaskStatusBadge({ status }: { status: AppTaskStatus }) {
  const t = useTranslations("artifacts.tasks.status");
  return <Badge variant={VARIANT[status]}>{t(status)}</Badge>;
}
