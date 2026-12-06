"use client";

import { createContext, useContext } from "react";

import type { StepChange } from "@/lib/workflows/graph-diff";
import type { NodeDefinition } from "@/lib/workflows/types";

/** One end of a keyboard-driven connection: a node and one of its ports. */
export interface ConnectEndpoint {
  nodeId: string;
  portId: string;
}

/**
 * The canvas interaction a node component needs but `@xyflow/react` does not
 * carry in `data`: the read-only flag and the keyboard connect-mode handlers.
 *
 * Connect mode is the accessible substitute for a pointer drag: a node's output
 * starts a connection (`beginConnect`), and another node's input completes it
 * (`completeConnect`, given the pending source and its own endpoint), each a real
 * button rather than a handle only a mouse can reach. `connectSource` is the
 * pending source while a connection is in progress — non-null exactly when a
 * node may show its "complete" control. `insertAfter` is what a node's "+"
 * beside an output calls: the next step, placed and wired in one change.
 */
export interface CanvasInteraction {
  readOnly: boolean;
  connectSource: ConnectEndpoint | null;
  beginConnect: (endpoint: ConnectEndpoint) => void;
  completeConnect: (source: ConnectEndpoint, target: ConnectEndpoint) => void;
  /** The node catalog a node's "+" offers the next step from. */
  catalog: NodeDefinition[];
  /**
   * Add `definition` after `nodeId`'s `portId`, wired to it - into the connection
   * `beforeEdgeId` names when given, so it runs before the step that connection led to.
   */
  insertAfter: (
    nodeId: string,
    portId: string,
    definition: NodeDefinition,
    config?: Record<string, unknown>,
    beforeEdgeId?: string,
  ) => void;
  /** Each node's problems that stop publishing, as sentences - a node with none is absent. */
  problemTexts: ReadonlyMap<string, readonly string[]>;
  /** Each node's warnings - worth a look, never a reason to refuse - as sentences. */
  warningTexts?: ReadonlyMap<string, readonly string[]>;
  /** When two versions are compared: how each step differs - one the same is absent. */
  changes?: ReadonlyMap<string, StepChange>;
  /**
   * Whether the published version's unattended trigger is on, said on that trigger's
   * card; null or absent when there is none, or nothing is published yet.
   */
  triggerActive?: boolean | null;
}

const CanvasInteractionContext = createContext<CanvasInteraction | null>(null);

export const CanvasInteractionProvider = CanvasInteractionContext.Provider;

/** The interaction context, or a hard error when a node renders outside the canvas. */
export function useCanvasInteraction(): CanvasInteraction {
  const value = useContext(CanvasInteractionContext);
  if (value === null) {
    throw new Error("useCanvasInteraction must be used within a CanvasInteractionProvider");
  }
  return value;
}
