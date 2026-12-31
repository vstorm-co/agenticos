# Native-feeling apps: decision and plan

Status: in progress. Decided 2026-12-31. This page is for maintainers and is not published.

## Decision

Keep Tauri on phones and desktop. Move the console's screens into the app package, so
that a screen opens from the device and only its data comes from the server. Put a thin
native frame around them: keyboard, screen stack, gestures, haptics.

One set of components serves the browser, iPhone, Android and desktop. The look does not
change.

"Local" here means the screen's code: markup, styles and scripts. Agents, models and the
database stay on the server.

### Why

- **It is fast enough in a prototype.** The same long answer ran at 60 frames per second in
  a bundled Tauri page, in SwiftUI and in Expo, in the iOS simulator. Today's page ran at
  50-55, ending at 43-49. The prototypes had no tool cards, approvals or code colours, so 60
  is a ceiling.
- **The console is mostly browser code already.** Of 114 pages, 68 are client components in
  full and 19 are async server components. There are no server actions.
- **One design to maintain.** A native chat would exist three times: web, Swift, Kotlin.

### What was rejected

| Option | Reason |
|---|---|
| Native chat in SwiftUI and Compose | Every chat change is made three times. It stays the fallback for the chat alone |
| Expo | A second shell beside the desktop one, and new chat views. The fallback if one native chat for both phones matters more than reuse |
| Fully native, Kotlin Multiplatform, Flutter | 114 pages and about 336,000 lines of components to draw again |
| Capacitor | The same webview in a different shell; does not remove a cause |
| Electron | Rewrites or wraps about 23,700 lines of Rust and does not speed up the chat |

The prototypes and their measurements are on the branch
`claude/native-apps-research-47e0a4`, in `prototypes/native-apps`.

## What stays on the server

- Public pages: published artifacts, shared links, the embed widget.
- Sign-in through an outside account, which has to return to a web address.
- Any screen not moved yet. It opens from the server inside the app, as it does today, so
  the app is complete at every stage.

## Stages

Each stage is useful by itself and has a condition for going on.

### 1. Lighten today's console

Helps the browser, phones and desktop at once, whatever happens later.

- [x] Draw a streamed answer block by block, and keep finished blocks.
- [x] Keep a new word from restyling the whole page. Tailwind's `group-has-*` ends in `*`,
  so each of eight such rules made the browser recalculate every element for every word:
  14.2 ms a word, now 2.7 ms. `frontend/src/app/has-selectors.test.ts` keeps them out.
- [x] Write streamed text into the chat at most every 80 ms. Each delta used to render the
  whole chat screen, up to a hundred times a second.
- [ ] Render only the answer, not the chat screen, when text arrives. This is what still
  separates the slowed processor from the target.
- [ ] Open the phone app on the console's own background instead of white.
- [ ] Move the composer with the keyboard without leaving it behind on dismissal.
- [ ] Cut the chat document (1.6 MB, never cached) and the 73-89 requests of an opening.

**Go on when** the last quarter of the long answer holds 50 frames per second with the
processor slowed four times. It was 10 and is now 36 to 41, so this is still open.

### 2. Shared foundation

- [ ] **Data.** `lib/api-client.ts` is the one way out. Give it a second transport that
  calls the API directly. In the browser it keeps using the 201 routes under `app/api`; 165
  of them are 30 lines or shorter, and each still has to be checked for work of its own.
- [ ] **Session.** The browser keeps its cookies. The app keeps tokens in the system's
  secure storage, never in page storage.
- [ ] **Versions.** The app states the oldest server it can talk to, and the server the API
  version it speaks. When they do not match, the app opens the server's own page.
- [ ] **Local entry.** A build of the same components without a Next.js server: routing,
  translations, branding and public settings read on the device.
- [ ] **Server allowlist.** CORS and the content security policy accept the app's origin and
  nothing broader.

**Go on when** sign-in, refresh, sign-out, switching organization and a refused permission
behave as they do in the browser, against a server one release older as well.

### 3. Chat and inbox on the device

- [ ] Sign-in, conversation list, chat.
- [ ] Inbox with approvals.
- [ ] Last conversations and inbox kept encrypted on the device, shown first and then
  refreshed. Removed on sign-out and on losing access to an organization.
- [ ] Messages written without a network leave when it returns. The outbox for this exists.
- [ ] A notification opens its conversation or case directly.
- [ ] Haptics on send and approve, menus on long press, swipe to settle a case.

**Go on when** the real components hold 50 frames per second on an iPhone and on a slower
Android phone. If they do not, the chat becomes native on the platform that failed.

### 4. The remaining screens

Rooms and the More menu, then dashboard, agents, skills, knowledge, tables, workflows,
settings and administration, in groups. Each group is checked against its web version with
the same screenshots, in both themes.

### 5. Android and desktop

- [ ] Android: the frame in Kotlin, an AAB build, a closed test on Google Play.
- [ ] Desktop: the same local screens in the existing app.

## Risks

- **Versions.** Clients run their own servers at different releases. Today a page always
  matches its server; a local one may be older or newer. This is the main cost of the plan.
- **Corrections take longer.** A fix to a local screen reaches a phone with a store release.
- **Size.** The console's scripts are about 40 MB before compression.
- **Security.** A local page holding a session is a new target. Tokens stay out of page
  storage, and pages opened from a server keep their present, narrower rights.
- **Store review.** Apple may judge an app that only repackages a site (guideline 4.2).
  Local screens, widgets and live activities help; that is an expectation, not a ruling.

## Needed from the maintainer

- A Google Play account, and a signing key for Android.
- An iPhone and a slower Android phone for stage 3.

## Measurements

The long answer: 18 repeats of a paragraph, list, table and code block over 14 seconds, in
Chromium at phone size, the socket mocked. Frames per second by quarter:

| Date | Build | Processor | Quarters |
|---|---|---|---|
| 2026-12-31 | Before | 4x slower | 22, 15, 12, 10 |
| 2026-12-31 | Before | full speed | 60, 60, 50, 40 |
| 2026-12-31 | Blocks only | 4x slower | 20, 15, 12, 9 |
| 2026-12-31 | Without the page-wide rules | 4x slower | 21, 21, 21, 17 |
| 2026-12-31 | All three changes, first run | 4x slower | 47, 49, 49, 41 |
| 2026-12-31 | All three changes, second run | 4x slower | 38, 34, 38, 36 |
| 2026-12-31 | All three changes | full speed | 60, 60, 60, 59 |
