"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { useBundleTransfer } from "@/hooks/use-bundle-transfer";
import { downloadBundleTransfer, type BundleRootKind } from "@/lib/portability-api";
import { Download, ShieldCheck } from "lucide-react";
import { useAuthStore, useOrgStore } from "@/stores";
import { useTranslations } from "next-intl";
import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { ProjectFileSelection } from "./project-file-selection";
import { useResourceExport } from "@/hooks/use-portability";
import { ExportResourceList } from "./export-resource-list";
import { useAgent } from "@/hooks/use-agents";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_WIDE } from "@/lib/dialog-sizes";
import { clientUuid } from "@/lib/ids";

function ExportResourceContent({
  resourceId,
  rootKind,
  open,
  onOpenChange,
}: {
  resourceId: string;
  rootKind: BundleRootKind;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("portability");
  const tErrors = useTranslations("errors");
  const id = useId();
  const [published, setPublished] = useState(false);
  const { preview, download } = useResourceExport(rootKind, resourceId, open, published);
  const { agent } = useAgent(rootKind === "agent" && open ? resourceId : null);
  const [layersByKey, setLayersByKey] = useState<Record<string, string[]>>({});
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  const [format, setFormat] = useState<"yaml" | "json" | "zip">(
    rootKind === "project" ? "zip" : "yaml",
  );
  const [projectPaths, setProjectPaths] = useState<string[]>([]);
  const [requestId, setRequestId] = useState(clientUuid);
  const zip = useBundleTransfer(open, `export:${rootKind}:${resourceId}`);
  const zipDownload = useMutation({ mutationFn: downloadBundleTransfer });
  const downloaded = useRef<string | null>(null);
  const downloadZip = zipDownload.mutate;
  useEffect(() => {
    const row = zip.transfer.data;
    if (row?.can_download && downloaded.current !== row.id) {
      downloaded.current = row.id;
      downloadZip(row.id);
    }
  }, [zip.transfer.data, downloadZip]);
  const busy = download.isPending || zip.busy || zipDownload.isPending;
  const resetZip = async (): Promise<boolean> => {
    if (!(await zip.reset())) return false;
    zipDownload.reset();
    setRequestId(clientUuid());
    return true;
  };
  const data = preview.data;
  const error = preview.error ?? download.error ?? zip.error ?? zipDownload.error;
  const submit = data
    ? () => {
        const resources = Object.fromEntries(
          data.bundle.resources.map((item) => [
            item.key,
            excluded.has(item.key)
              ? []
              : (layersByKey[item.key] ?? ["definition"]).filter(
                  (layer) =>
                    (format === "zip" || layer === "definition") &&
                    (
                      data.options.find((option) => option.key === item.key)?.layers ??
                      item.included
                    ).includes(layer),
                ),
          ]),
        );
        if (format === "zip") {
          if (zip.transfer.data?.can_download) zipDownload.mutate(zip.transfer.data.id);
          else {
            const root = data.bundle.roots[0];
            if (rootKind === "project" && projectPaths.length && root)
              resources[root]?.push("project_files");
            zip.exportZip.mutate({
              rootId: resourceId,
              rootKind,
              resources,
              requestId,
              projectPaths,
              published,
            });
          }
        } else download.mutate({ format, resources });
      }
    : undefined;
  return (
    <Dialog
      open={open}
      onOpenChange={(value) => {
        if (!busy) onOpenChange(value);
      }}
    >
      <DialogContent className={`${DIALOG_WIDE} ${DIALOG_COLUMN}`}>
        <DialogHeader>
          <DialogTitle>
            {t(
              rootKind === "project"
                ? "exportProjectTitle"
                : rootKind === "workflow"
                  ? "exportWorkflowTitle"
                  : "exportTitle",
            )}
          </DialogTitle>
          <DialogDescription>
            {t(
              rootKind === "project"
                ? "exportProjectDescription"
                : rootKind === "workflow"
                  ? "exportWorkflowDescription"
                  : "exportDescription",
            )}
          </DialogDescription>
        </DialogHeader>
        <div className={`${DIALOG_BODY} space-y-6`}>
          <div className="bg-muted/40 text-muted-foreground flex gap-3 rounded-xl p-3 text-sm">
            <ShieldCheck className="size-5 shrink-0" aria-hidden="true" />
            <p>{t("secretsHint")}</p>
          </div>
          <div className="flex items-center gap-2">
            <Checkbox
              id={`${id}-published`}
              checked={published}
              disabled={busy}
              onCheckedChange={async (value) => {
                if (!(await resetZip())) return;
                setLayersByKey({});
                setExcluded(new Set());
                setPublished(value === true);
              }}
            />
            <Label htmlFor={`${id}-published`}>{t("usePublished")}</Label>
          </div>
          {preview.isPending && <p role="status">{t("loading")}</p>}
          <div className="space-y-2">
            <Label htmlFor={`${id}-format`}>{t("format")}</Label>
            <Select
              value={format}
              disabled={busy}
              onValueChange={async (value) => {
                if (!(await resetZip())) return;
                setFormat(value === "zip" ? "zip" : value === "json" ? "json" : "yaml");
              }}
            >
              <SelectTrigger id={`${id}-format`}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="yaml">YAML</SelectItem>
                <SelectItem value="json">JSON</SelectItem>
                <SelectItem value="zip">{t("zipFormat")}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          {data && (
            <ExportResourceList
              data={data}
              format={format}
              busy={busy}
              excluded={excluded}
              layersByKey={layersByKey}
              rootIdentity={
                agent
                  ? {
                      agentId: agent.id,
                      slug: agent.slug,
                      hasAvatar: agent.has_avatar,
                      colorSlot: agent.avatar_color,
                    }
                  : undefined
              }
              onInclude={async (key, included) => {
                if (!(await resetZip())) return;
                setExcluded((previous) => {
                  const next = new Set(previous);
                  if (included) next.delete(key);
                  else next.add(key);
                  return next;
                });
              }}
              onLayers={async (key, selected) => {
                if (!(await resetZip())) return;
                setLayersByKey((previous) => ({ ...previous, [key]: selected }));
              }}
            />
          )}
          {data && open && rootKind === "project" && format === "zip" && (
            <ProjectFileSelection
              projectId={resourceId}
              selected={projectPaths}
              busy={busy}
              onChange={async (paths) => {
                if (await resetZip()) setProjectPaths(paths);
              }}
            />
          )}
          {zip.busy && (
            <p role="status" className="text-muted-foreground text-sm">
              {t("transferWorking")}
            </p>
          )}
          {zip.transfer.data?.status === "failed" && (
            <p role="alert" className="text-destructive-ink text-sm">
              {t("transferFailed")}
            </p>
          )}
          {(zip.restoreFailed ||
            zip.transfer.data?.status === "failed" ||
            zip.transfer.data?.status === "expired") && (
            <Button variant="outline" onClick={resetZip}>
              {t("startNewTransfer")}
            </Button>
          )}
          {error && (
            <p role="alert" className="text-destructive-ink text-sm">
              {getErrorMessage(error, tErrors, t("operationError"))}
            </p>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={() => onOpenChange(false)}>
            {t("close")}
          </Button>
          <Button disabled={!data || busy} onClick={submit}>
            <Download className="size-4" />
            {busy ? t("downloading") : t("download")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function ExportResourceDialog(props: Parameters<typeof ExportResourceContent>[0]) {
  const user = useAuthStore((state) => state.user?.id ?? null);
  const org = useOrgStore((state) => state.activeOrgId);
  return (
    <ExportResourceContent
      key={JSON.stringify([user, org, props.rootKind, props.resourceId])}
      {...props}
    />
  );
}
