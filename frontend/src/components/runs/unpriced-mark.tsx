import { ContextHelp } from "@/components/ui/context-help";

/**
 * The "+" after a cost: part of it had no price, so the real cost is higher.
 *
 * `why` is what a screen reader reads in place of the "+", and what a mouse, a tap
 * or the keyboard opens for everybody else.
 */
export function UnpricedMark({ why }: { why: string }) {
  return (
    <>
      {" "}
      <ContextHelp mark="+" label={why}>
        {why}
      </ContextHelp>
    </>
  );
}
