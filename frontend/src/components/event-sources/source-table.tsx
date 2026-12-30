"use client";

import { RowActions } from "@/components/ui/row-actions";
import { PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { PhoneResourceDetails, PhoneTableDetails } from "@/components/ui/phone-resource-details";

import {
  Building2,
  Lock,
  KeyRound,
  Pause,
  Pencil,
  Play,
  Radio,
  Trash2,
  UserPlus,
  Webhook,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";
import { CopyButton } from "@/components/chat/copy-button";
import { AccessLabel } from "@/components/sharing/access-label";
import { ShareResourceDialog } from "@/components/sharing/share-resource-button";
import {
  Button,
  ConfirmDialog,
  DataTable,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DropdownMenuItem,
  DropdownMenuSeparator,
  StatusText,
  StatusToneDot,
  type Column,
} from "@/components/ui";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { useEventSourceUsage, useEventSourceWrites } from "@/hooks/use-event-sources";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_CONFIRM, DIALOG_FORM } from "@/lib/dialog-sizes";
import type { EventSource, SourceCredentials } from "@/lib/event-sources-api";
import { cn } from "@/lib/utils";
import { SourceCredentialsFields } from "./source-form";
import { SourceDeliveries } from "./source-deliveries";
import { SourceSubscribers } from "./source-subscribers";
import { LiveSample } from "./live-sample";

export function SourceTable({
  rows,
  loading,
  empty,
  error,
  onEdit,
}: {
  rows: EventSource[] | undefined;
  loading: boolean;
  empty: ReactNode;
  error: ReactNode;
  onEdit: (source: EventSource) => void;
}) {
  const t = useTranslations("eventSources");
  const workflows = useTranslations("pages.workflows");
  const columns: Column<EventSource>[] = [
    {
      key: "name",
      kind: "text",
      value: (source) => source.name,
      header: t("name"),
      className: "w-[20%] @max-md/table:w-full",
      cell: (source) => (
        <div className="flex min-w-0 items-center gap-3">
          {source.provider === "webhook" ? (
            <Webhook className="text-muted-foreground size-5 shrink-0" aria-hidden />
          ) : (
            <ProviderIcon provider={source.provider} brand={source.provider} />
          )}
          <div className="min-w-0">
            <h2 className="truncate font-medium" title={source.name}>
              {source.name}
            </h2>
            <p className="text-muted-foreground text-xs">{t(`providers.${source.provider}`)}</p>
          </div>
        </div>
      ),
    },
    {
      key: "status",
      kind: "status",
      order: ["paused", "active"],
      value: (source) => (source.is_active ? "active" : "paused"),
      optionLabel: (value) => t(value === "active" ? "active" : "paused"),
      optionIcon: (value) => <StatusToneDot tone={value === "active" ? "success" : "neutral"} />,
      header: t("status"),
      className: "@md/table:w-[10%]",
      cell: (source) => (
        <StatusText tone={source.is_active ? "success" : "neutral"}>
          {t(source.is_active ? "active" : "paused")}
        </StatusText>
      ),
    },
    {
      key: "visibility",
      kind: "choice",
      value: (source) => source.visibility,
      optionLabel: (value) => t(value === "private" ? "private" : "organization"),
      header: t("visibility"),
      className: "@md/table:w-[14%]",
      cell: (source) => (
        <AccessLabel
          icon={source.visibility === "private" ? Lock : Building2}
          label={t(source.visibility === "private" ? "private" : "organization")}
        />
      ),
    },
    {
      key: "endpoint",
      kind: "text",
      value: (source) => source.webhook_url,
      header: t("liveUrl"),
      className: "@md/table:w-[20%] @max-md/table:w-full",
      cell: (source) => (
        <div className="flex min-w-0 items-center gap-1">
          <code
            className="text-muted-foreground min-w-0 truncate text-xs"
            title={source.webhook_url}
          >
            {source.webhook_url}
          </code>
          <CopyButton
            text={source.webhook_url}
            label={workflows("copyNamed", { name: t("liveUrl") })}
            className="shrink-0 opacity-100"
          />
        </div>
      ),
    },
    {
      key: "activity",
      header: t("activity"),
      className: "@max-md/table:w-full",
      cell: (source) => (
        <div className="-ms-2 flex items-center gap-1">
          <SourceDeliveries source={source} />
          <SourceSubscribers source={source} />
        </div>
      ),
    },
    {
      key: "actions",
      header: <span className="sr-only">{t("actions")}</span>,
      align: "right",
      className: "px-2 sm:px-2 @md/table:w-40 @max-md/table:w-full",
      cell: (source) => <SourceActions source={source} onEdit={() => onEdit(source)} />,
    },
  ];
  return (
    <DataTable
      columns={columns}
      phoneRow={(source) => (
        <PhoneResourceDetails
          name={source.name}
          avatar={
            <PhoneResourceIcon>
              {source.provider === "webhook" ? (
                <Webhook />
              ) : (
                <ProviderIcon provider={source.provider} brand={source.provider} />
              )}
            </PhoneResourceIcon>
          }
          access={
            source.visibility === "private"
              ? { icon: Lock, label: t("private") }
              : { icon: Building2, label: t("organization") }
          }
          subtitle={source.is_active ? t(`providers.${source.provider}`) : t("paused")}
        >
          <PhoneTableDetails row={source} columns={columns} />
        </PhoneResourceDetails>
      )}
      rows={rows}
      loading={loading}
      getRowKey={(source) => source.id}
      empty={empty}
      error={error}
      className="@md/table:[&_table]:min-w-[48rem] @md/table:[&_table]:table-fixed"
      stackOnNarrow
      fillHeight
      pageList
    />
  );
}

function SourceActions({ source, onEdit }: { source: EventSource; onEdit: () => void }) {
  const t = useTranslations("eventSources");
  const common = useTranslations("common");
  const writes = useEventSourceWrites();
  const sharing = useTranslations("sharing");
  const [dialog, setDialog] = useState<"listen" | "share" | "replace" | "delete" | null>(null);
  const close = () => setDialog(null);

  return (
    <>
      <RowActions
        name={source.name}
        actions={[
          source.can_use && {
            key: "listen",
            label: t("listen"),
            icon: Radio,
            onSelect: () => setDialog("listen"),
          },
          source.can_edit && {
            key: "share",
            label: sharing("share"),
            icon: UserPlus,
            onSelect: () => setDialog("share"),
          },
          source.can_edit && {
            key: "edit",
            label: common("edit"),
            icon: Pencil,
            onSelect: onEdit,
          },
        ]}
      >
        {source.can_edit && (
          <SourceActionItems
            source={source}
            writes={writes}
            onReplace={() => setDialog("replace")}
            onDelete={() => setDialog("delete")}
          />
        )}
      </RowActions>
      <ShareResourceDialog
        open={dialog === "share"}
        onOpenChange={(open) => !open && close()}
        resourceType="event_source"
        resourceId={source.id}
        name={source.name}
        canManage
      />
      {dialog === "listen" && (
        <Dialog open onOpenChange={(open) => !open && close()}>
          <DialogContent className={cn(DIALOG_FORM, DIALOG_COLUMN)}>
            <DialogHeader>
              <DialogTitle>{t("listenTo", { name: source.name })}</DialogTitle>
            </DialogHeader>
            <div className={DIALOG_BODY}>
              <LiveSample sourceId={source.id} />
            </div>
          </DialogContent>
        </Dialog>
      )}
      {dialog === "replace" && <ReplaceCredentialsDialog source={source} onClose={close} />}
      {dialog === "delete" && (
        <ConfirmDialog
          open
          onOpenChange={(open) => !open && close()}
          title={common("deleteNamedConfirm", { name: source.name })}
          confirmLabel={t("confirmDelete")}
          destructive
          loading={writes.remove.isPending}
          onConfirm={() => writes.remove.mutate(source.id, { onSuccess: close })}
        />
      )}
    </>
  );
}

function ReplaceCredentialsDialog({
  source,
  onClose,
}: {
  source: EventSource;
  onClose: () => void;
}) {
  const t = useTranslations("eventSources");
  const { credentials: replacement } = useEventSourceWrites();
  const [credentials, setCredentials] = useState<SourceCredentials>({});
  const method = source.auth.method;
  const ready = !!credentials.vault_secret_id;
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        className={cn(DIALOG_CONFIRM, DIALOG_COLUMN)}
        dismissible={!replacement.isPending}
      >
        <DialogHeader>
          <DialogTitle>{t("replaceCredentials")}</DialogTitle>
          <DialogDescription>{source.name}</DialogDescription>
        </DialogHeader>
        <div className={DIALOG_BODY}>
          <fieldset disabled={replacement.isPending}>
            <SourceCredentialsFields
              method={method}
              value={credentials}
              onChange={setCredentials}
            />
          </fieldset>
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={replacement.isPending} onClick={onClose}>
            {t("cancel")}
          </Button>
          <Button
            disabled={!ready || replacement.isPending}
            loading={replacement.isPending}
            onClick={() =>
              replacement.mutate({ id: source.id, credentials }, { onSuccess: onClose })
            }
          >
            {t("replaceCredentials")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function SourceActionItems({
  source,
  writes,
  onReplace,
  onDelete,
}: {
  source: EventSource;
  writes: ReturnType<typeof useEventSourceWrites>;
  onReplace: () => void;
  onDelete: () => void;
}) {
  const t = useTranslations("eventSources");
  const usage = useEventSourceUsage(source.id);
  const hasSubscribers = !!usage.data?.total;
  return (
    <>
      <DropdownMenuItem
        disabled={writes.update.isPending}
        title={source.is_active ? t("pauseHelp") : undefined}
        onSelect={() =>
          writes.update.mutate({ id: source.id, input: { is_active: !source.is_active } })
        }
      >
        {source.is_active ? <Pause className="size-4" /> : <Play className="size-4" />}
        {t(source.is_active ? "pause" : "resume")}
      </DropdownMenuItem>
      <DropdownMenuItem onSelect={onReplace}>
        <KeyRound className="size-4" />
        {t("replaceCredentials")}
      </DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuItem
        className="text-destructive focus:text-destructive"
        disabled={!usage.data || hasSubscribers || writes.remove.isPending}
        onSelect={onDelete}
      >
        <Trash2 className="size-4" />
        {t("delete")}
      </DropdownMenuItem>
      {hasSubscribers && (
        <p className="text-muted-foreground max-w-56 px-2 pb-1 text-xs">{t("deleteBlocked")}</p>
      )}
      {usage.error && (
        <p className="text-destructive-ink max-w-56 px-2 pb-1 text-xs">{t("usageError")}</p>
      )}
    </>
  );
}
