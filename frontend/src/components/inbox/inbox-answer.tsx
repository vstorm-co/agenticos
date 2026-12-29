import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import styles from "./inbox-row.module.css";

/** The main step of a row that is itself the link, drawn where every row has its button. */
export function Answer({ label }: { label: string }) {
  return (
    <span className={cn(styles.actions, styles.controls)}>
      <span className={cn(buttonVariants({ size: "sm" }), styles.main)}>{label}</span>
    </span>
  );
}
