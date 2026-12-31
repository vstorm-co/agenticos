import {
  Bold,
  Code,
  Italic,
  KeyboardOff,
  List,
  ListOrdered,
  Quote,
  Redo2,
  Undo2,
} from "lucide-react";
import { useTranslations } from "next-intl";
import type { Command } from "prosemirror-state";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";
import { blockStyle, commandFor, type formatStatus } from "./document-format";

const tools = [
  ["bold", Bold],
  ["italic", Italic],
  ["code", Code],
  ["quote", Quote],
  ["bullets", List],
  ["numbers", ListOrdered],
  ["undo", Undo2],
  ["redo", Redo2],
] as const;

export function DocumentToolbar({
  status,
  execute,
  dismissKeyboard,
  children,
}: {
  status: ReturnType<typeof formatStatus>;
  execute: (command: Command) => void;
  dismissKeyboard: () => void;
  children: ReactNode;
}) {
  const t = useTranslations("appDocuments");
  return (
    <div
      role="group"
      aria-label={t("format")}
      className="bg-background md:in-[[class~='group/document']:has(.ProseMirror:focus)]:border-foreground/25 flex min-w-0 shrink-0 items-center border-t max-md:order-last md:mx-auto md:mt-4 md:max-w-[calc(100%-2rem)] md:rounded-2xl md:border md:shadow-sm"
    >
      <div
        className="flex min-w-0 flex-1 [scrollbar-width:none] items-center gap-0.5 overflow-x-auto overscroll-x-contain px-2 py-1.5 max-md:[&_button]:min-h-10 max-md:[&_button]:min-w-10 [&>*]:shrink-0"
        data-no-edge-swipe
      >
        <NativeSelect
          className="h-8 w-auto max-w-36 border-transparent bg-transparent pl-1.5 text-sm max-md:max-w-32 max-md:text-base"
          aria-label={t("style")}
          value={status.level}
          onChange={(e) => execute(blockStyle(Number(e.target.value)))}
        >
          <option value={0}>{t("paragraph")}</option>
          {[1, 2, 3, 4, 5, 6].map((level) => (
            <option key={level} value={level}>
              {t("heading", { level })}
            </option>
          ))}
        </NativeSelect>
        {tools.map(([name, Icon]) => {
          const history = name === "undo" || name === "redo";
          return (
            <Button
              key={name}
              type="button"
              variant="ghost"
              size="icon-sm"
              className={name === "undo" ? "aria-pressed:bg-accent ms-2" : "aria-pressed:bg-accent"}
              disabled={history && !status[name]}
              aria-label={t(name)}
              aria-pressed={history ? undefined : status[name]}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => execute(commandFor(name, status[name]))}
            >
              <Icon aria-hidden />
            </Button>
          );
        })}
        <div className="flex items-center max-md:contents md:ms-2 md:border-s md:ps-2">
          {children}
        </div>
      </div>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className="me-1 hidden size-11 shrink-0 rounded-full max-md:in-[[class~='group/document']:has(.ProseMirror:focus)]:inline-flex"
        aria-label={t("hideKeyboard")}
        onMouseDown={(event) => event.preventDefault()}
        onClick={dismissKeyboard}
      >
        <KeyboardOff aria-hidden />
      </Button>
    </div>
  );
}
