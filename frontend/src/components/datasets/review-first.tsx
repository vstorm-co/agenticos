"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { AgentFace } from "@/components/dashboard/agent-face";
import { Button, Card } from "@/components/ui";
import { useReviewQueue } from "@/hooks/use-scoring";
import { ROUTES } from "@/lib/constants";
import { busiestDataset, waitingIn } from "@/lib/dataset-review";

/** What reading one answer and deciding on it takes, to say how long the queue is. */
const SECONDS_EACH = 20;

/**
 * The one thing on the datasets page that needs a person, over the list: how many
 * answers wait, how long that takes, and one button into the fullest queue the
 * reader may decide. Nothing at all while none waits.
 */
export function ReviewFirst() {
  const t = useTranslations("datasets.reviewFirst");
  const { scores, datasets } = useReviewQueue({ limit: 1 });
  const mine = datasets.filter((dataset) => dataset.can_edit);
  const count = mine.reduce((sum, dataset) => sum + waitingIn(dataset), 0);
  const busiest = busiestDataset(mine);
  if (busiest === undefined || count === 0) return null;
  const agentId = scores[0]?.agent_id;
  return (
    <Card className="flex shrink-0 flex-row flex-wrap items-center gap-4 rounded-2xl p-4 sm:p-5">
      {agentId && <AgentFace agentId={agentId} mood="waiting" className="size-12" />}
      <div className="min-w-0 flex-1">
        <p className="text-base font-semibold">{t("title", { count })}</p>
        <p className="text-muted-foreground text-sm">
          {t("time", { minutes: Math.ceil((count * SECONDS_EACH) / 60) })}
        </p>
      </div>
      <Button asChild className="max-sm:w-full">
        <Link href={`${ROUTES.DATASET_DETAIL(busiest.dataset_id)}?tab=review`}>{t("start")}</Link>
      </Button>
    </Card>
  );
}
