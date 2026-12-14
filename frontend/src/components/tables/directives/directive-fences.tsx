"use client";

import { useMemo, type ReactNode } from "react";
import { MarkdownFences, type FenceRenderer } from "@/components/chat/markdown-fences";
import { DIRECTIVE_LANGUAGES, parseDirective } from "@/lib/table-directives";
import { LinkedTableView } from "./linked-table-view";
import { TableChart } from "./table-chart";

/**
 * Draw a record document's live blocks in the Markdown under this provider.
 *
 * A block the parser does not accept is left to the renderer, which shows it as
 * the code it was written as. `recordId` is the record the document belongs to,
 * which a linked view's `links-here` narrows to.
 */
export function TableDirectiveFences({
  recordId,
  children,
}: {
  recordId: string | null;
  children: ReactNode;
}) {
  const fences = useMemo<Record<string, FenceRenderer>>(
    () => ({
      [DIRECTIVE_LANGUAGES.view]: (source) => {
        const directive = parseDirective(DIRECTIVE_LANGUAGES.view, source);
        return directive?.kind === "view" ? (
          <LinkedTableView directive={directive} recordId={recordId} />
        ) : null;
      },
      [DIRECTIVE_LANGUAGES.chart]: (source) => {
        const directive = parseDirective(DIRECTIVE_LANGUAGES.chart, source);
        return directive?.kind === "chart" ? <TableChart directive={directive} /> : null;
      },
    }),
    [recordId],
  );
  return <MarkdownFences.Provider value={fences}>{children}</MarkdownFences.Provider>;
}
