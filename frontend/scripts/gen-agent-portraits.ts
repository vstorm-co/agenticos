/** Render starter-agent pictures without changing the application's brand mark. */
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, resolve } from "node:path";
import sharp from "sharp";
import { blobSvg } from "../src/lib/avatar-blob";

/**
 * Each starter agent's picture: the console's own blob for its seed, with the
 * colour pinned, because the colour is part of who the agent is - AgenticOS is
 * the house lavender, whatever its seed would pick.
 */
export const portraits: { folder: string; seed: string; color: string }[] = [
  { folder: "agenticos", seed: "agenticos", color: "#c7b8ff" },
];
export function portraitSvg(portrait: (typeof portraits)[number]): string {
  // A still picture, transparent around the body: the console frames it itself.
  return blobSvg(portrait.seed, null, {
    background: false,
    motion: false,
    size: 256,
    color: portrait.color,
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  for (const portrait of portraits) {
    const path = resolve(
      dirname(fileURLToPath(import.meta.url)),
      "../../backend/app/core/catalog/agent_templates/general",
      portrait.folder,
      "avatar.png",
    );
    await sharp(Buffer.from(portraitSvg(portrait)))
      .png()
      .toFile(path);
    console.log(path);
  }
}
