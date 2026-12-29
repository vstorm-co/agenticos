"use client";

import { Spinner } from "@/components/ui/spinner";
import {
  Database,
  Layers,
  ChevronDown,
  Pencil,
  RefreshCw,
  SlidersHorizontal,
  Trash2,
  Upload,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { AddToAgent } from "@/components/agents/add-to-agent";
import { ShareResourceButton } from "@/components/sharing/share-resource-button";
import { PageHeader } from "@/components/dashboard/page-header";
import { useAudienceAccess } from "@/components/sharing/audience-chip";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { ROUTES } from "@/lib/constants";
import type { KnowledgeBase } from "@/types";

/**
 * A collection's name, what it is, and everything that can be done to it.
 *
 * Every write control follows the server's effective access to this base.
 * That is presentation and never enforcement - the routes behind these buttons
 * resolve access per row on the server - but offering a Viewer an action that
 * can only refuse is worse than not offering it.
 */
export function KBDetailHeader({
  kb,
  mayEdit,
  isLoading,
  isUploading,
  onRefresh,
  onEdit,
  onUploadWithSettings,
  onChooseFiles,
  onDelete,
  onGroupByName,
}: {
  kb: KnowledgeBase;
  mayEdit: boolean;
  isLoading: boolean;
  isUploading: boolean;
  onRefresh: () => void;
  /** Opens the edit dialog; the page owns the dialog and the call. */
  onEdit: () => void;
  /** Opens the departures for the next uploads only; the collection is unchanged. */
  onUploadWithSettings: () => void;
  onChooseFiles: () => void;
  /** Asks for the deletion; the page owns the confirmation and the call. */
  onDelete: () => void;
  /** Opens the rules that file documents together by name; absent where versions are off. */
  onGroupByName?: () => void;
}) {
  const t = useTranslations("pages.kb");
  const phone = usePhoneLayout();
  const tCommon = useTranslations("common");
  const tEditions = useTranslations("editions");
  const access = useAudienceAccess(kb.visibility ?? "private", kb.shared_groups);
  const upload = (
    <Button
      onClick={onChooseFiles}
      disabled={isUploading}
      className={phone ? "size-11" : "rounded-r-none"}
    >
      {isUploading ? <Spinner className="h-4 w-4" /> : <Upload className="h-4 w-4" />}
      <span className="max-md:sr-only">{isUploading ? t("uploading") : t("upload")}</span>
    </Button>
  );
  return (
    <PageHeader
      className="mb-4"
      breadcrumbs={[{ label: t("knowledgeBases"), href: ROUTES.RAG }, { label: kb.name }]}
      title={kb.name}
      phoneIcon={<Database />}
      access={access}
      description={kb.description}
      descriptionMode="summary"
      secondaryActions={
        <>
          {mayEdit && (
            <Button variant="outline" onClick={onEdit} data-tour="kb-edit">
              <Pencil className="h-4 w-4" />
              {tCommon("edit")}
            </Button>
          )}
          <AddToAgent resource={{ kind: "collection", id: kb.id }} name={kb.name} size="default" />
          <ShareResourceButton
            resourceType="collection"
            resourceId={kb.id}
            name={kb.name}
            canManage={mayEdit}
          />
        </>
      }
      // The rare actions. Settings is not here: the "How documents are read"
      // tab edits the same thing, beside what it shows.
      menu={[
        phone &&
          mayEdit && {
            kind: "item",
            label: t("uploadWithDifferentSettings"),
            icon: SlidersHorizontal,
            onSelect: onUploadWithSettings,
            disabled: isUploading,
          },
        mayEdit &&
          onGroupByName !== undefined && {
            kind: "item",
            label: tEditions("groupByName"),
            icon: Layers,
            onSelect: onGroupByName,
          },
        {
          kind: "item",
          label: t("refresh"),
          icon: RefreshCw,
          onSelect: onRefresh,
          disabled: isLoading,
        },
        // Not offered for the default collection, which
        // `KnowledgeBaseService.delete` refuses outright - it could only answer 400.
        // Its name and description stay editable.
        mayEdit &&
          !kb.is_default && {
            kind: "item",
            label: t("deleteKnowledgeBase"),
            icon: Trash2,
            onSelect: onDelete,
            destructive: true,
          },
      ]}
      actions={
        mayEdit &&
        (phone ? (
          upload
        ) : (
          <div data-split-button className="inline-flex items-stretch">
            {upload}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  size="icon"
                  disabled={isUploading}
                  className="border-primary-foreground/20 rounded-l-none border-l"
                  aria-label={t("uploadOptions")}
                >
                  <ChevronDown className="h-4 w-4" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem onSelect={onUploadWithSettings}>
                  <SlidersHorizontal className="h-4 w-4" />
                  {t("uploadWithDifferentSettings")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        ))
      }
    />
  );
}
