"use client";

import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { jsonProblem } from "@/lib/json-problem";
import { cn } from "@/lib/utils";

interface JsonProblemMessageProps {
  text: string;
  /** What a field's `aria-describedby` points at. */
  id?: string;
  className?: string;
}

/** Says where JSON text is wrong and why, or renders nothing when it is valid. */
export function JsonProblemMessage({ text, id, className }: JsonProblemMessageProps) {
  const t = useTranslations("jsonProblem");
  const problem = jsonProblem(text);
  if (problem === null) return null;
  return (
    <p id={id} className={cn("text-destructive-ink text-xs", className)}>
      {t(problem.kind, { line: problem.line, column: problem.column })}
    </p>
  );
}

interface JsonFormatButtonProps {
  text: string;
  /** The text, pretty-printed. */
  onFormat: (formatted: string) => void;
  disabled?: boolean;
}

/** Re-indents JSON text. Only valid text can be formatted, so it is off for the rest. */
export function JsonFormatButton({ text, onFormat, disabled }: JsonFormatButtonProps) {
  const t = useTranslations("jsonProblem");
  const formattable = text.trim() !== "" && jsonProblem(text) === null;
  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      disabled={disabled || !formattable}
      onClick={() => onFormat(JSON.stringify(JSON.parse(text), null, 2))}
    >
      {t("format")}
    </Button>
  );
}
