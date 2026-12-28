"use client";

import { useTranslations } from "next-intl";
import { ProjectSandboxSummary } from "@/components/projects/project-sandbox-choice";
import { usePermissions } from "@/hooks/use-permissions";
import { useProject } from "@/hooks/use-projects";
import { useSandboxConnections } from "@/hooks/use-sandbox-connections";
import type { BundleResource, ImportReceipt } from "@/lib/portability-api";
import { Perm } from "@/types/permissions";

export function ImportedProjectSandbox({
  receipt,
  resources,
}: {
  receipt: ImportReceipt;
  resources: BundleResource[];
}) {
  const { can } = usePermissions();
  const root = resources.find((item) => item.kind === "project" && receipt.roots[item.key]);
  if (!root || !can(Perm.connectionsView)) return null;
  const projectId = receipt.created[root.key];
  const mapping = root.references.find(
    (ref) => ref.path.length === 1 && ref.path[0] === "sandbox_connection_id",
  );
  const destination = mapping && receipt.reused[mapping.target];
  if (!projectId || !destination) return null;
  return (
    <WorkspaceSuggestion
      key={projectId}
      projectId={projectId}
      destination={destination}
      runtime={root.definition?.source_runtime}
    />
  );
}

function WorkspaceSuggestion({
  projectId,
  destination,
  runtime,
}: {
  projectId: string;
  destination: string;
  runtime: unknown;
}) {
  const t = useTranslations("portability");
  const { project } = useProject(projectId);
  const { connections } = useSandboxConnections();
  if (
    !project?.can_edit ||
    project.backend !== "state" ||
    !connections.some((item) => item.id === destination && item.is_active)
  ) {
    return null;
  }
  return (
    <div className="space-y-2">
      {typeof runtime === "string" && (
        <p className="text-muted-foreground text-sm">{t("sourceRuntime", { runtime })}</p>
      )}
      <ProjectSandboxSummary project={project} suggestedConnectionId={destination} />
    </div>
  );
}
