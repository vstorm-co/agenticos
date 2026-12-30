"use client";

import { Camera, FileUp, Image as ImageIcon, Mic, Paperclip, PhoneCall, Plus } from "lucide-react";
import { ProjectIcon as FolderKanban } from "@/components/icons/product-icons";
import { useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";

import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import {
  ActionSheetButton,
  ActionSheetGroup,
  ActionSheetHeader,
} from "@/components/ui/action-sheet";
import { useShell } from "@/hooks/use-shell";
import { useMainChat } from "./main-chat-context";
import { ChatComposerMenu } from "./chat-composer-menu";
import type { AttachSource } from "@/lib/mobile/attach";

export type { AttachSource };

interface ComposerSheetProps {
  /** Attaches a file from where the person picks; absent where a message is words alone. */
  onAttach?: (source: AttachSource) => void;
  /**
   * Starts dictating into a draft, where Send has taken the microphone's place;
   * absent while the microphone itself is on the row.
   */
  onVoice?: () => void;
  /** Picks the project a new chat starts in; absent once the chat exists. */
  onProject?: () => void;
  /** That choice as a list beside the menu at a desk, instead of the dialog. */
  projectPanel?: (close: () => void) => ReactNode;
  /** The project the chat is in or will start in: named on its row, marked on the `+`. */
  project?: ComposerProject | null;
  /** What the agent can be pointed at - its skills, its connections - a row a kind. */
  offers?: readonly ComposerAction[];
  /** A voice call with the agent, as one more row; absent where none is offered. */
  call?: ComposerCall;
  /** What the place the message is written in adds, a room's poll for one. */
  extra?: readonly ComposerAction[];
  /**
   * More rows for the phone's sheet: the controls that sit beside the composer
   * at a desk - the call, the model and approvals, the context used - which a
   * phone's single row has no room for.
   */
  phoneRows?: ReactNode;
  disabled?: boolean;
}

/**
 * The call row. `off` is why the agent takes no call, for somebody who can turn
 * calls on: the row is drawn muted with it, and opens where calls are set up.
 */
export interface ComposerCall {
  label: string;
  run: () => void;
  off?: string;
  disabled?: boolean;
}

/** A chat's project as the `+` shows it; `open` goes to its files and instructions. */
export interface ComposerProject {
  name: string;
  open: () => void;
}

export interface ComposerAction {
  key: string;
  icon: typeof Paperclip;
  label: string;
  description?: string;
  muted?: boolean;
  disabled?: boolean;
  /** Opens beside the row at a desk, in place of `run`. */
  panel?: (close: () => void) => ReactNode;
  /** A phone's sheet shows the panel too, rather than running `run`. */
  inSheet?: boolean;
  run?: () => void;
}

/**
 * What a message can be given besides text, behind one `+`.
 *
 * A row of bare icons - a paperclip, a microphone - says nothing to somebody who
 * has not met them, and grew by one icon per thing the composer learned. Each
 * action here has a name and a line saying what it does. At a desk they open as a
 * menu over the `+`; on a phone as an action sheet of full-width rows, the way
 * messaging apps offer them (#2066).
 */
export function ComposerSheet({
  onAttach,
  onVoice,
  onProject,
  projectPanel,
  project,
  offers = [],
  call,
  extra = [],
  phoneRows,
  disabled,
}: ComposerSheetProps) {
  const mainChat = useMainChat();
  const ios = useShell()?.platform === "ios";
  const t = useTranslations("chat.input");
  const [sheetOpen, setSheetOpen] = useState(false);
  // A new chat picks its project here; one that has begun opens the one it is in.
  const openProject = onProject ?? project?.open;
  const actions: ComposerAction[] = [
    ...(onAttach
      ? [
          {
            key: "attach",
            icon: Paperclip,
            label: t("attachFile"),
            description: t("attachFileHint"),
            run: () => onAttach("files"),
          },
        ]
      : []),
    ...(onVoice
      ? [
          {
            key: "voice",
            icon: Mic,
            label: t("voiceInput"),
            run: onVoice,
          },
        ]
      : []),
    // Picked, the row names the project.
    ...(openProject
      ? [
          {
            key: "project",
            icon: FolderKanban,
            label: project ? t("projectNamed", { name: project.name }) : t("project"),
            description: !project
              ? t("projectHint")
              : onProject
                ? t("projectChangeHint")
                : t("projectOpenHint"),
            panel: onProject ? projectPanel : undefined,
            run: openProject,
          },
        ]
      : []),
    ...offers,
    ...(call
      ? [
          {
            key: "call",
            icon: PhoneCall,
            label: call.label,
            description: call.off,
            muted: call.off !== undefined,
            disabled: call.disabled,
            run: call.run,
          },
        ]
      : []),
    ...extra,
  ];
  const trigger = (className: string, onClick?: () => void) => (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      onClick={onClick}
      disabled={disabled}
      className={className}
      data-chat-attach-trigger
      aria-label={t("addToMessage")}
      title={project ? t("projectNamed", { name: project.name }) : t("addToMessage")}
    >
      <Plus className="text-muted-foreground h-5 w-5" />
      {project && (
        // The project is chosen behind the `+`, so the `+` says something is.
        <span
          data-testid="composer-project-mark"
          aria-hidden
          className="bg-foreground absolute top-1.5 right-1.5 size-1.5 rounded-full"
        />
      )}
    </Button>
  );

  // A room's composer may have nothing to add: no `+` then, rather than an empty menu.
  if (actions.length === 0 && !phoneRows) return null;

  if (mainChat) {
    const menuActions =
      ios && onAttach
        ? [
            ...SOURCES.map(({ source, icon }) => ({
              key: source,
              icon,
              label: t(`source.${source}`),
              run: () => onAttach(source),
            })),
            ...actions.filter(({ key }) => key !== "attach"),
          ]
        : actions;
    return (
      <ChatComposerMenu
        actions={menuActions}
        disabled={disabled}
        marked={project ? t("projectNamed", { name: project.name }) : undefined}
      >
        {phoneRows}
      </ChatComposerMenu>
    );
  }

  return (
    <>
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger asChild>
          {trigger("relative hidden h-9 w-9 shrink-0 data-[state=open]:bg-accent md:inline-flex")}
        </DropdownMenuTrigger>
        <DropdownMenuContent
          align="start"
          side="top"
          sideOffset={8}
          className="w-80 rounded-xl p-1.5"
        >
          {actions.map((action) => (
            <DropdownMenuItem
              key={action.key}
              onSelect={action.run}
              disabled={action.disabled}
              className="items-start gap-3 rounded-lg px-3 py-2"
            >
              <action.icon className="text-muted-foreground mt-0.5 size-4 shrink-0" aria-hidden />
              <span className="min-w-0">
                <span className="block text-sm font-medium">{action.label}</span>
                {action.description && (
                  <span className="text-muted-foreground block text-xs leading-snug">
                    {action.description}
                  </span>
                )}
              </span>
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>

      {trigger("relative h-9 w-9 shrink-0 md:hidden", () => setSheetOpen(true))}
      {/* A phone's sheet, the way a messenger's is: where a file comes from as
          three tiles, then the rest as grouped rows (#2066, #2097). */}
      <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
        <SheetContent side="bottom" className="bg-background rounded-t-3xl">
          <ActionSheetHeader
            title={t("addToMessage")}
            closeLabel={t("closeSheet")}
            onClose={() => setSheetOpen(false)}
          />
          <div className="flex flex-col gap-3 px-4 pt-2 pb-4">
            {onAttach && (
              <div className="grid grid-cols-3 gap-2">
                {SOURCES.map(({ source, icon: Icon }) => (
                  <button
                    key={source}
                    type="button"
                    disabled={disabled}
                    onClick={() => {
                      setSheetOpen(false);
                      onAttach(source);
                    }}
                    className="bg-card active:bg-card/70 flex h-24 flex-col items-center justify-center gap-2 rounded-2xl text-sm font-medium"
                  >
                    <Icon className="size-6" aria-hidden />
                    {t(`source.${source}`)}
                  </button>
                ))}
              </div>
            )}
            <ActionSheetGroup>
              {actions
                .filter((action) => action.key !== "attach")
                .map((action) => (
                  <ActionSheetButton
                    key={action.key}
                    icon={action.icon}
                    label={action.label}
                    hint={action.muted ? action.description : undefined}
                    muted={action.muted}
                    disabled={action.disabled}
                    onClick={() => {
                      setSheetOpen(false);
                      action.run?.();
                    }}
                  />
                ))}
            </ActionSheetGroup>
            {phoneRows ? <ActionSheetGroup>{phoneRows}</ActionSheetGroup> : null}
          </div>
        </SheetContent>
      </Sheet>
    </>
  );
}

const SOURCES: readonly { source: AttachSource; icon: typeof Camera }[] = [
  { source: "camera", icon: Camera },
  { source: "photos", icon: ImageIcon },
  { source: "files", icon: FileUp },
];
