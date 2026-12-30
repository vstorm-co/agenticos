"use client";

import { Skeleton } from "@/components/ui/skeleton";
import { useState } from "react";
import { Brain, CheckCircle2, GitBranch, SlidersHorizontal } from "lucide-react";
import { useTranslations } from "next-intl";
import { ErrorState } from "@/components/states";
import { Badge, ListCard, ListCardEmpty, SearchInput } from "@/components/ui";
import { useMyClaims } from "@/hooks/use-my-claims";
import { CLAIMS_PAGE_SIZE, type MemoryClaimFilters } from "@/lib/memory-api";
import type { AgentUsage } from "@/types/agents";
import { ClaimDetail } from "./claim-detail";
import { MemoryPager, MemoryRow } from "./memory-list";
import { MemoryAgentAvatar } from "./memory-agent-avatar";

export function MyClaims({
  agents,
  canShare,
}: {
  agents: readonly AgentUsage[];
  canShare?: boolean;
}) {
  const t = useTranslations("pages.memory.claims");
  const view = useTranslations("pages.memory.browser");
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const filters: MemoryClaimFilters = { q: q.trim() };
  const { page, isLoading, error, skip, showPage, correct, retract } = useMyClaims(filters);
  const claim = page?.items.find((item) => item.id === selected);
  const narrowed = Boolean(q.trim());
  const reset = () => setQ("");
  return (
    <ListCard
      fill
      title={view("memories")}
      namedByPage
      contentClassName="p-0 max-md:pt-2"
      headerTour="my-claims"
      controls={
        <SearchInput
          phoneDock
          value={q}
          onChange={setQ}
          maxLength={200}
          placeholder={view("searchMemories")}
        />
      }
    >
      {isLoading ? (
        <MemoriesLoading />
      ) : error || !page ? (
        <ErrorState className="flex-1" />
      ) : page.items.length === 0 ? (
        <ListCardEmpty
          className="flex-1"
          onClearFilters={narrowed ? reset : undefined}
          icon={narrowed ? SlidersHorizontal : Brain}
          title={view(narrowed ? "noMatches" : "emptyMemories")}
          description={view(narrowed ? "tryFilters" : "emptyMemoriesHint")}
          {...(narrowed ? { cta: { label: view("clearFilters"), onClick: reset } } : {})}
        />
      ) : (
        <ul className="relative grid min-h-0 flex-1 content-start gap-3 overflow-auto overscroll-contain md:grid-cols-2 xl:grid-cols-3">
          {page.items.map((item) => (
            <MemoryRow
              key={item.id}
              title={item.statement}
              icon={
                item.kind === "decision"
                  ? GitBranch
                  : item.kind === "preference"
                    ? SlidersHorizontal
                    : CheckCircle2
              }
              iconLabel={view(
                `type.${item.kind === "fact" || item.kind === "preference" || item.kind === "decision" ? item.kind : "other"}`,
              )}
              muted={item.status !== "current" && item.status !== "disputed"}
              onOpen={() => setSelected(item.id)}
            >
              {/* Only what differs from a memory every agent of yours reads: the agent
                  it belongs to, or that it no longer applies. The icon says its kind. */}
              {item.scope !== "profile" && (
                <span className="inline-flex items-center gap-2">
                  <MemoryAgentAvatar agent={agents.find((agent) => agent.id === item.agent_id)} />
                  {item.agent_name ?? t("anAgent")}
                </span>
              )}
              {item.status !== "current" && (
                <Badge variant="outline" className="text-xs">
                  {t(`status.${item.status}`)}
                </Badge>
              )}
            </MemoryRow>
          ))}
        </ul>
      )}
      {page && !error && (
        <MemoryPager
          skip={skip}
          count={page.items.length}
          total={page.total}
          size={CLAIMS_PAGE_SIZE}
          onPage={showPage}
        />
      )}
      {claim && (
        <ClaimDetail
          key={claim.id}
          claim={claim}
          agent={agents.find((agent) => agent.id === claim.agent_id)}
          correct={correct}
          retract={retract}
          canShare={canShare}
          onClose={() => setSelected(null)}
        />
      )}
    </ListCard>
  );
}

function MemoriesLoading() {
  const t = useTranslations("states");
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label={t("loading")}
      className="grid flex-1 content-start gap-3 md:grid-cols-2 xl:grid-cols-3"
    >
      {[0, 1, 2, 3, 4, 5].map((card) => (
        <div
          key={card}
          aria-hidden="true"
          className="bg-card flex h-36 flex-col gap-3 rounded-2xl border p-5"
        >
          <Skeleton className="h-4 w-4/5" />
          <Skeleton className="h-4 w-1/2" />
          <Skeleton className="mt-auto h-3.5 w-20" />
        </div>
      ))}
    </div>
  );
}
