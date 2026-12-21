export interface PublishedArtifactPayload {
  artifactId: string;
  versionId: string;
  version: number;
  title: string;
  /** True when the page matched the current version and nothing new was stored. */
  unchanged: boolean;
}

/**
 * Parse a `publish_artifact` result, or null for anything else - a refusal, a
 * steer returned on the last attempt - so the caller falls back to the text.
 */
export function parsePublishedArtifact(result: string): PublishedArtifactPayload | null {
  try {
    const p = JSON.parse(result);
    if (
      p &&
      typeof p === "object" &&
      p.kind === "artifact" &&
      typeof p.artifact_id === "string" &&
      typeof p.version_id === "string"
    ) {
      return {
        artifactId: p.artifact_id,
        versionId: p.version_id,
        version: Number(p.version),
        title: String(p.title ?? ""),
        unchanged: p.unchanged === true,
      };
    }
  } catch {
    /* not JSON - fall back to the raw renderer */
  }
  return null;
}
