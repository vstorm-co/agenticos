"use client";

import { useChatWorkspace } from "./chat-workspace-context";
import { useMainChat } from "./main-chat-context";
import { memo, useMemo } from "react";
import type { ToolCall, TurnFileSource } from "@/types/chat";
import { useMediaSurface } from "@/lib/generated-media";
import { toolLookupName } from "@/lib/tool-identity";
import { failedWorkspaceWrite } from "@/lib/produced-workspace-files";
import { pathArg } from "@/lib/tool-steps";
import { useOrgStore } from "@/stores/org-store";
import { CodingAgentResult, parseCodingReport } from "./tool-results/coding-agent";
import {
  GeneratedImageResult,
  GeneratedImages,
  parseGeneratedImage,
} from "./tool-results/generated-image";
import { GeneratedSpeechResult, parseGeneratedSpeech } from "./tool-results/generated-speech";
import {
  askedRatio,
  GeneratedVideoResult,
  parseGeneratedVideo,
} from "./tool-results/generated-video";
import { DesktopScreenshotResult, parseDesktopScreenshot } from "./tool-results/desktop-screenshot";
import { DocumentPictureResult, parseDocumentPicture } from "./tool-results/document-picture";
import { WorkspaceFileCard } from "./tool-results/workspace";
import { parsePublishedArtifact } from "./tool-results/artifact";
import { PresentedFileCard } from "@/components/files";
import { parsePresentedFile } from "@/lib/presented-file";

const OUTPUT_TOOLS = new Set([
  "generate_image",
  "generate_speech",
  "generate_video",
  "computer_save_screenshot",
  "view_picture",
  "run_coding_agent",
  "write_file",
  "edit_file",
  "present_file",
  "present_project_file",
  "agenticos_present_project_file",
]);

const PRESENT_TOOLS = new Set([
  "present_file",
  "present_project_file",
  "agenticos_present_project_file",
]);

const WORKSPACE_WRITES = new Set(["write_file", "edit_file"]);

