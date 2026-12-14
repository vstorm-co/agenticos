import type { Translate } from "@/lib/agent-step-captions";
import { toolLookupName } from "@/lib/tool-identity";
import { toolStep, type McpServerRef } from "@/lib/tool-steps";
import type { ToolCall } from "@/types";

import { publishedApps } from "./tool-results/artifact";
import { parseGeneratedImage } from "./tool-results/generated-image";
import { parseGeneratedSpeech } from "./tool-results/generated-speech";
import { parseGeneratedVideo } from "./tool-results/generated-video";
import { producedCalls, resultText } from "./turn-produced-outputs";

// A refusal or an error is a sentence for the model, not something made.
const MADE = new Map<string, readonly [string, (result: string) => unknown]>([
  ["generate_image", ["madeImage", parseGeneratedImage]],
  ["generate_video", ["madeVideo", parseGeneratedVideo]],
  ["generate_speech", ["madeSpeech", parseGeneratedSpeech]],
]);

const WRITES = new Set(["write_file", "edit_file"]);

/**
 * What a turn's work came to, as the clause that leads its folded line:
 * "Published Bill splitter", "Wrote report.md and 2 more".
 *
 * Only what the turn left behind for the reader - an App, a file it wrote, a
 * picture, a video or a recording - and so `null` for a turn that only read,
 * searched or answered, whose line keeps saying how long it worked.
 */
export function workOutcome(
  calls: readonly ToolCall[],
  steps: Translate,
  tools: Translate,
  servers: readonly McpServerRef[] = [],
): string | null {
  const made = [
    ...publishedApps([...calls])
      .filter((app) => app.title.trim() !== "")
      .map((app) => steps("publishedApp", { title: app.title.trim() })),
    ...producedCalls(calls).flatMap((call) => {
      const name = toolLookupName(call);
      if (WRITES.has(name))
        return [toolStep(call.name, call.args, true, tools, servers, call).label];
      const made = MADE.get(name);
      return made === undefined || made[1](resultText(call)) === null ? [] : [steps(made[0])];
    }),
  ];
  const [first, ...more] = made;
  if (first === undefined) return null;
  return more.length === 0 ? first : steps("outcomeAndMore", { first, count: more.length });
}
