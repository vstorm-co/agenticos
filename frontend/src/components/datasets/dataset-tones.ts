import type { OptionColor } from "@/types/tables";

const NEUTRAL = "bg-muted/45 text-muted-foreground ring-border/60";

/** Dataset categories use neutral labels: the icon and the words tell them apart. */
export const DATASET_TONES: Record<OptionColor, string> = {
  gray: NEUTRAL,
  blue: NEUTRAL,
  green: NEUTRAL,
  yellow: NEUTRAL,
  purple: NEUTRAL,
  red: NEUTRAL,
};
