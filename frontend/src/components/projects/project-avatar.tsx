import { cn } from "@/lib/utils";

const SIZES = {
  xs: "size-[18px] rounded-[5px] text-[10px]",
  sm: "size-6 rounded-md text-[11px]",
  md: "size-8 rounded-lg text-sm",
  lg: "size-10 rounded-xl text-base",
};

/**
 * A name that opens with an emoji ("🎯 Sales") is drawn with that emoji as its
 * avatar; beside the avatar the name reads on without it, not "🎯 🎯 Sales".
 */
export function splitLeadingEmoji(name: string): { emoji: string | null; rest: string } {
  const match = /^(\p{Extended_Pictographic}(?:\uFE0F|\u200D\p{Extended_Pictographic})*)\s*/u.exec(
    name.trim(),
  );
  if (!match || match[0].length === name.trim().length) return { emoji: null, rest: name };
  return { emoji: match[1] ?? null, rest: name.trim().slice(match[0].length) };
}

/** What stands for the project where its picture is wanted: its emoji, else its initial. */
export function projectMark(name: string): string {
  return splitLeadingEmoji(name).emoji ?? Array.from(name.trim())[0]?.toUpperCase() ?? "·";
}

/** The same project identity beside its name on every surface. */
export function ProjectAvatar({
  name,
  size = "xs",
  className,
}: {
  name: string;
  size?: keyof typeof SIZES;
  className?: string;
}) {
  return (
    <span
      aria-hidden
      className={cn(
        "bg-foreground/[0.07] text-foreground inline-flex shrink-0 items-center justify-center leading-none font-semibold",
        SIZES[size],
        className,
      )}
    >
      {projectMark(name)}
    </span>
  );
}
