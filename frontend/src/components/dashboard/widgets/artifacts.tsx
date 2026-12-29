"use client";

import { useLocale, useTranslations } from "next-intl";

import { ArtifactThumbnail, PageSketch } from "@/components/artifacts/artifact-thumbnail";
import { useArtifacts } from "@/hooks/use-artifacts";
import { seedPastel } from "@/lib/avatar-blob";
import { ROUTES } from "@/lib/constants";
import { timeAgo } from "@/lib/utils";
import { ThumbGrid } from "../primitives/thumb-grid";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** The apps published last that the caller may open, as the pages they are. */
export function ArtifactsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.artifacts");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { artifacts, isLoading, error, refetch } = useArtifacts({ limit: 3 });

  return (
    <WidgetFrame title={title} seeAll={seeAll} seeAllLabel={t("all")} options={options} bare>
      {isLoading ? (
        <WidgetSkeleton shape="thumb" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : artifacts.length === 0 ? (
        <WidgetEmpty widget="artifacts" />
      ) : (
        <ThumbGrid
          next="artifacts"
          thumbs={artifacts.map((artifact) => ({
            id: artifact.id,
            href: ROUTES.ARTIFACT_DETAIL(artifact.id),
            title: artifact.title,
            sub: timeAgo(artifact.published_at, tTime, locale),
            tint: seedPastel(artifact.id),
            picture: (
              <span className="bg-card absolute inset-x-5 top-5 bottom-0 overflow-hidden rounded-t-lg">
                {artifact.current_version ? (
                  <ArtifactThumbnail
                    artifactId={artifact.id}
                    title={artifact.title}
                    versionId={artifact.current_version.id}
                  />
                ) : (
                  <PageSketch />
                )}
              </span>
            ),
          }))}
        />
      )}
    </WidgetFrame>
  );
}
