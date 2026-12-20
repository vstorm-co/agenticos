import { z } from "zod";

import { apiClient } from "@/lib/api-client";
import { importedSlides, type SlideDeck } from "@/types/artifact-slides";

const template = z.object({
  title: z.string().min(1).max(200),
  media_type: z.enum(["text/html", "text/markdown"]),
  content: z.string(),
});

export async function publishedTemplate(id: string) {
  return template.parse(await apiClient.get<unknown>(`/apps/${encodeURIComponent(id)}/template`));
}

export async function importPowerPoint(file: File) {
  return importedSlides.parse(await apiClient.upload<unknown>("/apps/slides/import", file));
}

export async function exportPowerPoint(deck: SlideDeck): Promise<Blob> {
  const response = await apiClient.raw("/apps/slides/export", { method: "POST", body: deck });
  return response.blob();
}
