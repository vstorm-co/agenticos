"use client";

import type { ComponentProps } from "react";
import { FileQuestion, LockKeyhole } from "lucide-react";
import { useTranslations } from "next-intl";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useOrganizationList } from "@/hooks/use-organizations";
import { ROUTES } from "@/lib/constants";
import { EmptyState } from "./empty-state";

/** A deliberately ambiguous missing/private resource, with a way back and a tenant hint. */
export function ResourceUnavailable({
  back,
  label,
  retry,
}: {
  back: string;
  label: string;
  retry?: { label: string; onClick: () => void };
}) {
  const t = useTranslations("ui.resourceUnavailable");
  const { data: organizations = [] } = useOrganizationList();
  // The tenant hint belongs with the explanation, above the way out: under
  // the button it read as an afterthought nobody got to.
  const description =
    organizations.length > 1 ? `${t("description")} ${t("switchOrganization")}` : t("description");
  return (
    <UnavailableFrame
      icon={LockKeyhole}
      title={t("title")}
      description={description}
      cta={{ label, href: back }}
      secondaryCta={retry}
    />
  );
}

/**
 * A console address that matches no page, drawn inside the app like any other
 * page that has nothing to show: the navigation stays, and the way out is the
 * Overview the sidebar names.
 */
export function PageNotFound() {
  const t = useTranslations("ui.pageNotFound");
  const tNav = useTranslations("nav");
  const tLayout = useTranslations("layout");
  const router = useRouter();
  return (
    <UnavailableFrame
      icon={FileQuestion}
      title={t("title")}
      description={t("description")}
      cta={{ label: tNav("dashboard"), href: ROUTES.DASHBOARD }}
      secondaryCta={{ label: tLayout("goBack"), onClick: () => router.back() }}
    />
  );
}

function UnavailableFrame(props: ComponentProps<typeof EmptyState>) {
  return (
    <div className="border-border bg-card flex min-h-0 w-full flex-1 flex-col items-center justify-center rounded-xl border px-5 py-8">
      <EmptyState className="border-0 bg-transparent p-0 sm:p-0" {...props} />
    </div>
  );
}

/** A deep link keeps its destination visible while explaining the permission it needs. */
export function RunsPermissionNotice() {
  const t = useTranslations("ui.resourceUnavailable");
  return <EmptyState icon={LockKeyhole} title={t("runsTitle")} description={t("runsPermission")} />;
}
