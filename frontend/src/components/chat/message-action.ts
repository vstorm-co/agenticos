import type { LucideIcon } from "lucide-react";

/**
 * One thing a reader can do with a message, said once and drawn twice: as a row
 * of the "⋯" menu on a desktop, and as a row of the sheet a long press opens on
 * a phone. Whatever needs a dialog keeps the dialog outside both, because a menu
 * unmounts what it holds the moment it closes.
 */
export interface MessageAction {
  id: string;
  label: string;
  icon: LucideIcon;
  onSelect: () => void;
  disabled?: boolean;
  /** Something to keep the reader away from: drawn in the warning colour. */
  destructive?: boolean;
}
