"use client";

import {
  useCallback,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type Ref,
} from "react";

import { cn } from "@/lib/utils";
import styles from "./dashboard-stage.module.css";
import { SoftChange } from "./soft-change";

export type StageHandle = Pick<SoftChange, "pick" | "still">;

/**
 * Where a dashboard stands, and where one turns into another.
 *
 * `id` names what is on it. A new one leaves the old panel and brings the next:
 * softly after `pick()`, at once otherwise - see `soft-change.ts`.
 */
export function DashboardStage({
  ref,
  id,
  children,
}: {
  ref?: Ref<StageHandle>;
  id: string;
  children: ReactNode;
}) {
  const [change] = useState(() => new SoftChange());
  // One function for good: taking it off and on would lose the stage in mid-change.
  const attach = useCallback((node: HTMLDivElement | null) => change.attach(node), [change]);
  useImperativeHandle(ref, () => change, [change]);

  return (
    <div ref={attach} className={cn(styles.stage, "relative flex flex-1 flex-col")}>
      <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0" />
      <Panel key={id} change={change}>
        {children}
      </Panel>
      <div aria-hidden className={cn(styles.over, "pointer-events-none absolute inset-0")} />
    </div>
  );
}

function Panel({ change, children }: { change: SoftChange; children: ReactNode }) {
  const panel = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const node = panel.current;
    if (!node) return;
    change.arrive(node);
    // React runs this before it takes the node out, so it can still be measured.
    return () => change.leave(node);
  }, [change]);
  return (
    <div ref={panel} className="relative flex flex-1 flex-col">
      {children}
    </div>
  );
}
