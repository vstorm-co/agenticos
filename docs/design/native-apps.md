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
- [x] Open the phone app on the console's own background instead of white. Two causes: the
  web view drew white until its first page, and the page itself was light until React had
  loaded, in a browser as well. What is left is the launch screen of iOS, about 0.4 s in the
  simulator: the system draws it before the app runs and knows only the phone's own theme.
- [x] Move the composer with the keyboard. It stood still for about 0.3 s and jumped, because
  the chat was laid out again for every frame of the keyboard, 30-77 ms each. It is now laid
  out once and slid. In the simulator one dismissal of two still started about 50 ms late, so
  this wants a look on a real iPhone.
- [ ] Cut the chat document (1.6 MB, never cached) and the 73-89 requests of an opening.

**Go on when** the last quarter of the long answer holds 50 frames per second with the
processor slowed four times. It was 10 and is now 36 to 41, so this is still open.

### 2. Shared foundation

**How the app reaches the server.** The app serves the packaged screens from an address of its
own, one for each server (`agenticos-console://acme.com.443.https`), and passes every `/api` request on to the server
(`desktop/core/src/console.rs`). The screens keep calling `/api`, as they do in the browser. So
`lib/api-client.ts` needs no second transport, the 201 routes under `app/api` work as they are
and the server needs no CORS change. Sockets go to the API directly, as they always did.

**The session is shared with the server's own pages.** The app adds the web view's cookies to a
request and takes the new ones off the answer. Every kind of sign-in therefore stays on the
server's pages, unchanged, and coming back from one lands on the packaged screens signed in. The
session cookies stay out of a script's reach. The short-lived access token does not, on the web
either: the sockets need it.

- [x] **Local entry.** `frontend/local` builds the same components without a Next.js server:
  small stand-ins for `next/link`, `next/navigation`, `next/dynamic` and `next/image`, and
  translations, fonts, branding and settings read at the start. The list of screens is read
  from the files, so a new one is included by itself. Every screen of the dashboard qualifies
  but the developer previews. Everything outside it opens from the server.
- [x] **Versions.** `GET /api/public/console` answers a contract number and the public
  settings. `lib/console-contract.ts` says when to raise it.
- [x] When the number differs, or the server is too old to answer, open the server's own
  console. The app remembers the last answer of each server it opens, so a known one starts on
  the device without asking first.
- [x] **The app's own address**, on iPhone. Uploads are read into memory before they are sent:
  WebKit hands the app a request with no body when that body holds a file. An answer reaches the
  page whole, which is enough while nothing under `/api` streams.
- [x] **Content security policy** for the packaged pages, written from the server's settings.
- [x] The server-rendered screens that only read an address.
- [ ] **Android.** Its web view does not give the app the body of a request at an address of the
  app's own. The way left is to answer the page and its files at the server's own address and let
  `/api` go to the network. WebKit offers no such thing, so the two differ.
- [ ] Progress of an upload, which does not reach the page at such an address.
- [x] `scripts/package_console.sh` runs in the release builds for iPhone and macOS, and in their
  checks. Neither has run on GitHub yet. Without the package an app opens every screen from the
  server, as before.

**Try it** against any running console:

```bash
cd frontend
bun run build:local
CONSOLE_SERVER=http://localhost:3000 bun run preview:local
```

On an iPhone, package the screens and build the app as `mobile/native-dev/README.md` says:

```bash
scripts/package_console.sh mobile
```

The build is 36 MB, 14 languages included. Each language is about 1.5 MB and loads alone.

**Checked in the iPhone simulator**, against a stand-in for the API that answers the chat itself:
sign-in on the server's page and back to the packaged chat, sign-out, a restart with the session
kept, an answer over the socket, a photo sent and shown, a change of language, a changed API
address, a server with another contract number (its own console opens, still signed in, and the
packaged one returns once the numbers agree) and no server at all. Not checked: a real iPhone, a
real agent's answer, two organizations, a refused permission.

