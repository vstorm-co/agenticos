import { apiClient } from "@/lib/api-client";
import { SessionChangedError } from "@/lib/api-error";
import { saveBlob } from "@/lib/file-access";
import { useAuthStore, useOrgStore } from "@/stores";

export async function importDocument(file: File): Promise<string> {
  const { content } = await apiClient.upload<{ content: string }>("/apps/documents/import", file);
  return content;
}

export async function exportDocument(content: string): Promise<void> {
  return downloadOfficeFile("/apps/documents/export", { content }, "document.docx");
}

/** raw() returns at the headers. The user can switch accounts while the file streams. */
export async function downloadOfficeFile(path: string, body: unknown, name: string): Promise<void> {
  const org = useOrgStore.getState().activeOrgId;
  const generation = useAuthStore.getState().sessionGeneration;
  const response = await apiClient.raw(path, { method: "POST", body });
  const result = await response.blob();
  if (
    org !== useOrgStore.getState().activeOrgId ||
    generation !== useAuthStore.getState().sessionGeneration
  ) {
    throw new SessionChangedError();
  }
  saveBlob(result, name);
}
