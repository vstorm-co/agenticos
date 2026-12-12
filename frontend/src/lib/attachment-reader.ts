/**
 * The chat attachment reader as a single select value, shared by the
 * organization's setting and an agent's override.
 *
 * A Radix select holds one string, and the choice is a kind plus, for one kind,
 * a connection: `builtin`, `none` or `connection:<id>`.
 */

import type { ServiceConnectionStyle } from "@/lib/service-connections-api";
import type { AttachmentReaderKind } from "@/types";

const CONNECTION_PREFIX = "connection:";

/** The select value for a reader. */
export function readerChoiceOf(kind: AttachmentReaderKind, connectionId: string | null): string {
  return kind === "connection" ? `${CONNECTION_PREFIX}${connectionId ?? ""}` : kind;
}

/** The reader a select value names. */
export function readerOfChoice(choice: string): {
  kind: AttachmentReaderKind;
  connectionId: string | null;
} {
  if (choice.startsWith(CONNECTION_PREFIX)) {
    return { kind: "connection", connectionId: choice.slice(CONNECTION_PREFIX.length) };
  }
  return { kind: choice === "none" ? "none" : "builtin", connectionId: null };
}

/** The `kb` label of each connection style, for naming a parser connection beside its name. */
export const PARSER_STYLE_LABELS: Readonly<Record<ServiceConnectionStyle, string>> = {
  ollama: "apiStyleOllama",
  openai_compatible: "apiStyleOpenAICompatible",
  liteparse: "apiStyleLiteparse",
  docling: "apiStyleDocling",
  openai_vision: "apiStyleVision",
  markdown_http: "apiStyleMarkdown",
};
