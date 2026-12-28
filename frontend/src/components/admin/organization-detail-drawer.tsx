"use client";

import { Copy, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { EntityAvatar } from "@/components/ui/entity-avatar";
import {
  Badge,
  DetailList,
  DetailRow,
  DetailSection,
  Sheet,
  SheetClose,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui";
import { useAdminOrganizationDetail } from "@/hooks";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { formatDate } from "@/lib/utils";

/**
 * One tenant beside the organizations list, as a user opens beside the users list
 * (#1245): metadata only - owner, size, budget and members - because the tenant
 * boundary keeps its agents, conversations and secrets to the tenant. The read is
 * app-admin-only and audited, so it runs only while the drawer is open.
 */
export function OrganizationDetailDrawer({
  organizationId,
  open,
  onOpenChange,
}: {
  organizationId: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("pages.admin");
  const tErrors = useTranslations("errors");
  const tRoles = useTranslations("dashboard.widgets.members.roles");
  const locale = useLocale();
  const { organization, isLoading, error } = useAdminOrganizationDetail(organizationId ?? "", {
    enabled: open && organizationId !== null,
  });
  // A tenant deleted between the list loading and this open is a 404, not a
  // failure to answer - so it gets the "not found" state, not the generic error.
  const notFound = error instanceof ApiError && error.status === 404;
  const copyId = async (id: string) => {
    try {
      await navigator.clipboard.writeText(id);
      toast.success(t("organizationIdCopied"));
    } catch {
      toast.error(t("organizationIdCopyFailed"));
    }
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="bg-background w-full sm:max-w-xl">
        <SheetHeader className="bg-card px-5 py-4">
          <SheetTitle className="flex min-w-0 items-center gap-3 text-base">
            <EntityAvatar
              seed={organizationId ?? "organization"}
              name={organization?.name ?? t("organization")}
              className="size-10 shrink-0 text-sm"
              ariaHidden
            />
            <span className="min-w-0">
              <span className="text-foreground block truncate">
                {organization?.name ?? t("organization")}
              </span>
              {organization && (
                <span className="text-muted-foreground block truncate text-xs font-normal">
                  {organization.slug}
                </span>
              )}
            </span>
          </SheetTitle>
          <SheetClose onClick={() => onOpenChange(false)} />
        </SheetHeader>
        <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto p-4 sm:p-5">
          {isLoading ? (
            <LoadingState variant="skeleton-list" rows={4} />
          ) : notFound || (!error && !organization) ? (
            <EmptyState title={t("orgNotFound")} description={t("orgNotFoundHint")} />
          ) : error || !organization ? (
            <ErrorState
              title={t("orgDetailCouldNotBeRead")}
              description={getErrorMessage(error, tErrors, t("orgDetailCouldNotBeRead"))}
            />
          ) : (
            <>
              {organization.is_personal && (
                <Badge variant="outline" className="text-xs">
                  {t("personal")}
                </Badge>
              )}
              <DetailList className={organization.is_personal ? "mt-4" : undefined}>
                <DetailRow label={t("owner")}>{organization.owner_email ?? t("noOwner")}</DetailRow>
                <DetailRow label={t("members")}>
                  <span className="tabular-nums">{organization.member_count}</span>
                </DetailRow>
                <DetailRow label={t("agents")}>
                  <span className="tabular-nums">{organization.agent_count}</span>
                </DetailRow>
                <DetailRow label={t("monthlyBudgetUsd")}>
                  <span className="tabular-nums">
                    {organization.monthly_budget_usd === null
                      ? t("noBudget")
                      : Number(organization.monthly_budget_usd).toFixed(2)}
                  </span>
                </DetailRow>
                <DetailRow label={t("created")}>
                  {formatDate(organization.created_at, locale)}
                </DetailRow>
                <DetailRow label={t("organizationId")}>
                  <span className="min-w-0 max-md:font-mono md:truncate">{organization.id}</span>
                  <button
                    type="button"
                    onClick={() => void copyId(organization.id)}
                    className="text-muted-foreground hover:text-foreground inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md transition-colors"
                    aria-label={t("copyOrganizationId")}
                    title={t("copyOrganizationId")}
                  >
                    <Copy className="h-3 w-3" aria-hidden />
                  </button>
                </DetailRow>
              </DetailList>

              <DetailSection title={t("members")} icon={Users}>
                {organization.members.length === 0 ? (
                  <p className="text-muted-foreground text-xs">{t("noMembers")}</p>
                ) : (
                  <>
                    <ul className="space-y-1">
                      {organization.members.map((member) => (
                        <li
                          key={member.user_id}
                          className="border-border bg-card flex items-center gap-3 rounded-lg border px-3 py-2"
                        >
                          <EntityAvatar
                            seed={member.user_id}
                            name={member.name ?? member.email}
                            imageSrc={`/api/users/avatar/${member.user_id}`}
                            className="size-7 shrink-0 text-[11px]"
                            ariaHidden
                          />
                          <span className="min-w-0 flex-1">
                            <span className="text-foreground block truncate text-sm">
                              {member.name ?? member.email}
                            </span>
                            {member.name && (
                              <span className="text-muted-foreground block truncate text-xs">
                                {member.email}
                              </span>
                            )}
                          </span>
                          <span className="text-muted-foreground shrink-0 text-xs">
                            {tRoles(member.role)}
                          </span>
                        </li>
                      ))}
                    </ul>
                    {organization.member_count > organization.members.length && (
                      <p className="text-muted-foreground mt-2 text-xs">
                        {t("membersTruncated", {
                          shown: organization.members.length,
                          total: organization.member_count,
                        })}
                      </p>
                    )}
                  </>
                )}
              </DetailSection>
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
