import { OPTION_TONES, optionColor } from "@/lib/table-option-colors";
import { cn } from "@/lib/utils";
import { PrincipalBadges } from "./principal-cell";
import { PRINCIPAL_COLUMN_TYPES, type ColumnDef } from "@/types/tables";

/**
 * A select value as a chip: its option's label behind a dot of its colour, on
 * a soft tint of the same - a status read at a glance down a column without
 * every row shouting it.
 */
export function OptionChip({
  column,
  optionId,
}: {
  /** Only its options are read: where one sits gives its tint. */
  column: Pick<ColumnDef, "options">;
  optionId: string;
}) {
  const option = column.options.find((candidate) => candidate.id === optionId);
  const color = optionColor(column.options, optionId);
  return (
    <span
      className={cn(
        // A block, not a flex box: an ellipsis needs inline content to cut.
        "inline-block max-w-full truncate rounded-md px-1.5 py-0.5 align-middle text-xs leading-4 font-medium",
        color ? OPTION_TONES[color] : "bg-muted text-muted-foreground",
        option?.archived && "line-through opacity-70",
      )}
    >
      <span
        aria-hidden="true"
        className="mr-1.5 mb-px inline-block size-1.5 rounded-full bg-current align-middle opacity-80"
      />
      {option?.label ?? optionId}
    </span>
  );
}

/** A select cell's chips, or null when the column is not a select or holds nothing. */
export function selectChips(column: ColumnDef, value: unknown): React.ReactNode | null {
  if (
    PRINCIPAL_COLUMN_TYPES.has(column.type) &&
    (typeof value === "string" ||
      (Array.isArray(value) && value.every((item): item is string => typeof item === "string")))
  ) {
    return (
      <PrincipalBadges
        value={value}
        kind={column.type === "user" || column.type === "multi_user" ? "user" : "agent"}
      />
    );
  }
  if (column.type !== "single_select" && column.type !== "multi_select") return null;
  if (column.type === "single_select" && typeof value === "string") {
    return <OptionChip column={column} optionId={value} />;
  }
  // A record's history keeps each value in the shape the column had then: one
  // option id before a single select became a multi select, a list after the
  // reverse. The option ids carry over, so either shape still names its options.
  const ids =
    typeof value === "string"
      ? [value]
      : Array.isArray(value)
        ? value.filter((entry): entry is string => typeof entry === "string")
        : [];
  if (ids.length > 0) {
    return (
      <span className="flex flex-wrap gap-1">
        {ids.map((entry) => (
          <OptionChip key={entry} column={column} optionId={entry} />
        ))}
      </span>
    );
  }
  return null;
}
