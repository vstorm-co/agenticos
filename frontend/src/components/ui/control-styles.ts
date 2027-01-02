/** Visible for keyboard users, including forced-colour mode where shadows disappear. */
export const CONTROL_FOCUS =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring";

/**
 * A field shows focus on its own edge: a text field is focus-visible on every
 * click, and the offset ring buttons use drew a second, glowing frame around
 * it. The outline still carries the state in forced-colour mode.
 */
export const FIELD_FOCUS =
  "focus-visible:outline-1 focus-visible:-outline-offset-1 focus-visible:outline-foreground/70 focus-visible:border-foreground/70";

export const CONTROL_DISABLED = "disabled:cursor-not-allowed disabled:opacity-50";

/** Search chrome keeps its focus marker inside the clipped overlay edge. */
export const SEARCH_FIELD_FOCUS =
  "has-[:focus-visible]:outline-2 has-[:focus-visible]:-outline-offset-2 has-[:focus-visible]:outline-ring";

export const CONTROL_INVALID =
  "aria-invalid:border-destructive-ink aria-invalid:focus-visible:border-destructive-ink aria-invalid:focus-visible:outline-destructive-ink";

/** Shared surface and states for text fields, selects and multiline fields. */
export const FORM_CONTROL = `${FIELD_FOCUS} ${CONTROL_DISABLED} ${CONTROL_INVALID} border-field-border bg-field text-foreground placeholder:text-muted-foreground/70 placeholder:font-sans enabled:hover:border-foreground/50 enabled:hover:bg-control w-full min-w-0 rounded-xl border transition-[background-color,border-color,box-shadow,color] duration-[var(--duration-fast)]`;

/** A visible secondary action surface on both the page and a card. */
export const SECONDARY_CONTROL =
  "border-control-edge bg-control text-foreground hover:bg-control-hover active:bg-control-active";

/** Shared trigger for toolbar filters, whether single- or multi-select. */
export const FILTER_CONTROL = `${CONTROL_FOCUS} border border-field-border text-foreground hover:bg-control-hover active:bg-control-active data-[state=open]:bg-control-active bg-transparent h-(--field-height) gap-1.5 rounded-xl px-2.5 py-1 text-sm font-normal focus-visible:border-foreground/50`;

/** Highlight stays visible on both card and popover surfaces. */
export const MENU_ITEM_FOCUS =
  "focus:bg-foreground/[0.09] focus:text-foreground data-[highlighted]:bg-foreground/[0.09] focus:[&_.text-muted-foreground]:text-foreground/80 data-[highlighted]:[&_.text-muted-foreground]:text-foreground/80";

/** Native menu buttons cannot use muted: it equals the floating surface in dark themes. */
export const MENU_BUTTON_HOVER = "enabled:hover:bg-foreground/[0.09] enabled:hover:text-foreground";

/** Command palettes retain the same highlight while focus stays in their search field. */
export const COMMAND_ITEM_FOCUS =
  "aria-selected:bg-foreground/[0.09] aria-selected:text-foreground data-[selected=true]:bg-foreground/[0.09] data-[selected=true]:text-foreground aria-selected:[&_.text-muted-foreground]:text-foreground/80 data-[selected=true]:[&_.text-muted-foreground]:text-foreground/80";

/**
 * Floating surfaces share their appearance across routes, including portals.
 *
 * They open and close with keyframes. `transition-none` stops the duration below
 * from also transitioning every property: a panel sized from its trigger gets that
 * width a frame after it mounts, and would otherwise shrink visibly into place from
 * the width of the screen.
 */
export const FLOATING_PANEL =
  "panel text-popover-foreground rounded-2xl transition-none duration-[var(--duration-panel)] data-[state=closed]:duration-120";

/** Geometry and states shared by menu actions, choices and command results. */
export const MENU_ROW =
  "touch:min-h-11 relative flex min-h-9 cursor-default touch-manipulation items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm outline-none select-none transition-colors duration-[var(--duration-fast)] [&[data-disabled]:not([data-disabled=false])]:pointer-events-none [&[data-disabled]:not([data-disabled=false])]:opacity-50 [&>svg]:pointer-events-none [&>svg]:size-4 [&>svg]:shrink-0 [&:not([class*='text-destructive'])>svg:first-child:not([class*='text-'])]:text-muted-foreground";

export const MENU_LABEL = "text-muted-foreground px-2.5 py-2 text-xs font-medium";
export const MENU_SEPARATOR = "bg-border mx-1 my-1 h-px";

/** A disclosure is an action, not another bordered field. */
// i18n-exempt: Tailwind control class tokens, never rendered as interface copy.
export const DISCLOSURE_TRIGGER = `${CONTROL_FOCUS} text-muted-foreground hover:bg-muted/45 hover:text-foreground active:bg-muted/60 touch:min-h-10 flex min-h-9 w-fit max-w-full items-center gap-2 rounded-md px-2 text-left text-sm font-medium transition-colors duration-[var(--duration-fast)]`;

export const CHOICE_SURFACE =
  "border-input bg-field inline-flex max-w-full items-center gap-0.5 rounded-xl border p-0.5";
// i18n-exempt: Tailwind control class tokens, never rendered as interface copy.
export const CHOICE_OPTION = `${CONTROL_FOCUS} ${CONTROL_DISABLED} touch-hit inline-flex min-h-9 touch-manipulation items-center justify-center gap-1.5 rounded-lg px-3 py-1 text-sm transition-colors duration-[var(--duration-fast)]`;

/** Native radio/checkbox controls in rich choice cards keep browser semantics. */
// i18n-exempt: Tailwind control class tokens, never rendered as interface copy.
export const NATIVE_CHOICE = `${CONTROL_FOCUS} accent-foreground shrink-0 cursor-pointer disabled:cursor-not-allowed disabled:opacity-50`;

/** Page links and in-page tabs share a visual language, not ARIA roles. */
export const TAB_TRIGGER = `${CONTROL_FOCUS} touch:min-h-11 inline-flex min-h-8 shrink-0 touch-manipulation items-center justify-center gap-2 rounded-xl px-2.5 py-1.5 text-sm font-medium whitespace-nowrap transition-colors duration-[var(--duration-fast)] hover:bg-foreground/[0.04] hover:text-foreground`;

/** Primary destinations and recent projects share one navigation rhythm and selection. */
export const SIDEBAR_NAV_LINK = `${CONTROL_FOCUS} sidebar-nav-link touch:min-h-11 relative flex h-8 shrink-0 items-center rounded-lg text-sm text-foreground/80 transition-colors duration-[var(--duration-fast)] focus-visible:-outline-offset-2 hover:bg-foreground/5 hover:text-foreground aria-[current=page]:bg-nav-active aria-[current=page]:font-medium aria-[current=page]:text-foreground aria-[current=page]:hover:bg-nav-active`;

/**
 * A phone's chrome buttons: round, frosted and floating, as a phone's own apps
 * draw the controls over their content. A group shares one pill of them.
 */
export const ROUND_CHROME =
  "pressable-icon bg-background/80 text-foreground pointer-events-auto inline-flex size-11 items-center justify-center rounded-full border border-foreground/[0.06] shadow-sm backdrop-blur-md [&_svg]:size-5";
