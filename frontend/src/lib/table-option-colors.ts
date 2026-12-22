import type { OptionColor, OptionDef } from "@/types/tables";

export const OPTION_TONES: Record<OptionColor, string> = {
  gray: "bg-muted text-muted-foreground",
  blue: "bg-table-blue text-table-blue-foreground",
  green: "bg-table-green text-table-green-foreground",
  yellow: "bg-table-yellow text-table-yellow-foreground",
  purple: "bg-table-purple text-table-purple-foreground",
  red: "bg-table-red text-table-red-foreground",
};

/** The colours an option with none of its own takes by its place in the column. */
const BY_PLACE: readonly OptionColor[] = ["blue", "green", "yellow", "purple", "red", "gray"];

/**
 * An option's colour: its own, or one by its place in the column, so a value keeps
 * its colour wherever it appears and a new option takes the next. Null for a value
 * that is not one of the options.
 */
export function optionColor(options: readonly OptionDef[], value: unknown): OptionColor | null {
  const index = options.findIndex((option) => option.id === value);
  if (index === -1) return null;
  return options[index]!.color ?? colorByPlace(index);
}

/** The colour the option at `index` of its column takes when it has none of its own. */
export function colorByPlace(index: number): OptionColor {
  return BY_PLACE[index % BY_PLACE.length]!;
}
