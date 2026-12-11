/**
 * An answer's Markdown as the words a reader sees, for places that quote it in a
 * line or two - a reply's quote, the message a long press lifts - where a
 * renderer would be too much and `**` and link targets read as noise.
 * Formatting marks go, a link keeps its text, an image its description.
 */
export function markdownAsText(markdown: string): string {
  return markdown
    .replace(/```[^\n]*\n?/g, "")
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^\s{0,3}(#{1,6}|>|[-*+]|\d+\.)\s+/gm, "")
    .replace(/(\*\*|__|~~|`)/g, "")
    .replace(/(^|[\s(])[*_]([^*_\n]+)[*_](?=[\s).,!?:;]|$)/g, "$1$2");
}
