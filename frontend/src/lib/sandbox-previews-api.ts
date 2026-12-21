import { z } from "zod";
import { apiClient } from "./api-client";

const preview = z.object({
  id: z.string().min(1),
  title: z.string().min(1),
  state: z.enum(["starting", "ready", "stopped", "expired", "error", "closed"]),
  reason: z.string().nullable(),
  port: z.number(),
  path: z.string(),
});
export interface SandboxPreviewRead extends z.infer<typeof preview> {
  conversation_id: string;
  created_at: string;
  updated_at: string | null;
  expires_at: string;
}

export function parsePreview(result: string) {
  let data: unknown;
  try {
    data = JSON.parse(result);
  } catch {
    return undefined;
  }
  return z.object({ sandbox_preview: preview }).safeParse(data).data?.sandbox_preview;
}

function root(conversation: string) {
  return `/conversations/${encodeURIComponent(conversation)}/sandbox-previews`;
}

export function listPreviews(conversation: string, signal: AbortSignal) {
  return apiClient.get<{ items: SandboxPreviewRead[]; total: number }>(root(conversation), {
    signal,
  });
}

export function closePreview(conversation: string, id: string) {
  return apiClient.delete<void>(`${root(conversation)}/${encodeURIComponent(id)}`);
}

export async function previewEntry(conversation: string, id: string, base: string) {
  const { url } = await apiClient.get<{ url: string; expires_at: string }>(
    `${root(conversation)}/${encodeURIComponent(id)}/entry`,
    { cache: "no-store" },
  );
  // A sandbox with allow-same-origin must never receive a console URL.
  const expected = new URL(base);
  expected.hostname = `${id.replaceAll("-", "")}.${expected.hostname}`;
  const entry = new URL(url);
  if (entry.origin !== expected.origin || entry.origin === window.location.origin)
    throw new Error("preview_origin");
  return url;
}
