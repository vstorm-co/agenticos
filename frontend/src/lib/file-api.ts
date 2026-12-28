/**
 * File upload API client for chat attachments.
 */

import { apiClient } from "./api-client";
import { getFileUrl } from "./file-url";
import { keptFile } from "./offline/device-cache";
import type { FileAccess } from "./file-access";
import { qk } from "./query-keys";

export interface FileUploadResponse {
  id: string;
  filename: string;
  mime_type: string;
  size: number;
  file_type: string;
  /**
   * The first few lines of the file's extracted text, or null for an image and
   * for anything no parser could read. The composer shows it on the attachment
   * card; the browser cannot derive it, since a PDF is bytes until the backend
   * has parsed it and the client holds only an id once the upload has answered.
   */
  preview: string | null;
  /**
   * Whether its text has been read. `pending` while a document parser connection
   * reads it in the background - Send waits for it; `failed` when that parser
   * could not, with the reason in `read_error`; `unread` when the chosen reader
   * is none, so an agent gets the file alone. Absent on older servers: ready.
   */
  read_status?: AttachmentReadStatus;
  /** Why the parser could not read it, while `read_status` is `failed`. */
  read_error?: string | null;
}

/** How far reading a chat attachment's text has got. */
export type AttachmentReadStatus = "ready" | "pending" | "failed" | "unread";

/** How often a file still being read is asked about. */
export const READ_POLL_MS = 2000;

/**
 * Upload a chat attachment.
 *
 * Through `apiClient.upload` rather than a bare `fetch`, for the active
 * organization, the one-shot 401 refresh and a single `ApiError` shape. The file
 * is the caller's, but a member of several organizations is refused without the
 * organization header (#3989).
 */
export function uploadFile(
  file: File,
  agentId?: string | null,
  draft = false,
): Promise<FileUploadResponse> {
  // The agent decides how its documents are read: its own reader, or the organization's;
  // the Builder's test panel runs the draft, so it reads the draft's way.
  const params = new URLSearchParams();
  if (agentId) params.set("agent_id", agentId);
  if (agentId && draft) params.set("draft", "true");
  const query = params.size > 0 ? `?${params}` : "";
  return apiClient.upload<FileUploadResponse>(`/files/upload${query}`, file);
}

/** The attachment as it stands now: for a file still `pending`, whether it has been read. */
export function getFileInfo(fileId: string, signal?: AbortSignal): Promise<FileUploadResponse> {
  return apiClient.get<FileUploadResponse>(`/files/${fileId}/info`, { cache: "no-store", signal });
}

export { getFileUrl };

/**
 * The same attachment, addressed through the run whose turn it arrived with.
 *
 * `/files/{id}` is scoped to whoever uploaded it, which is the wrong scope for a
 * run review: reading a run is the organization's right rather than its
 * starter's, so a colleague holding `runs:view` saw the attachment cards on
 * somebody else's transcript and every preview answered 404. The run route
 * authorises through the run - organization, then `runs:view`, then the file has
 * to hang on a turn of that run's own conversation.
 */
export function getRunFileUrl(runId: string, fileId: string): string {
  return `/api/runs/${runId}/files/${fileId}`;
}

/**
 * One chat attachment, as the shared viewer reads it.
 *
 * A same-origin route handler rather than `apiClient`, which is what lets a plain
 * `fetch` work here: `/files` is scoped to the user rather than the tenant, so there
 * is no organization header to lose. The session cookie is the whole of the
 * authorisation, hence `credentials: "include"`.
 *
 * `?disposition=attachment` on the download rather than saving bytes the preview
 * already holds: the route sets the header, and letting the browser follow a link is
 * one fewer copy of the file in memory.
 */
export function attachmentAccess(file: { id: string; filename: string }): FileAccess {
  const url = getFileUrl(file.id);
  const read = async (): Promise<Pick<Response, "text" | "blob">> => {
    let response: Response;
    try {
      response = await fetch(url, { credentials: "include" });
    } catch (error) {
      // No network: the copy the apps keep of a recent conversation's files.
      const kept = await keptFile(file.id);
      if (kept === null) throw error;
      return { text: () => kept.text(), blob: () => Promise.resolve(kept) };
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response;
  };

  return {
    textKey: qk.attachments.text(file.id),
    bytesKey: qk.attachments.bytes(file.id),
    readText: async () => ({ content: await (await read()).text(), truncated: false }),
    readBytes: async () => (await read()).blob(),
    download: async () => {
      const link = document.createElement("a");
      link.href = `${url}?disposition=attachment`;
      link.download = file.filename;
      link.click();
    },
  };
}

/**
 * One attachment on a run's transcript, as the shared viewer reads it.
 *
 * `attachmentAccess` with the other address and its own query keys - see
 * `getRunFileUrl` for why there are two. Kept beside it rather than folded into
 * one function taking an optional run: how a surface *reaches* the bytes is a
 * `FileAccess` the caller builds, precisely so the viewer never branches on
 * which authorisation answered.
 */
export function runAttachmentAccess(
  runId: string,
  file: { id: string; filename: string },
): FileAccess {
  const url = getRunFileUrl(runId, file.id);
  const read = async () => {
    const response = await fetch(url, { credentials: "include" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response;
  };

  return {
    textKey: qk.attachments.runText(runId, file.id),
    bytesKey: qk.attachments.runBytes(runId, file.id),
    readText: async () => ({ content: await (await read()).text(), truncated: false }),
    readBytes: async () => (await read()).blob(),
    download: async () => {
      const link = document.createElement("a");
      link.href = `${url}?disposition=attachment`;
      link.download = file.filename;
      link.click();
    },
  };
}
