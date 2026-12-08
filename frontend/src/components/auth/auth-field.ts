/**
 * A text field on the sign-in and sign-up pages: the page's own white with a
 * light edge, rather than the console's filled field with its darker border.
 * Those pages are one white surface, and a grey well with a dark rim read as
 * heavier than the form it sat in; focus and invalid states stay the shared
 * control's. 36px from `md`, as the buttons beside it.
 */
export const AUTH_FIELD =
  "bg-card border-input enabled:hover:bg-card enabled:hover:border-foreground/30 max-md:min-h-11 md:h-9";
