"use client";

import { use } from "react";

import { appReturnTo } from "@/lib/app-return";
import { ArtifactViewer } from "@/components/artifacts/artifact-viewer";

/**
 * One artifact, opened as the page itself rather than as a console page about it.
 *
 * `?version=` is how a conversation links to the version its run published, so
 * the chat keeps showing what was written then after the agent republishes.
 */
export default function ArtifactPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ version?: string; requests?: string; returnTo?: string }>;
}) {
  const { id } = use(params);
  const { version, requests, returnTo } = use(searchParams);
  return (
    <ArtifactViewer
      artifactId={id}
      backHref={appReturnTo(returnTo)}
      initialVersionId={version ?? null}
      openRequests={requests === "open"}
    />
  );
}
