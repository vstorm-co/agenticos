"use client";
import type { ToolCall } from "@/types";
import { cn } from "@/lib/utils";
import { CopyButton } from "../copy-button";
import { useTranslations } from "next-intl";
import { shownResult } from "@/lib/untrusted-text";

/** Pretty-print tool args. Handles three shapes:
 *  - object → JSON.stringify with indent
 *  - JSON-string (e.g. raw streaming payload) → parse then pretty-print
 *  - plain non-JSON string → return as-is
 */
function formatArgs(args: unknown): string {
  /* v8 ignore next -- the caller checks for an empty args object first */
  if (args === null || args === undefined) return "";
  if (typeof args === "string") {
    try {
      const parsed = JSON.parse(args);
      return JSON.stringify(parsed, null, 2);
    } catch {
      return args;
    }
  }
  return JSON.stringify(args, null, 2);
}

function isEmptyArgs(args: unknown): boolean {
  if (args === null || args === undefined) return true;
  if (typeof args === "string") return args.trim() === "" || args.trim() === "{}";
  if (typeof args === "object") return Object.keys(args).length === 0;
  return false;
}

/**
 * Raw view: arguments + the exact tool output, monospace, unparsed. Output that
 * is JSON text is indented for reading, as the arguments are. The fence an
 * outside result is read by the model in is the model's, so it is not shown.
 */
export function RawToolView({ toolCall, resultText }: { toolCall: ToolCall; resultText: string }) {
  const t = useTranslations("chat.tools");
  const failed = toolCall.status === "error";
  const shown = shownResult(resultText);
  return (
    <div className="space-y-3">
      {isEmptyArgs(toolCall.args) ? (
        <p className="text-muted-foreground text-xs italic">{t("noArguments")}</p>
      ) : (
        <div className="group relative">
          <div className="mb-1 flex items-center justify-between">
            <p className="text-muted-foreground font-mono text-xs tracking-wider uppercase">
              {t("arguments")}
            </p>
            <CopyButton
              text={formatArgs(toolCall.args)}
              className="touch:opacity-100 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100"
            />
          </div>
          <pre className="border-foreground/10 bg-background/60 max-h-72 scrollbar-thin overflow-x-auto overflow-y-auto rounded-lg border p-3 font-mono text-xs leading-relaxed break-words whitespace-pre-wrap">
            {formatArgs(toolCall.args)}
          </pre>
        </div>
      )}
      {toolCall.result !== undefined && resultText !== "" && (
        <div className="group relative">
          <div className="mb-1 flex items-center justify-between">
            <p
              className={cn(
                "font-mono text-xs tracking-wider uppercase",
                failed ? "text-destructive-ink" : "text-muted-foreground",
              )}
            >
              {failed ? t("errorResult") : t("result")}
            </p>
            <CopyButton
              text={shown}
              className="touch:opacity-100 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100"
            />
          </div>
          <pre
            className={cn(
              "bg-background/60 max-h-72 scrollbar-thin overflow-x-auto overflow-y-auto rounded-lg border p-3 font-mono text-xs leading-relaxed break-words whitespace-pre-wrap",
              failed ? "border-destructive-ink/30" : "border-foreground/10",
            )}
          >
            {formatArgs(shown)}
          </pre>
        </div>
      )}
    </div>
  );
}
