import { AvatarFace } from "@/components/ui/avatar-face";

/**
 * "404" with the platform's blob for its zero: it hops into the middle, follows
 * the pointer with its eyes and hops again when poked.
 *
 * Without copy, so the root 404 page can draw it outside the translations.
 */
export function LostNumber() {
  return (
    <div
      aria-hidden
      data-slot="lost-number"
      className="text-foreground mb-4 flex items-center justify-center text-[6.5rem] leading-none font-semibold tracking-tighter select-none sm:text-[9rem]"
    >
      4
      <span className="mx-1 block size-24 [--gaze-reach:2.4] sm:size-32">
        <AvatarFace seed="not-found" background={false} alive />
      </span>
      4
    </div>
  );
}
