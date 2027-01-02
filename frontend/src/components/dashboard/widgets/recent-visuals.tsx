"use client";

import { Code2, GitBranch, Shapes } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { qk } from "@/lib/query-keys";
import { VisualFrame } from "@/components/chat/visual-frame";
import { PreviewSkeleton } from "@/components/ui/preview-skeleton";

import { ArtifactThumbnail } from "@/components/artifacts/artifact-thumbnail";
import { useRecentVisuals } from "@/hooks/use-recent-visuals";
import { ROUTES } from "@/lib/constants";
import { timeAgo } from "@/lib/utils";
import { getVisualPreview, visualThumbnailUrl, type VisualListItem } from "@/lib/visuals-api";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { seedPastel } from "@/lib/avatar-blob";
import { ThumbGrid } from "../primitives/thumb-grid";
import type { DashboardWidgetProps } from "./types";

/** How many a card shows: one row on a wide card. */
export const RECENT_VISUALS_SHOWN = 3;

const KIND_ICON = { svg: Shapes, mermaid: GitBranch, html: Code2 } as const;

/**
 * The drawings agents made for the caller lately - a diagram from this morning's
 * thread, the explainer someone asked for yesterday - each a tile that opens the
 * conversation it was drawn in.
 */
export function RecentVisualsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { visuals, isLoading, error, refetch } = useRecentVisuals(RECENT_VISUALS_SHOWN);

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options} bare>
      {isLoading ? (
        <WidgetSkeleton shape="thumb" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : visuals.length === 0 ? (
        <WidgetEmpty widget="recent-visuals" />
      ) : (
        <ThumbGrid
          thumbs={visuals.map((visual) => ({
            id: visual.id,
            href: `${ROUTES.CHAT}?id=${visual.conversation_id}`,
            title: visual.title,
            sub: timeAgo(visual.created_at, tTime, locale),
            tint: seedPastel(visual.id),
            picture: <VisualPicture visual={visual} />,
          }))}
        />
      )}
    </WidgetFrame>
  );
}

function VisualPicture({ visual }: { visual: VisualListItem }) {
  const [broken, setBroken] = useState(false);
  const Icon = KIND_ICON[visual.kind];
  // A page published since the drawing is the newer picture of the same thing.
  const live = !visual.has_thumbnail && visual.artifact_id !== null;
  const pictured = !live && (visual.has_thumbnail || visual.kind === "html");
  return (
    <span className="bg-card absolute inset-x-5 top-5 bottom-0 overflow-hidden rounded-t-lg">
      {live && visual.artifact_id !== null ? (
        <ArtifactThumbnail artifactId={visual.artifact_id} title={visual.title} />
      ) : pictured && !broken ? (
        // eslint-disable-next-line @next/next/no-img-element -- an authenticated endpoint next/image cannot fetch
        <img
          src={visualThumbnailUrl(visual.id)}
          alt=""
          onError={() => setBroken(true)}
          className="h-full w-full object-contain object-top"
        />
      ) : (
        <VisualPreviewFallback
          visual={visual}
          icon={<Icon className="text-muted-foreground size-7" aria-hidden />}
        />
      )}
    </span>
  );
}

function VisualPreviewFallback({
  visual,
  icon,
}: {
  visual: VisualListItem;
  icon: React.ReactNode;
}) {
  const [visible, setVisible] = useState(false);
  const [box, setBox] = useState<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!box) return;
    if (typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) setVisible(true);
      },
      { rootMargin: "240px" },
    );
    observer.observe(box);
    return () => observer.disconnect();
  }, [box]);
  const query = useQuery({
    queryKey: qk.visuals.preview(visual.id),
    queryFn: () => getVisualPreview(visual.id),
    enabled: visible,
    staleTime: Infinity,
    retry: false,
  });
  return (
    <div ref={setBox} className="pointer-events-none absolute inset-0" aria-hidden>
      {query.data ? (
        <div className="h-[400%] w-[400%] origin-top-left scale-25">
          <VisualFrame
            kind={query.data.kind}
            content={query.data.content}
            title={query.data.title}
            done
            height={360}
            fill
          />
        </div>
      ) : query.isError ? (
        <div className="flex h-full items-center justify-center">{icon}</div>
      ) : (
        <PreviewSkeleton />
      )}
    </div>
  );
}
