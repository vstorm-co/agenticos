"use client";

import { useOwnSession } from "@/hooks/use-own-session";
import { leadingPassage, type SourceItem } from "@/lib/chat-sources";
import { pythonFigures } from "@/lib/python-figures";
import { toolLookupName } from "@/lib/tool-identity";
import type { ToolCall } from "@/types";
import { PassageResult } from "./passage-result";
import { PythonResult } from "./python-result";

/** What an answer rests on: the figures a script worked out and the passage it quotes. */
export function AnswerResults({
  calls,
  sources,
  answer,
}: {
  calls: ToolCall[];
  sources: SourceItem[];
  answer: string;
}) {
  const own = useOwnSession();
  // The last script is the one the answer was written from; earlier ones are its drafts.
  const script = calls.findLast(
    (call) =>
      toolLookupName(call) === "run_python" && call.status === "completed" && !call.ui_visibility,
  );
  const figures = typeof script?.result === "string" ? pythonFigures(script.result) : null;
  const passage = own ? leadingPassage(sources, answer) : null;
  if (!figures && !passage) return null;
  return (
    <div className="mt-1 space-y-2">
      {figures && (
        <PythonResult
          figures={figures}
          code={typeof script?.args.code === "string" ? script.args.code.trim() : null}
        />
      )}
      {passage && <PassageResult source={passage} />}
    </div>
  );
}
