import { apiClient } from "@/lib/api-client";
import { saveBlob } from "@/lib/file-access";

export async function importDocument(file: File): Promise<string> {
  const { content } = await apiClient.upload<{ content: string }>("/apps/documents/import", file);
  return content;
}

export async function exportDocument(content: string): Promise<void> {
  const response = await apiClient.raw("/apps/documents/export", {
    method: "POST",
    body: { content },
  });
  saveBlob(await response.blob(), "document.docx");
}