**Go on when** sign-in, refresh, sign-out, switching organization and a refused permission
behave as they do in the browser, against a server one release older as well.

### 3. Chat and inbox on the device

- [ ] Conversation list, chat, and inbox with approvals, on a real iPhone.
- [x] Last conversations and inbox kept encrypted on the device, shown first and then
  refreshed. Removed on sign-out and on losing access to an organization.
- [x] The packaged screens open with the server's last known settings and check them
  behind the scenes. They waited for the server's answer before drawing anything.
- [x] Messages written without a network leave when it returns, also in a conversation of
  somebody else's. Tried in the simulator with the server cut off and restored: the
  message survived a restart, left by itself and was answered.
- [ ] A notification opens its conversation or case directly. The code for it exists and
  was not tried on a device in this stage.
- [x] Haptics on send and approve, swipe to settle a case.
- [x] Menus on long press: a message, and the rows of conversations and rooms.

**Go on when** the real components hold 50 frames per second on an iPhone and on a slower
Android phone. If they do not, the chat becomes native on the platform that failed.

### 4. The remaining screens

Rooms and the More menu, then dashboard, agents, skills, knowledge, tables, workflows,
settings and administration, in groups. Each group is checked against its web version with
the same screenshots, in both themes.

- [x] Every screen of the dashboard is in the package since stage 2. An app opened as a page
  of its own is now too. Onboarding, invitations and consent for an outside client stay on
  the server: they are opened from a web address or return to one.
- [x] Compared with the web version at phone size. It found the five organization screens
  (members, roles, groups, directory, retention) broken in the package: their layout reads the
  organization from the address, and the stand-in for Next.js gave that to pages only.
- [x] Rooms, project names and the agents above the chat list are kept on the device. An agent
  is kept at rest, since a copy cannot know what is running.
- [ ] Opening the other screens without a network. They say they could not load.
- [ ] Writing from each screen, compared with the web.

### 5. Android and desktop

- [ ] Android: the frame in Kotlin, an AAB build, a closed test on Google Play.
  Not started: neither an Android SDK nor the computer that has one was at hand.
- [x] **macOS.** The console, blobby and quick ask open from the package, with the same code as
  the iPhone (`desktop/core/src/console.rs`). All three windows change over together: they share
  one session, and two addresses renewing it at once would end it. A packaged page gets only the
  commands a console page had, never those of the connection pages, such as installing Docker.
  A small window now follows the console's organization; before, one opened first asked for
  everything without an organization.
- [x] Tried on macOS with a development build: a first start from the server, the next one with
  only data requests, the readiness screen reading the Mac's permissions, settings from the menu,
  blobby, quick ask. Not tried: sign-in and sign-out, files, the microphone, a changed server.
- [ ] **Windows and Linux** keep the server's console. The code is shared and was not tried there,
  so it is switched off.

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

Keyboard dismissal and the start were read frame by frame from recordings of the iOS 26.5
simulator, a debug build.

Opening the chat until the composer is there, warm cache, Chromium at phone size, processor
four times slower. The slow network adds 150 ms to every request; the packaged files are
exempt from it, as they are on a device:

| Date | Network | From the server | Local |
|---|---|---|---|
| 2026-12-31 | Same computer | 1.3-1.8 s | 1.2-2.1 s |
| 2026-12-31 | 150 ms, 10 Mbit/s | 3.6-3.8 s | 1.2-1.9 s |

The start of the packaged app in the iPhone simulator, a debug build, every request held for
8 seconds by a proxy. Before, the screen stayed empty for about 10 seconds; on 2027-01-02 the
chat, the Inbox row, the navigation and the composer were drawn within about 2 seconds.

All 58 screens without a parameter were opened both ways as an administrator: same
address and the same text, apart from two whose lists were still loading and which matched
when opened alone. Screens with a parameter, writing, and looks were not compared.
