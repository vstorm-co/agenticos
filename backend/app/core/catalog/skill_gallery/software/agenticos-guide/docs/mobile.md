# The phone app

Native privacy covers hide account content before iOS and Android capture app-switcher previews, including when biometric locking is off. Returning to the app still follows its biometric policy. Notifications and other non-authentication links do not cancel an OAuth sign-in already waiting in the system browser.

Native OAuth uses S256 PKCE. The app retains a private verifier; the callback carries only its public challenge. The verifier is sent in the exchange request body, never a URL. Signing out clears native phone notification previews.

The console works in a phone's browser, and it can be added to a home screen as an
app. The AgenticOS phone app, for iOS and Android, adds what only an app can do:
the lock screen, the Dynamic Island, widgets, the Share sheet, push while it is
closed, and a lock of its own. Like the [desktop app](desktop.md) it is a shell
around the deployment's own console, so the sign-in, the permissions and the
tenant checks are the console's.

> **Screenshot pending — the phone app, a live activity and the widgets.**

It is a [Tauri](https://tauri.app) app in `mobile/`, with the native halves -
Swift for iOS, Kotlin for Android - under `mobile/src-tauri/`.

## Availability and self-installation

!!! info "iPhone on the App Store, Android for development"

    The iPhone app is on the [App Store](https://apps.apple.com/app/agenticos-by-vstorm/id6841941462). It connects to an AgenticOS
    deployment operated by you or your organization; we do not provide a hosted
    AgenticOS server. Android is not on Google Play and has no supported release
    download: build and install it yourself, as described below.

The **Apps** workflow builds an Android debug APK and an unsigned iOS simulator
app. These are development checks, not store releases. An iOS simulator build
cannot be installed on a physical iPhone. Running on a real device requires your
own signing and provisioning for the app and its extensions.

From a clone, install Rust and the platform toolchain: Xcode on macOS for iOS,
or the Android SDK, NDK and JDK for Android. Then:

```bash
cd mobile
bun install --frozen-lockfile
bun run ios        # iOS development on macOS
# or
bun run android    # Android development
```

Enter the address of your deployment when the app starts. It must be reachable
from the phone; `localhost` on a phone refers to the phone, not your development
computer. The [browser/home-screen version](#installing-the-console-instead)
remains an option without building the native app.

The welcome screen offers **Scan a code** and **Enter the address**, and below
them **I don't have a server**. That screen explains that AgenticOS runs on a
server the phone connects to, that a company may already run one, and that the
desktop app runs AgenticOS on a computer. **Get the desktop app** opens the
[GitHub release](https://github.com/vstorm-co/agenticos/releases/latest) in the
system browser. A desktop app's local workspace answers on that computer's
loopback only, so the screen says plainly that the phone needs a server it can
reach; the phone cannot connect to the local workspace.

The release workflow opts in to each platform separately. Android uses
`AGENTICOS_MOBILE_RELEASES_ENABLED=true`. iOS uses
`AGENTICOS_TESTFLIGHT_ENABLED=true` and the signing configuration in
[app releases](desktop.md#installers-and-updates). With
`AGENTICOS_APP_STORE_SUBMISSION_ENABLED=true`, a release that changed the app also goes
to App Store review. Regular CI builds remain enabled.

## Signing in

Scanning shows the target account’s name and email first. Confirm the account to sign in; cancel leaves the current session unchanged. Previewing never consumes the code or extends its one-minute lifetime.

**Settings → Mobile app** in the console shows a QR code; scanning it with the app
lets you confirm signing in as you. Showing one asks you to confirm it's you if you signed in
a while ago. A code works once, for a minute, while the console session that showed it is
still signed in, and the phone's session
is opened only after confirmation, under the phone's own name. Typing the server's
address and signing in works too. The session survives restarts, and the app
locks behind Face ID, Touch ID or the fingerprint after five minutes away.

**Active sessions**, under Settings → Account & security, lists every signed-in device:
"AgenticOS for iOS 0.2.0" for the app, the browser otherwise, and which of them
receive push. Revoking one there signs that app out at once.

To erase a regular account, open **Settings → Account & security → Delete account**. Confirm that it is you if you signed in a while ago.

If an initial connection or sign-in return has not finished loading after 30
seconds, the app returns to the server form with the saved address and a
connection message. Retry or enter another address. A cached offline page that
loads successfully stays open.

## Connection readiness and saved servers

From sign-in or registration, tap **Switch server** to open saved connections.

After signing in, **Finish setting up this phone** checks the account, an available
published agent, app lock and notifications. Existing accounts receive the same
review when settings are still missing. Continue postpones optional setup; revisit
it under **Settings → Mobile app**. A changed set of missing settings is reviewed
again. Camera access is requested when scanning, microphone access when starting
voice, never by readiness checks. Denied iOS notifications offer a system-settings
button; returning to the app rechecks the permission.

**Settings → Mobile app → Switch server** opens saved connections. Give a server a
name, scan another pairing code, or enter another address. Up to 20 servers are
kept. Existing installations migrate their current address automatically. Returning
to a saved server opens its chat and uses its persistent session. Cookies and
offline storage are not copied between origins; signing out or changing account
continues to clear that account's device cache. Different saved servers must use
different hostnames: cookies are not isolated by port. Removing a saved entry does
not erase its browser storage; sign out first before sharing the phone.

Switching unregisters push from the previous server before opening the picker;
connectivity to that server is required if it has a push registration. Enable push
on the next server explicitly. The app does not keep background push from several
servers enabled together. Organization-managed server and lock policies take
precedence; disabling the app lock requires device authentication.

Switching also clears old Live Activities, pending actions and widget pins.
Native notification taps are bound to the sign-in that registered push, so a
delayed notification cannot open a different server’s conversation.

Changing the bound account clears already displayed Android notifications.
Switching servers also removes pinned agents from the iOS app-icon quick actions.


## Notification privacy

Approval Live Activities show the action and the agent requesting it. Open the approval to see its arguments and decide.

Phone notification preferences belong to the current sign-in. **Settings →
Notifications** can hide notification text; chat settings can mute a conversation.
Both are applied on the server before an APNs or Web Push payload is sent, so they
work with the app closed. A visible, focused chat renews a 90-second suppression
lease every 30 seconds. Leaving the chat or putting the app in the background
clears focus; a process killed without cleanup leaves at most the lease lifetime.
These choices affect push, not the in-app inbox or ongoing Live Activities.

The test reports acceptance by the push service, not confirmed display on a
particular phone. Check the lock screen or notification center. Android uses
UnifiedPush and offers an ntfy installation guide when no distributor is installed;
iOS reports a missing organization APNs configuration separately from denied OS
permission. No Firebase dependency is added.


## Push

| Where | Through | Turned on in |
|---|---|---|
| iPhone | Apple's push service, with the organization's own APNs key (Admin → Settings) | The app's Settings → Notifications |
| Android | ntfy (ntfy.sh or a company's own server), not Google's | The app's Settings → Notifications, with the ntfy app installed |
| A browser, or the console added to a home screen | Web Push, with the deployment's own key | Settings → Notifications |

Each event's notifications - email, push - are chosen per event under Settings →
Notifications, where a channel's column header also turns it on or off for every
event at once. A notification opens its page through the app's lock.

A message in a room or a direct message reaches the phones and browsers of the
other people in it, unless they have read it within a few seconds. A reply in a
thread reaches the people who wrote in that thread. A room shows one
notification at a time, the newest. Nothing is sent about a room you muted or
from somebody you blocked, and during **Focus** it arrives without a sound. A
message that names you is told as a mention instead. An agent's answer in your
own chat reaches you when you have left it.

Push registered by a sign-in stops when that session is revoked or expires. A
linked token is delivered to only when its session belongs to the same user.
Older subscriptions with no recorded session retain their standing permission;
remove and register them again to bind them to the current device.

APNs previews are shortened to fit the complete 4 KiB payload; an oversized
routing URL opens the dashboard instead. An APNs topic or environment mismatch
keeps the device registration so an administrator can repair the configuration.
If at least one device accepted a push before the delivery deadline, the sweep
marks it sent rather than retrying devices already notified.


## Outside the app

**Live activities** - the lock screen and the Dynamic Island on iOS, an ongoing
notification on Android - show what is live for you:

- your runs in progress, with a clock, but not
  [platform work](https://vstorm-co.github.io/agenticos/governance/#what-the-dashboards-aggregates-show);
- an approval waiting for you, with Review approval;
- a question an agent is waiting on you to answer, which opens its conversation;
- a voice call in progress, with its clock, saying when the agent asks something.

After you unlock the app, **Review approval** opens that request in the queue.
The app checks that it is still pending and shows its arguments. Choose Approve
or Reject in the app. If the request is no longer available, close the notice
to return to the list. Older links open the queue without making a decision.

**Widgets.** The glance widget counts the approvals waiting for you and your runs
in flight, with the time they were counted, and the share of the organization's
monthly budget left when it has a cap. The pinned agents widget opens a new chat
with an agent you pinned on its page; on Android the pin also places a launcher
shortcut wearing the agent's face. The counts are the console's own, refreshed
whenever it reads them.

On iPhone, the quick chat widget opens a new chat, Inbox or Agents. Its voice
buttons start dictation or a call. The recent chats widget links to up to two
of your conversations. It shows the agent name and time, without the chat
title or message text. It skips muted and archived chats. Hiding notification
previews also hides the list. Open the app to refresh it.

**Shortcuts.** The app icon's long-press menu, Shortcuts and Siri, the Action
Button and Control Center on iOS, and a Quick Settings tile on Android start a
voice call, dictation, a new chat or the approvals.

**Share to AgenticOS.** Any app's Share sheet offers AgenticOS: text, links,
photos and files (up to 20 MB each) land in a new message. Nothing is attached
while the app is locked.

## In the app

- **Who answers.** The selected agent appears at the top center of the chat. Tap the name to pick an agent or workflow for the next message. Tap `+` to change the model or approval mode, or to attach a file. In a long list, search by name or description. Use the star to set the default agent for new chats.
- **Panels and lists.** Pull down on a panel’s handle or title to close it. Release after a short, slow pull to keep the panel open. When you go straight back from a detail page, the list highlights the row you opened if it is still available.
- **Date range.** In Overview or Activity, tap the period and choose **Custom range**. Tap two dates in either order. You can switch months between taps. Tap **Back** to return to the presets without applying a range.
- **Inbox.** Decide one thing at a time: the card shows what is asked, with its answers under your thumb, and **Later** moves on. **Show as a list** brings the rows back; a filter always shows a list. In the list, open a finding’s conversation from the row, or start a discussion with an agent. The menu holds the remaining actions.
- **Chat on a phone.** Use `+` to choose Camera, Photos or Files. On iPhone and Android the selected picker opens directly. If it fails, retry from the composer without losing your draft. Tap an attachment to preview it before sending. The microphone dictates into the draft. When voice calls are available, Call is the primary action on an empty draft and becomes Send after you add text or an attachment. Swipe sideways through Inbox one item at a time. Tap the editor to fold away Inbox and suggested prompts. Sending a message dismisses the keyboard.
- **Dictation on iPhone.** If the agent uses server dictation, its provider transcribes the audio. Otherwise, allow speech recognition when iOS asks. You can dictate for up to one minute at a time, or less if your organization sets a shorter limit.
- **Touch controls.** On a narrow workflow canvas, open the zoom menu to tidy the graph. The hand, selection and fit buttons and the dataset case actions have separate touch targets.
- **Gestures.** Swipe a waiting approval right to approve it or left to reject it,
  and pull a page down to read it again, with a haptic tap when letting go would
  act.
- **Pages move like the phone's own.** A page opened slides in from the trailing
  edge and one gone back to from the leading edge. Reduced motion turns it off.
- **The phone's own chrome.** On iPhone the status bar, the keyboard and the
  system's sheets follow the console's theme rather than only the phone's. Tap
  the status bar to scroll back to the top. The keyboard opens without the
  browser's previous, next and Done bar; drag the page to put it away.
- **A title that stays in view.** Once a page's title scrolls up under the top
  bar, the bar shows it. A switch ticks under the finger as it flips.
- **Navigation bar.** A bar at the foot of the screen opens **Chat**, **Inbox**, a
  new chat, **Rooms** and **More**, the full menu. It is gone in an open
  conversation, whose menu is at the top, and while you type. You see only the
  pages you may open.
- **Phone menu.** Floating buttons open navigation and chat settings. Tap **Reply** below the latest answer or hold the space beside any message to open its actions. Hold the text itself to select it. Hold a conversation or a room in a list to open its menu. In the account menu, opening Language closes Appearance and vice versa.
  In the app and in a phone browser, **Chat** keeps search,
  the organization switcher, New chat, Inbox and notifications in reach.
  In a chat, the menu lists your conversations. Your account
  stays at the bottom.
  Select **Developer** for all the pages available to you. Each browser or app
  remembers its own choice. Swipe right to go back in Settings, Admin and detail views.
  On top-level pages, swipe right to open the menu. Swipe left to close the menu.
  Swipe across an Inbox card to browse the other items.
- **Editing documents.** Tap the pencil in the app preview to edit a draft. Formatting tools sit above the keyboard. Swipe across the toolbar for more tools. Open **⋯** for source, history, linked data and sharing.
- **Attachments on iPhone.** Photos and Files open at half height. Drag
  the handle up to see more, or swipe down to cancel.
- **Consent before the first message.** The phone app asks once per account
  before anything is sent to a model. The prompt names the AI providers and
  models configured in your organization. The composer opens after you agree,
  and the agreement is stored with the account, so a reinstall or a second
  phone does not ask again. See
  [data protection](https://vstorm-co.github.io/agenticos/data-protection/#what-leaves-the-deployment).
- **Report and block.** The flag under a message
  [reports it](https://vstorm-co.github.io/agenticos/governance/#reported-messages) and can block a teammate.
- **Round buttons and sheets.** The top bar's buttons are round and float over
  the page, and its edge shows only once the page runs under it. A sheet has its
  close button on the right and its title centred. Tap the line above an answer,
  such as "Worked for 12s · 3 steps", to open its steps in a sheet, on a
  timeline.

The sign-in form and chat fit the visible area above the keyboard, including
the status bar and home indicator. Touch controls keep a full tap target even
when their icon is small; actions such as copying and dismissing tips remain
visible without hovering. Native sign-in is not covered by the browser cookie
banner.

## Without a network

The phone app, the desktop app and the console added to a home screen keep a copy
on the device for seven days: the conversation list, the twenty conversations
opened last with their newest files, the lists of rooms, projects and agents, the
Inbox, the approvals queue, and the dashboard's spend, failures and conversations to
pick up again. The copy is sealed
with a key no script can read out and deleted on sign-out, on a switch of
organization or on losing access to it; a plain browser tab keeps nothing.

Conversations, rooms, the Inbox, approvals and agents show their copy at once, also with a
network, and the server's answer replaces it when it arrives.

Offline, the console shows the saved copy and when it was saved. Queued
messages survive closing the app. The open chat sends waiting messages when
the connection returns. In the chat list a paper plane marks each chat with
unsent messages; open it to send them. Resume paused messages in the chat. A message
the server refused stays marked “Not sent” with the reason until you retry or
remove it.

## Installing the console instead

In a browser that can install it, a strip under the console's header offers to:
its own window, push and a home-screen icon, without the native extras above. On
an iPhone it says how - Share, then Add to Home Screen. Dismissed once, it does not
come back in that browser.

## Device management

An organization can set the server the app connects to, lock it so the person
cannot point the app elsewhere, and force the biometric lock on or off - keys
`serverUrl`, `serverLocked` and `biometricLock` (`person` | `on` | `off`) in
Android's managed configurations and iOS's managed app configuration (AppConfig).
A policy that cannot be read is ignored rather than locking anybody out.

## Where it sits in the tree

- `mobile/src-tauri/src/` - the Rust plugins the console calls: live activities
  (`live.rs`), widgets (`widget.rs`), pins, share, push and managed configuration.
- `mobile/src-tauri/ios/Sources/AgenticOSNative/` - the iOS plugins and the types
  the widget extension shares with the app.
- `mobile/src-tauri/gen/apple/Widgets/` - the widgets, controls and live activity.
- `mobile/src-tauri/gen/android/` - the Android project: the plugins, the widgets
  and their layouts.
- `frontend/src/components/mobile/` - the console's half: what is live, the widget's
  counts, the actions the app hands back.

## Recap

- **The console stays on the server.** The app opens it and adds the phone's own
  surfaces.
- **Live outside the app**: runs, approvals, questions and calls on the lock
  screen; counts, budget and pinned agents on widgets.
- **Push without Google** on Android, with the organization's own key on iPhone.
- **A copy on the device**, sealed, for when there is no network.
