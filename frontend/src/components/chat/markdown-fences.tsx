"use client";

import { createContext, type ReactNode } from "react";

/**
 * Draws a fenced block of one language as something other than code, or
 * declines with `null`, which leaves it a code block.
 */
export type FenceRenderer = (source: string) => ReactNode | null;

/**
 * Fenced-block renderers by language, for the Markdown under this provider.
 *
 * A surface that gives some fences a meaning of its own - a record's document,
 * whose `table-view` block is live rows - provides them here, so the renderer
 * stays one component and chat never draws a block it was not meant to.
 */
export const MarkdownFences = createContext<Readonly<Record<string, FenceRenderer>>>({});
