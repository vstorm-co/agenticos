#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export IPHONEOS_DEPLOYMENT_TARGET=16.0 CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_DEV_INCREMENTAL=false
case "${1:-simulator}" in
  device)
    triple=aarch64-apple-ios
    sdk=iphoneos
    : "${DEV_TEAM:?Set DEV_TEAM to your development team}"
    : "${DEV_BUNDLE:?Set the existing Dev bundle identifier}"
    destination="generic/platform=iOS"
    signing=(-allowProvisioningUpdates -allowProvisioningDeviceRegistration "DEVELOPMENT_TEAM=$DEV_TEAM" "DEV_APP_ID=$DEV_BUNDLE")
    ;;
  simulator)
    triple=aarch64-apple-ios-sim
    sdk=iphonesimulator
    destination="generic/platform=iOS Simulator"
    # Signed for this Mac alone: without it the app has no keychain, and WebKit
    # cannot store the key that seals the copy kept on the device.
    signing=(CODE_SIGN_IDENTITY=- CODE_SIGN_STYLE=Manual DEVELOPMENT_TEAM=)
    ;;
  *) exit 2 ;;
esac
if [[ "${DEV_BUNDLE:-}" == co.vstorm.agenticos ]]; then
  echo "Use a development bundle identifier." >&2
  exit 2
fi
export TAURI_CONFIG
TAURI_CONFIG=$(printf '{"identifier":"%s","productName":"AgenticOS Dev","version":"0.1.5","plugins":{"deep-link":{"mobile":[{"scheme":["agenticos-dev"],"appLink":false}]}}}' "${DEV_BUNDLE:-co.vstorm.agenticos.devsim}")
cargo rustc --crate-type staticlib --manifest-path ../src-tauri/Cargo.toml --locked \
  --target "$triple" --lib --features tauri/custom-protocol -j4
mkdir -p "Libs/$sdk"
ln -sf "../../../src-tauri/target/$triple/debug/libagenticos_mobile.a" "Libs/$sdk/libagenticos_mobile.a"
xcodegen generate
xcodebuild -quiet -project AgenticOSDev.xcodeproj -scheme AgenticOSDev -configuration Debug \
  -derivedDataPath ".build/$sdk" -destination "$destination" -sdk "$sdk" \
  "${signing[@]}" build
