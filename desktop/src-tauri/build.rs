// Every command the shell defines, declared so that Tauri checks each one
// against a capability. Without this list the shell's own pages may call any
// command and a remote page none; with it, each window - local or the
// console's - is granted exactly the commands it uses, in `capabilities/` and
// in `console::GRANTS`.
const COMMANDS: &[&str] = &[
    "native_browser_view",
    "native_browser_input",
    "oauth_verifier",
    "server_url",
    "startup_notice",
    "connect",
    "page_error",
    "show_console",
    "change_server",
    "open_chat",
    "desktop_retry_screenshot",
    "desktop_readiness",
    "desktop_request_permission",
    "desktop_is_focused",
    "desktop_activity",
    "desktop_state",
    "set_appearance",
    "set_blobby",
    "save_blobby_position",
    "resize_blobby",
    "blobby_menu",
    "set_window_preferences",
    "notify",
    "set_badge",
    "open_in_console",
    "set_shortcut",
    "resize_quick_ask",
    "hide_quick_ask",
    "quick_ask_pinned",
    "set_quick_ask_pinned",
    "set_quick_ask_picker_open",
    "take_context_files",
    "open_accessibility_settings",
    "take_shared",
    "pin_agent",
    "unpin_agent",
    "onboarding_state",
    "set_onboarding_language",
    "onboarding_permissions",
    "request_onboarding_permission",
    "local_status",
    "local_instances",
    "update_local",
    "set_up_local",
    "use_local",
    "resume_local",
    "open_docker_download",
    "open_consent",
    "download_docker",
    "open_docker",
    "finish_onboarding",
    "device_status",
    "device_link",
    "device_unlink",
    "local_allow_computer",
    "local_revoke_computer",
    "routine_choose_folder",
    "routine_allow",
    "routine_grants",
    "routine_revoke",
    "local_grants",
    "local_pick_folder",
    "local_revoke",
    "local_set_own_instructions",
    "local_files",
    "local_file",
    "external_agents",
    "external_save_agent",
    "external_muse_account",
    "external_cli_account",
    "external_cancel_muse_account",
    "external_remove_agent",
    "external_agent_options",
    "local_agents",
    "local_agent_prepare",
    "local_agent_options",
    "local_agent_sign_in",
    "local_agent_sign_out",
    "local_skills",
    "local_services",
    "local_save_service",
    "local_remove_service",
];

fn main() {
    let platform =
        std::path::PathBuf::from(std::env::var_os("CARGO_MANIFEST_DIR").expect("Cargo sets its manifest directory"))
            .join("../../backend/pyproject.toml");
    println!("cargo:rerun-if-changed={}", platform.display());
    let source = std::fs::read_to_string(platform).expect("the platform manifest exists");
    let version = source
        .lines()
        .map(str::trim)
        .skip_while(|line| *line != "[project]")
        .skip(1)
        .take_while(|line| !line.starts_with('['))
        .find_map(|line| {
            line.strip_prefix("version = \"")
                .and_then(|value| value.strip_suffix('"'))
        })
        .expect("the platform has a version");
    println!("cargo:rustc-env=AGENTICOS_PLATFORM_VERSION={version}");
    let mut attributes =
        tauri_build::Attributes::new().app_manifest(tauri_build::AppManifest::new().commands(COMMANDS));
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows")
        && std::env::var("CARGO_CFG_TARGET_ENV").as_deref() == Ok("msvc")
    {
        // Tauri's resource manifest reaches binaries, but not the library test
        // harness. Mock windows also link Common Controls v6: without a manifest
        // those tests fail in the Windows loader before any test can run.
        // Use the same linker-based embedding as Tauri's own API example:
        // https://github.com/tauri-apps/tauri/blob/dev/examples/api/src-tauri/build.rs
        attributes = attributes.windows_attributes(tauri_build::WindowsAttributes::new_without_app_manifest());
        let manifest = std::path::PathBuf::from(
            std::env::var_os("CARGO_MANIFEST_DIR").expect("Cargo sets its manifest directory"),
        )
        .join("windows-app-manifest.xml");
        println!("cargo:rerun-if-changed={}", manifest.display());
        println!("cargo:rustc-link-arg=/MANIFEST:EMBED");
        println!("cargo:rustc-link-arg=/MANIFESTINPUT:{}", manifest.display());
    }
    tauri_build::try_build(attributes).expect("failed to run tauri-build");
}
