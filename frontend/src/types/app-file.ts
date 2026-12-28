import { z } from "zod";

export const appFile = z.strictObject({
  src: z.string().regex(/^app-file:[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/),
  name: z.string().min(1).max(255),
  mime: z.enum([
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
    "application/pdf",
    "video/mp4",
    "video/webm",
    "audio/mpeg",
    "audio/mp4",
    "audio/ogg",
    "audio/wav",
  ]),
  size: z.int().positive(),
  display: z.enum(["embed", "card", "link"]).default("embed"),
  width: z.literal([25, 50, 75, 100]).default(100),
});
export type AppFile = z.infer<typeof appFile>;

export function parseAppFile(source: string): AppFile | null {
  try {
    const input: unknown = JSON.parse(source);
    return appFile.safeParse(input).data ?? null;
  } catch (error) {
    if (error instanceof SyntaxError) return null;
    throw error;
  }
}
