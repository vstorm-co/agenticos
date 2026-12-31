"use client";

import { ContextHelp } from "@/components/ui/context-help";
import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { useState } from "react";
import Link from "next/link";
import { ROUTES } from "@/lib/constants";
import { useProject } from "@/hooks/use-projects";
import { useQuery } from "@tanstack/react-query";
import { Boxes, Cloud, Folder, Server, Laptop } from "lucide-react";
import { useTranslations } from "next-intl";
import {
  Button,
  ConfirmDialog,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  FormField,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { usePermissions } from "@/hooks/use-permissions";
import { listSandboxConnections, readLocalSandboxService } from "@/lib/sandbox-connections-api";
import { qk } from "@/lib/query-keys";
import { Perm } from "@/types/permissions";
import type { Project } from "@/types/projects";
import type { LocalTarget } from "@/lib/desktop/commands";
import { ProjectFolderChoice } from "./project-folder-choice";

export function ProjectSandboxChoice({
  value,
  onChange,
  enabled,
  error,
  allowAutomatic = true,
  computer,
}: {
  value: string;
  onChange: (value: string) => void;
  enabled: boolean;
  error?: string;
  allowAutomatic?: boolean;
  computer?: {
    target: LocalTarget | null;
    onChange: (target: LocalTarget | null) => void;
    disabled?: boolean;
  };
}) {
  const t = useTranslations("projects.sandbox");
  const agents = useTranslations("agents");
  const sandboxes = useTranslations("sandboxes");
  const { can } = usePermissions();
  const canList = can(Perm.connectionsView);
  const {
    data = [],
    isLoading,
    isError,
  } = useQuery({
    queryKey: qk.sandboxConnections.list(),
    queryFn: listSandboxConnections,
    enabled: enabled && canList,
    retry: false,
  });
  const connections = canList ? data.filter((connection) => connection.is_active) : [];
  const preferred = connections.find((connection) => connection.is_default);
  const canCheckLocal =
    enabled &&
    canList &&
    can(Perm.connectionsManage) &&
    !isLoading &&
    !isError &&
    !preferred &&
    value === "auto";
  const { data: local } = useQuery({
    queryKey: qk.sandboxConnections.local(),
    queryFn: readLocalSandboxService,
    enabled: canCheckLocal,
    retry: false,
    staleTime: 30_000,
  });
  const willUseFiles = canCheckLocal && local != null && (!local.url || !local.token_available);
  const container = value !== "state" && value !== "computer";
  const choices = [
    {
      id: "state",
      label: agents("backendStateLabel"),
      detail: t("filesDetail"),
      icon: Folder,
      selected: value === "state",
    },
    {
      id: allowAutomatic ? "auto" : (preferred?.id ?? connections[0]?.id ?? ""),
      label: agents("backendServiceLabel"),
      detail: t("containerDetail"),
      icon: Boxes,
      selected: container,
    },
    {
      id: "computer",
      label: agents("backendComputerLabel"),
      detail: t("desktopDetail"),
      icon: Laptop,
      selected: value === "computer",
    },
  ];
  return (
    <div data-tour="project-sandbox" className="space-y-2">
      <fieldset className="@container min-w-0 space-y-2">
        <legend className="text-sm font-medium">{t("label")}</legend>
        <div className="grid gap-2 @md:grid-cols-3">
          {choices.map(({ id, label, detail, icon: Icon, selected }) => (
            <button
              type="button"
              key={label}
              aria-pressed={selected}
              aria-label={label}
              disabled={id === "computer" && !computer}
              onClick={() => {
                if (!selected) onChange(id);
              }}
              className="border-border hover:bg-muted/50 aria-pressed:bg-muted aria-pressed:border-foreground/30 focus-visible:ring-ring flex min-w-0 flex-col gap-1 rounded-xl border p-3 text-left focus-visible:ring-2 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <span className="flex items-center gap-2 text-sm font-medium">
                <Icon className="size-4 shrink-0" aria-hidden />
                {label}
              </span>
              <span className="text-muted-foreground text-xs leading-relaxed">{detail}</span>
            </button>
          ))}
        </div>
      </fieldset>
      {container && (allowAutomatic || connections.length > 0) && (
        <FormField label={t("connection")} htmlFor="new-project-sandbox">
          <Select value={value} onValueChange={onChange}>
            <SelectTrigger
              id="new-project-sandbox"
              aria-label={t("connection")}
              disabled={isLoading && canList}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {allowAutomatic && (
                <SelectItem value="auto">
                  <span className="flex items-center gap-2">
                    <Server className="h-4 w-4" aria-hidden />
                    {preferred
                      ? t("automaticNamed", { name: preferred.name })
                      : willUseFiles
                        ? t("autoFiles")
                        : t("automatic")}
                  </span>
                </SelectItem>
              )}
              {connections.map((connection) => (
                <SelectItem key={connection.id} value={connection.id}>
                  <span className="flex items-center gap-2">
                    {connection.kind === "daytona" ? (
                      <Cloud className="h-4 w-4" aria-hidden />
                    ) : (
                      <Server className="h-4 w-4" aria-hidden />
                    )}
                    {connection.name}
                    {connection.kind === "docker" && (
                      <span className="text-muted-foreground text-xs">{sandboxes("sandboxd")}</span>
                    )}
                  </span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </FormField>
      )}
      {error && (
        <p role="alert" className="text-destructive-ink text-xs">
          {error}
        </p>
      )}
      {container && value === "auto" && (
        <p className="text-muted-foreground text-xs leading-relaxed">
          {willUseFiles ? t("noHostHint") : t("autoHint")}
        </p>
      )}
      {container && !isLoading && !isError && connections.length === 0 && (
        <p className="text-muted-foreground text-xs leading-relaxed">
          {canList ? (
            <Link href={ROUTES.SANDBOXES} className="underline underline-offset-2">
              {t("connectHost")}
            </Link>
          ) : (
            t("restrictedHosts")
          )}
        </p>
      )}
      {value === "state" && <p className="text-muted-foreground text-xs">{t("storedHint")}</p>}
      {value === "computer" && <p className="text-muted-foreground text-xs">{t("computerHint")}</p>}
      {value === "computer" && computer ? (
        <ProjectFolderChoice
          value={computer.target}
          onChange={computer.onChange}
          disabled={computer.disabled}
        />
      ) : (
        <ProjectSandboxExplanation />
      )}
      {container && canList && isError && (
        <p role="alert" className="text-destructive-ink text-xs">
          {t("failed")}
        </p>
      )}
    </div>
  );
}

export function ProjectSandboxSummary({
  project,
  suggestedConnectionId,
}: {
  project: Project;
  suggestedConnectionId?: string;
}) {
  const t = useTranslations("projects.sandbox");
  const { moveWorkspace } = useProject(project.id);
  const [changing, setChanging] = useState(Boolean(suggestedConnectionId));
  const [target, setTarget] = useState(
    project.backend === "state"
      ? (suggestedConnectionId ?? "state")
      : (project.sandbox_connection_id ?? ""),
  );
  const [confirm, setConfirm] = useState(false);
  const transfer = project.workspace_move;
  const moving = transfer?.status === "queued" || transfer?.status === "running";
  const stored = project.backend === "state";
  const Icon = stored ? Folder : Server;
  return (
    <Card data-tour="project-workspace">
      {/* The change is the card's own action, in its header, rather than a
          lone button under an explanation. What the workspace is sits behind
          the ⓘ. */}
      <CardHeader className="flex-row items-center justify-between gap-3 space-y-0">
        <div className="flex min-w-0 items-center gap-1">
          <CardTitle className="truncate">{t("sharedWorkspace")}</CardTitle>
          <ContextHelp>{t("sharedHint")}</ContextHelp>
        </div>
        {project.can_edit && !moving && (
          <Button
            variant="outline"
            size="sm"
            className="shrink-0"
            onClick={() => setChanging(!changing)}
            aria-expanded={changing}
          >
            {t("change")}
          </Button>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex items-start gap-3">
          <span className="bg-muted text-muted-foreground grid h-10 w-10 shrink-0 place-items-center rounded-xl">
            <Icon className="h-5 w-5" strokeWidth={1.5} aria-hidden />
          </span>
          <div className="min-w-0 space-y-1">
            <p className="truncate text-sm font-medium">
              {stored ? t("stored") : (project.sandbox_connection_name ?? t("configured"))}
            </p>
            <p className="text-muted-foreground text-xs leading-relaxed">
              {stored ? t("storedHint") : t("containerHint")}
            </p>
            {!stored && project.runtime && (
              <p className="text-muted-foreground font-mono text-xs">{project.runtime}</p>
            )}
          </div>
        </div>
        {moving && transfer && (
          <div role="status" className="space-y-1 text-sm">
            <p className="font-medium">{t("moving", { name: transfer.target_name })}</p>
            <p className="text-muted-foreground text-xs">
              {t("progress", { copied: transfer.copied_files, total: transfer.total_files })}
            </p>
            <p className="text-muted-foreground text-xs">{t("paused")}</p>
          </div>
        )}
        {(transfer?.status === "dead" || transfer?.status === "cancelled") && (
          <p role="alert" className="text-destructive-ink text-sm">
            {t("moveFailed")}
          </p>
        )}
        {transfer?.status === "succeeded" && (
          <p role="status" className="text-muted-foreground text-sm">
            {t("moved")}
          </p>
        )}
        {changing && !moving && (
          // What a move copies and pauses is said once, in the confirmation.
          <div className="space-y-3 border-t pt-4">
            <ProjectSandboxChoice
              value={target}
              onChange={setTarget}
              enabled
              allowAutomatic={false}
            />
            {target !== "computer" && (
              <div className="flex justify-end">
                <Button
                  variant="outline"
                  disabled={
                    !target ||
                    moveWorkspace.isPending ||
                    target === (stored ? "state" : project.sandbox_connection_id)
                  }
                  onClick={() => setConfirm(true)}
                >
                  {t("move")}
                </Button>
              </div>
            )}
          </div>
        )}
        <ConfirmDialog
          open={confirm}
          onOpenChange={setConfirm}
          title={t("move")}
          description={t("transferHint")}
          confirmLabel={t("move")}
          loading={moveWorkspace.isPending}
          onConfirm={async () => {
            try {
              await moveWorkspace.mutateAsync(target);
              setConfirm(false);
              setChanging(false);
            } catch {
              // The mutation reports the API error; keep the target and confirmation available.
            }
          }}
        />
      </CardContent>
    </Card>
  );
}

/** Explain the same storage / execution distinction as the Builder Sandbox tool. */
export function ProjectSandboxExplanation() {
  const t = useTranslations("projects.sandbox");
  return (
    <NativeDisclosure className="text-muted-foreground text-xs leading-relaxed">
      <summary className="hover:text-foreground cursor-pointer py-1 font-medium">
        {t("howItWorks")}
      </summary>
      <div className="border-border mt-2 overflow-hidden rounded-lg border">
        <table
          className="w-full table-fixed text-start text-xs leading-relaxed [overflow-wrap:anywhere]"
          aria-label={t("howItWorks")}
        >
          <thead className="bg-muted/50 text-foreground">
            <tr>
              <th scope="col" className="w-1/4 p-2 text-start font-medium">
                {t("label")}
              </th>
              <th scope="col" className="p-2 text-start font-medium">
                {t("locationTitle")}
              </th>
              <th scope="col" className="p-2 text-start font-medium">
                {t("executionTitle")}
              </th>
            </tr>
          </thead>
          <tbody>
            {(["auto", "files", "docker", "cloud", "computer"] as const).map((row) => (
              <tr key={row} className="border-border border-t align-top">
                <th scope="row" className="text-foreground p-2 text-start font-medium">
                  {t(`grid.${row}.label`)}
                </th>
                <td className="p-2">{t(`grid.${row}.storage`)}</td>
                <td className="p-2">{t(`grid.${row}.code`)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2">{t("sharingHelp")}</p>
      <p className="mt-1">{t("executionHelp")}</p>
    </NativeDisclosure>
  );
}
