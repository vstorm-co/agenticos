import { Meter } from "@/components/ui/meter";

/** Close enough to a cap that the reader should look. */
const NEAR = 0.8;

/** How much of a cap is spent, as a thin track that changes colour near its end. */
export function CapMeter({ spent, cap, label }: { spent: number; cap: number; label: string }) {
  const share = cap > 0 ? spent / cap : 1;
  return (
    <Meter
      share={share}
      label={label}
      fill={share >= 1 ? "bg-destructive" : share >= NEAR ? "bg-warning" : "bg-success"}
    />
  );
}
