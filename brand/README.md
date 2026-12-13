# AgenticOS brand

The AgenticOS identity, "Blobby A": a pale blue character with two dark eyes, a
violet fold and an orange sun stands in for the first A of the name. Write the
name as **AgenticOS** in text, accessible names and `alt`; never add a second A
or a separate name beside the full logo.

| File | Use |
|---|---|
| `logo-light.svg`, `logo-dark.svg` | The full logo on light and dark backgrounds: README, documentation, the console's sidebar. PNG copies are fallbacks. |
| `mark.svg`, `mark-dark.svg` | The character alone, transparent, on light and dark backgrounds. |
| `app-icon-1024.png` | The icon with its own background: desktop and phone apps. |
| `favicon.ico`, `icon-180.png`, `icon-192.png`, `icon-512.png` | The browser tab, home screen and installed-app icons. |
| `social-preview.png` | GitHub's social card (1280x640). |
| `open-graph.png` | The 1200x630 card a shared link unfurls as. |
| `colors.css`, `colors.json` | The identity palette. It is for brand surfaces; the console's semantic colours stay as they are. |

`frontend/scripts/gen-logo.ts` writes the copies other surfaces read from these
files: `bun run gen:logo` in `frontend/`. The character's face comes from
[`blobatar`](https://github.com/Alain00/blobatar) (`Blobatar-MIT.txt`).
