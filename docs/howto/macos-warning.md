# Why macOS shows a warning

AgenticOS releases for Mac are signed with the Developer ID Application certificate of VSTORM SP Z O O and notarized by Apple. A DMG downloaded from the [releases page](https://github.com/vstorm-co/agenticos/releases/latest) opens without the **Apple could not verify this app** dialog. Opening the app does not grant it screen or microphone access.

## If the warning still appears

Releases up to 1.117.0 used a self-signed certificate and were not notarized. If you are installing one of those, move the app to Applications, try opening it once, then use **System Settings → Privacy & Security → Open Anyway** if your organization permits this. Follow [Apple's instructions](https://support.apple.com/en-us/102445). Do not disable Gatekeeper globally.

A current release that still shows the warning was not downloaded from the project, or was changed after signing. Delete it and download it again from the releases page.

## Install from the command line

`brew install --cask vstorm-co/agenticos/agenticos` and the [project installer](https://github.com/vstorm-co/agenticos/blob/main/scripts/install_macos.sh) install the release for your Mac. The script checks the release checksum and the committed publisher fingerprint. It stops on a missing or malformed pin response, a signature mismatch or a failed checksum. Before publishing the Homebrew checksum, the release workflow mounts both Mac images and verifies each app against the committed publisher fingerprint. A missing pin, invalid signature or different signer stops publication.

## Keep permissions across updates

Screen Recording and Microphone permissions are tied to the app's signing identity. The first update from a self-signed release to a notarized one changes that identity, so macOS asks for these permissions once more. Later releases keep the same certificate and the grants with it. Enable only the permissions you need in the app's setup or macOS settings.

## Configure release signing

Maintainers store the Developer ID certificate as base64 P12 in `APPLE_CERTIFICATE`, with `APPLE_CERTIFICATE_PASSWORD`, `APPLE_SIGNING_IDENTITY`, `APPLE_TEAM_ID`, `APPLE_ID` and an app-specific `APPLE_PASSWORD` as secrets in `apps-release`, and set the repository variable `AGENTICOS_MACOS_SIGNING_ENABLED=true`. Commit only the certificate's public SHA-1 fingerprint in `scripts/macos_signing_identity.txt`, never the P12 or its password. The [desktop release configuration](../desktop.md#installers-and-updates) lists every secret.

With the variable off, releases fall back to the stable self-signed certificate made by `scripts/create_macos_signing_cert.sh`. Those releases are not notarized, and the pin must name that certificate instead.
