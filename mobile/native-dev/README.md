# AgenticOS Dev on iPhone

Dev uses the same Tauri shell and hosted Next.js console as the regular phone app. It has a separate bundle identifier, display name and URL scheme. Installing over a previous Dev build preserves its server selection and WebKit data.

The phone opens the paired console at `/chat`. Chat and Developer use the same conversation, draft, permissions, API and socket. The switch in the drawer changes navigation and which controls the console loads. The shell handles keyboard geometry, haptics, device attachments, dictation and app lock. Refresh the console to pick up a deployed frontend. Rebuild Dev for changes to native code or the bridge.

## Build locally

Use an Apple silicon Mac with Xcode, XcodeGen, the generated Tauri iOS assets and Rust with the `aarch64-apple-ios` or `aarch64-apple-ios-sim` target. Run from `mobile/native-dev`. Use the same development team and Dev bundle identifier as the installation being updated. Keep the store bundle identifier separate.

```sh
DEV_TEAM="$TEAM" DEV_BUNDLE="$BUNDLE" ./build.sh device
xcrun devicectl device install app --device "$PHONE" .build/iphoneos/Build/Products/Debug-iphoneos/AgenticOSDev.app
```

For a simulator, run `./build.sh simulator` and install the app under `.build/iphonesimulator/Build/Products/Debug-iphonesimulator/`.

To carry the console's screens in the app instead of opening each from the server, run `../../scripts/package_console.sh mobile` before `./build.sh`. Run it again after a change in `frontend/`. Delete `../ui/console` to go back.

## Check the shared chat

Open an existing conversation, type a draft and add a photo or file. Switch between Chat and Developer in the drawer and check that the draft and attachment stay in place. In a long conversation, scroll back during a reply, then return to the newest message. Drag across a message and scroll a wide code block horizontally. Neither should start a reply. Tap Reply below the latest answer and check that the quoted message appears in the composer.

## Check the iPhone widgets

The Dev target embeds its own WidgetKit extension. Both targets share a
Keychain access group scoped to the Dev identifier for counts, pinned agents
and recent chat links. The store app keeps its separate App Group. Dev uses a
built-in avatar for pins. Widget links use the `agenticos-dev` scheme.

Sign in, open Chats and add the widgets under **AgenticOS Dev** on the Home
Screen. Check that shortcuts and recent chats open Dev. Hide notification
previews and verify that recent chats disappear after the widget refreshes.
Sign out and check that counts, pins and recent chats clear.

## Check the system file picker

Set the phone to light mode and the console to dark. Open **+** and choose **Files**. Check the names, dates, search field and toolbar in both the half-height and expanded sheets. Cancel, reopen and attach a file. Verify that the draft stays in place. Repeat with the two appearances reversed, then check that **Photos** still follows the console.
