"use client";

import { common, createLowlight } from "lowlight";
import { useMemo, useRef } from "react";

import { toReact } from "@/components/files/code-highlight";

import { CodeEditorField, type CodeEditorProps } from "./code-editor-field";

// The set the chat's fenced blocks use, so the colours are the same `hljs-*`
// classes; Python and JavaScript, the two a code step has, are in it.
const lowlight = createLowlight(common);

export function CodeEditor(props: CodeEditorProps) {
  const area = useRef<HTMLTextAreaElement>(null);
  const underlay = useRef<HTMLPreElement>(null);
  const { language } = props;
  // Textarea selection offsets count each line break as a single character.
  const value = props.value.replace(/\r\n?/g, "\n");
  const highlighted = useMemo(
    () => toReact(lowlight.highlight(language, `${value}\n`).children),
    [language, value],
  );

  return (
    <CodeEditorField
      {...props}
      value={value}
      area={area}
      underlay={underlay}
      highlighted={highlighted}
    />
  );
}
