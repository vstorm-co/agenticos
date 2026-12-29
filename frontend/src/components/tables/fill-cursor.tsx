"use client";

import { motion } from "motion/react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useAgents } from "@/hooks/use-agents";
import type { FillCursor as Cursor } from "@/hooks/use-fill-cursors";
import { useReducedMotion } from "@/hooks/use-reduced-motion";

/** An agent's cursor on the cell it is filling, with its face and name; it slides to the next. */
export function FillCursor({ columnId, cursor }: { columnId: string; cursor: Cursor }) {
  const still = useReducedMotion();
  const { agents } = useAgents();
  const agent = agents.find((candidate) => candidate.id === cursor.agentId);
  return (
    <motion.span
      aria-hidden
      data-fill-cursor={cursor.done ? "done" : "filling"}
      layoutId={still ? undefined : `fill-cursor-${columnId}`}
      initial={still ? false : { opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }}
      className="border-foreground pointer-events-none absolute -inset-x-3 -inset-y-1 z-10 rounded-sm border-2"
    >
      <span className="bg-foreground text-background absolute end-[-2px] top-full flex max-w-48 items-center gap-1 rounded-b-md px-1.5 py-0.5 text-xs font-medium">
        <AgentAvatar
          agentId={cursor.agentId}
          slug={agent?.slug ?? cursor.agentId}
          hasAvatar={agent?.has_avatar ?? false}
          colorSlot={agent?.avatar_color}
          mood={cursor.done ? "done" : "writing"}
          className="size-5 shrink-0"
        />
        {agent && <span className="truncate">{agent.name}</span>}
      </span>
    </motion.span>
  );
}