/** The tools spell one file `page.html` and `./page.html`. */
function samePath(path: string): string {
  return path.replace(/^\.\//, "");
}

export function resultText(call: ToolCall): string {
  return typeof call.result === "string"
    ? call.result
    : call.result === undefined
      ? ""
      : JSON.stringify(call.result);
}

/**
 * Files the turn published as an App after its last write to them.
 *
 * The App card is that file, live, so a file card above it would show one result
 * twice. A write after the last publish is a change the App does not hold, and
 * that file keeps its card.
 */
export function publishedSources(calls: readonly ToolCall[]): Set<string> {
  const published = new Set<string>();
  for (const call of calls) {
    const path = pathArg(call.args);
    if (call.status !== "completed" || path === null) continue;
    const name = toolLookupName(call);
    if (WORKSPACE_WRITES.has(name) && !failedWorkspaceWrite(call.result)) {
      published.delete(samePath(path));
    } else if (name === "publish_artifact" && parsePublishedArtifact(resultText(call))) {
      published.add(samePath(path));
    }
  }
  return published;
}

/** First completed write owns a path's card; later edits update that same file. */
export function producedCalls(calls: readonly ToolCall[]): ToolCall[] {
  const files = new Set<string>();
  const apps = publishedSources(calls);
  return calls.filter((call) => {
    const name = toolLookupName(call);
    if (call.status !== "completed" || !OUTPUT_TOOLS.has(name)) return false;
    if (name === "agenticos_present_project_file" && call.presentation_kind !== "platform") {
      return false;
    }
    if (WORKSPACE_WRITES.has(toolLookupName(call))) {
      if (failedWorkspaceWrite(call.result)) return false;
      const path = pathArg(call.args);
      if (path === null || files.has(path) || apps.has(samePath(path))) return false;
      files.add(path);
    }
    if (PRESENT_TOOLS.has(toolLookupName(call))) {
      // A refusal is a sentence for the model, not a card; one file is one card.
      const file = parsePresentedFile(resultText(call));
      if (file === null) return false;
      const key = JSON.stringify([file.origin, file.path]);
      if (files.has(key)) return false;
      files.add(key);
    }
    return true;
  });
}

/** What is drawn, spoken or filmed: its place is held while it is being made. */
const MADE = new Set(["generate_image", "generate_speech", "generate_video"]);

/** Whether this call is making something that will stand in the answer. */
export function makingMedia(call: ToolCall): boolean {
  return call.status === "running" && MADE.has(toolLookupName(call));
}

/** Produced files and media belong to the answer, never inside diagnostic disclosures. */
export function TurnProducedOutputs({
  calls,
  fileSource,
  live = false,
}: {
  calls: readonly ToolCall[];
  fileSource?: TurnFileSource;
  /** The turn is still running, so a workspace may not list what it just wrote. */
  live?: boolean;
}) {
  const filePanel = useChatWorkspace()?.filePanel;
  const finished = new Set(producedCalls(calls));
  const produced = calls.filter((call) => finished.has(call) || (live && makingMedia(call)));
  const drawn = produced.filter((call) => toolLookupName(call) === "generate_image");
  return produced.map((call) => {
    // Pictures drawn together are versions to choose from, so they stand side by side.
    if (drawn.length > 1 && drawn.includes(call))
      return call === drawn[0] ? <ProducedImages key={call.id} calls={drawn} /> : null;
    if (WORKSPACE_WRITES.has(toolLookupName(call))) {
      return <ProducedFile key={call.id} path={pathArg(call.args)!} fileSource={fileSource} />;
    }
    if (PRESENT_TOOLS.has(toolLookupName(call))) {
      const file = parsePresentedFile(resultText(call));
      return file && <PresentedFileCard key={call.id} file={file} live={live} panel={filePanel} />;
    }
    return <ProducedOutput key={call.id} call={call} fileSource={fileSource} />;
  });
}

const ProducedFile = memo(WorkspaceFileCard);

/** What the agent asked to be made, which captions it before it is there. */
function promptOf(call: ToolCall): string {
  return typeof call.args.prompt === "string" ? call.args.prompt : "";
}

function ProducedImages({ calls }: { calls: ToolCall[] }) {
  const surface = useMediaSurface();
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const images = calls.flatMap((call) => {
    const data = makingMedia(call)
      ? { prompt: promptOf(call), url: undefined }
      : parseGeneratedImage(resultText(call), surface, organizationId);
    return data ? [{ ...data, id: call.id }] : [];
  });
  return images.length > 0 && <GeneratedImages images={images} />;
}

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
  const mainChat = useMainChat();
  const name = toolLookupName(call);
  const result = useMemo(() => resultText(call), [call]);
  const making = makingMedia(call);
  if (name === "generate_image") {
    const data = making
      ? { prompt: promptOf(call), url: undefined }
      : parseGeneratedImage(result, surface, organizationId);
    return data && <GeneratedImageResult key={call.id} data={data} />;
  }
  if (name === "generate_speech") {
    const data = making
      ? { voice: typeof call.args.voice === "string" ? call.args.voice : "", url: undefined }
      : parseGeneratedSpeech(result, surface, organizationId);
    return (
      data && (
        <GeneratedSpeechResult
          key={call.id}
          data={data}
          transcript={mainChat && typeof call.args.text === "string" ? call.args.text : undefined}
        />
      )
    );
  }
  if (name === "generate_video") {
    const data = making
      ? { prompt: promptOf(call), url: undefined }
      : parseGeneratedVideo(result, surface, organizationId);
    return (
      data && (
        <GeneratedVideoResult
          key={call.id}
          data={{ ...data, ratio: askedRatio(call.args.aspect_ratio) }}
        />
      )
    );
  }
  if (name === "computer_save_screenshot") {
    const data = parseDesktopScreenshot(result, surface, organizationId);
    return data && <DesktopScreenshotResult key={call.id} data={data} />;
  }
  if (name === "view_picture") {
    const data = parseDocumentPicture(result, surface, organizationId);
    return data && <DocumentPictureResult key={call.id} data={data} />;
  }
  return parseCodingReport(result) === null ? null : (
    <CodingAgentResult toolCall={call} resultText={result} fileSource={fileSource} />
  );
});
