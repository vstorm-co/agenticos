import { blobSvg } from "@/lib/avatar-blob";

/**
 * An agent's drawn face as a self-contained SVG image, for the website widget (#2006).
 *
 * The widget runs on somebody else's page with no dependencies, so it shows the
 * face as an `<img>`: the same blob the console draws (`blobSvg` shares
 * `AvatarFace`'s geometry), with every colour worked out to hex because there
 * is no theme to mix against, and its motion carried inside - it blinks and
 * glances, bobs with `thinking=1`, and holds still under `prefers-reduced-motion`.
 *
 * Public and uncached per person: it draws from a handle, which the widget's
 * config already names, and reads nothing.
 */

const SEED_LIMIT = 64;

export function GET(request: Request): Response {
  const params = new URL(request.url).searchParams;
  const seed = (params.get("seed") ?? "").slice(0, SEED_LIMIT);
  if (!seed) return new Response(null, { status: 404 });
  const slot = Number(params.get("slot"));
  const svg = blobSvg(seed, Number.isInteger(slot) ? slot : null, {
    thinking: params.get("thinking") === "1",
  });
  return new Response(svg, {
    headers: {
      "Content-Type": "image/svg+xml; charset=utf-8",
      // The same handle draws the same face for as long as the blob's geometry
      // stays, so a day is safe and spares a stranger's page a request.
      "Cache-Control": "public, max-age=86400",
      "X-Content-Type-Options": "nosniff",
    },
  });
}
