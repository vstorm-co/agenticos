//! The system's own chrome around the console: on iOS the status bar, the
//! keyboard and native sheets follow the console's theme, a tap on the status
//! bar scrolls the console to the top, and the keyboard has no browser form bar
//! (`NativeChromePlugin.swift`). Android draws none of it in the window's
//! style, so there the theme command does nothing.

use serde::{Deserialize, Serialize};
use tauri::plugin::{Builder, TauriPlugin};
#[cfg(target_os = "ios")]
use tauri::Manager;
use tauri::{AppHandle, Runtime};

/// The console's theme, as the person chose it.
#[derive(Serialize, Deserialize, Clone, Copy, Debug, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum InterfaceStyle {
    Light,
    Dark,
    System,
}

#[cfg(target_os = "ios")]
struct Native<R: Runtime>(tauri::plugin::PluginHandle<R>);

#[cfg(target_os = "ios")]
tauri::ios_plugin_binding!(init_plugin_native_chrome);

pub fn init<R: Runtime>() -> TauriPlugin<R> {
    Builder::new("native-chrome")
        .setup(|_app, _api| {
            #[cfg(target_os = "ios")]
            _app.manage(Native(_api.register_ios_plugin(init_plugin_native_chrome)?));
            Ok(())
        })
        .build()
}

#[derive(Serialize)]
struct Args {
    mode: InterfaceStyle,
}

/// Draw the status bar, the keyboard and the system's sheets in `mode`.
///
/// Async, so it runs off the main thread: the plugin sets the window's style
/// on the main thread and answers from there, which a synchronous command -
/// run on the main thread and waiting for that answer - would deadlock.
#[tauri::command]
pub async fn set_interface_style<R: Runtime>(
    app: AppHandle<R>,
    mode: InterfaceStyle,
) -> Result<(), String> {
    #[cfg(target_os = "ios")]
    {
        app.try_state::<Native<R>>()
            .ok_or("The native chrome is not set up.")?
            .0
            .run_mobile_plugin::<serde::de::IgnoredAny>("setInterfaceStyle", Args { mode })
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
    #[cfg(not(target_os = "ios"))]
    {
        let _ = (app, Args { mode });
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::InterfaceStyle;

    #[test]
    fn reads_the_consoles_theme_names() {
        for (name, style) in [
            ("light", InterfaceStyle::Light),
            ("dark", InterfaceStyle::Dark),
            ("system", InterfaceStyle::System),
        ] {
            let parsed: InterfaceStyle = serde_json::from_value(serde_json::json!(name)).unwrap();
            assert_eq!(parsed, style);
        }
        assert!(serde_json::from_value::<InterfaceStyle>(serde_json::json!("sepia")).is_err());
    }
}
