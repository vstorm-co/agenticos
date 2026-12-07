"use client";

import { memo, useMemo } from "react";
import type { ToolCall, TurnFileSource } from "@/types/chat";
import { useMediaSurface } from "@/lib/generated-media";
import { toolLookupName } from "@/lib/tool-identity";
import { failedWorkspaceWrite } from "@/lib/produced-workspace-files";
import { pathArg } from "@/lib/tool-steps";
import { useOrgStore } from "@/stores/org-store";
import { CodingAgentResult, parseCodingReport } from "./tool-results/coding-agent";
import { GeneratedImageResult, parseGeneratedImage } from "./tool-results/generated-image";
import { GeneratedSpeechResult, parseGeneratedSpeech } from "./tool-results/generated-speech";
import { GeneratedVideoResult, parseGeneratedVideo } from "./tool-results/generated-video";
import { DesktopScreenshotResult, parseDesktopScreenshot } from "./tool-results/desktop-screenshot";
import { WorkspaceFileCard } from "./tool-results/workspace";

const OUTPUT_TOOLS = new Set([
  "generate_image",
  "generate_speech",
  "generate_video",
  "computer_save_screenshot",
  "run_coding_agent",
  "write_file",
  "edit_file",
]);

/** First completed write owns a path's card; later edits update that same file. */
export function producedCalls(calls: readonly ToolCall[]): ToolCall[] {
  const files = new Set<string>();
  return calls.filter((call) => {
    if (call.status !== "completed" || !OUTPUT_TOOLS.has(toolLookupName(call))) return false;
    if (["write_file", "edit_file"].includes(toolLookupName(call))) {
      if (failedWorkspaceWrite(call.result)) return false;
      const path = pathArg(call.args);
      if (path === null || files.has(path)) return false;
      files.add(path);
    }
    return true;
  });
}

/** Produced files and media belong to the answer, never inside diagnostic disclosures. */
export function TurnProducedOutputs({
  calls,
  fileSource,
}: {
  calls: readonly ToolCall[];
  fileSource?: TurnFileSource;
}) {
  return producedCalls(calls).map((call) => {
    if (["write_file", "edit_file"].includes(toolLookupName(call))) {
      return <ProducedFile key={call.id} path={pathArg(call.args)!} fileSource={fileSource} />;
    }
    return <ProducedOutput key={call.id} call={call} fileSource={fileSource} />;
  });
}

const ProducedFile = memo(WorkspaceFileCard);

const ProducedOutput = memo(function ProducedOutput({
  call,
  fileSource,
}: {
  call: ToolCall;
  fileSource?: TurnFileSource;
}) {
  const surface = useMediaSurface();
  // The player cannot send the organization header. Subscribing here rebuilds
  // its address when the selection changes (#3823).
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const name = toolLookupName(call);
  const result = useMemo(
    () =>
      typeof call.result === "string"
        ? call.result
        : call.result === undefined
          ? ""
          : JSON.stringify(call.result),
    [call.result],
  );
  if (name === "generate_image") {
    const data = parseGeneratedImage(result, surface, organizationId);
    return data && <GeneratedImageResult key={call.id} data={data} />;
  }
  if (name === "generate_speech") {
    const data = parseGeneratedSpeech(result, surface, organizationId);
    return data && <GeneratedSpeechResult key={call.id} data={data} />;
  }
  if (name === "generate_video") {
    const data = parseGeneratedVideo(result, surface, organizationId);
    return data && <GeneratedVideoResult key={call.id} data={data} />;
  }
  if (name === "computer_save_screenshot") {
    const data = parseDesktopScreenshot(result, surface, organizationId);
    return data && <DesktopScreenshotResult key={call.id} data={data} />;
  }
  return parseCodingReport(result) === null ? null : (
    <CodingAgentResult toolCall={call} resultText={result} fileSource={fileSource} />
  );
});
