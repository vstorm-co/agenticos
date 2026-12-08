//! Native notifications, sent by the console and answered here.
//!
//! The console decides what is worth a notification - it reads the inbox and the
//! approval queue with its own session, and the shell has none - and asks the
//! shell to show it. A click on one opens the console where the notification
//! points. An approval also carries Approve and Reject; the shell cannot decide
//! it either, so the choice goes back to the console window, which makes the same
//! request its own Approve button would.
//!
//! On macOS delivery goes through `UNUserNotificationCenter`, the same API the
//! readiness probe asks permission with. The notification plugin delivers
//! through the legacy `NSUserNotificationCenter`, and macOS refuses every
//! message from a legacy client once the app has used the modern one.

use std::collections::VecDeque;
use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, Manager, Runtime};
#[cfg(not(target_os = "macos"))]
use tauri_plugin_notification::{Action, ActionPerformed, ActionType, NotificationExt};

pub const APPROVAL_EVENT: &str = "desktop:approval";
const APPROVAL_TYPE: &str = "approval";
const APPROVE: &str = "approve";
const REJECT: &str = "reject";
const TAP: &str = "tap";
/// What `UNUserNotificationCenter` reports for a click on the notification itself.
#[cfg(any(target_os = "macos", test))]
const UN_DEFAULT_ACTION: &str = "com.apple.UNNotificationDefaultActionIdentifier";
/// How many notifications are remembered for their click. One that scrolled out
/// of the Notification Centre long ago answers a click by opening the console.
const REMEMBERED: usize = 100;
const MAX_TEXT: usize = 500;

/// A notification the console asks for.
#[derive(Deserialize, Debug, Clone, PartialEq)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Notice {
    /// A row of the inbox: a run that finished or failed, a budget alert, a share.
    Inbox { title: String, body: String, path: String },
    /// A tool call waiting for a decision, decidable from the notification.
    Approval {
        title: String,
        body: String,
        path: String,
        approval_id: String,
        approve_label: String,
        reject_label: String,
    },
}

impl Notice {
    fn path(&self) -> &str {
        match self {
            Notice::Inbox { path, .. } | Notice::Approval { path, .. } => path,
        }
    }
}

/// A decision taken on a notification, for the console to carry out.
#[derive(Serialize, Clone, Debug, PartialEq)]
pub struct Decision {
    pub approval_id: String,
    pub approved: bool,
}

/// What a click on a shown notification leads to.
#[derive(Clone, Debug, PartialEq)]
enum Target {
    Open(String),
    Decide { path: String, approval_id: String },
}

#[derive(Default)]
pub struct Delivered {
    next: AtomicI32,
    shown: Mutex<VecDeque<(i32, Target)>>,
}

impl Delivered {
    fn remember(&self, target: Target) -> i32 {
        let id = self.next.fetch_add(1, Ordering::Relaxed).wrapping_add(1);
        if let Ok(mut shown) = self.shown.lock() {
            if shown.len() == REMEMBERED {
                shown.pop_front();
            }
            shown.push_back((id, target));
        }
        id
    }

    fn target(&self, id: i32) -> Option<Target> {
        let shown = self.shown.lock().ok()?;
        shown
            .iter()
            .find(|(shown_id, _)| *shown_id == id)
            .map(|(_, t)| t.clone())
    }
}

/// What to do about an action on a notification, given where it pointed.
#[derive(Debug, PartialEq)]
pub enum Outcome {
    Open(String),
    Decide(Decision),
    Nothing,
}

fn outcome(action: &str, target: Option<Target>) -> Outcome {
    match (action, target) {
        (APPROVE | REJECT, Some(Target::Decide { approval_id, .. })) => Outcome::Decide(Decision {
            approval_id,
            approved: action == APPROVE,
        }),
        (TAP, Some(Target::Open(path) | Target::Decide { path, .. })) => Outcome::Open(path),
        _ => Outcome::Nothing,
    }
}

/// A path inside the console, and nothing else: a notification is text from the
/// server, and what it opens must stay on the server the person chose.
pub fn is_console_path(path: &str) -> bool {
    path.starts_with('/') && !path.starts_with("//") && !path.contains('\\') && !path.contains("://")
}

fn bounded(text: &str) -> String {
    text.chars().take(MAX_TEXT).collect()
}

/// The action a `UNNotificationResponse` identifier stands for, in the names the
/// plugin uses elsewhere: a click on the notification is a tap.
#[cfg(any(target_os = "macos", test))]
fn action_of(identifier: &str) -> &str {
    if identifier == UN_DEFAULT_ACTION {
        TAP
    } else {
        identifier
    }
}

pub async fn show<R: Runtime>(app: &AppHandle<R>, notice: Notice) -> Result<(), String> {
    if !is_console_path(notice.path()) {
        return Err(format!("{} is not a page of the console.", notice.path()));
    }
    #[cfg(target_os = "macos")]
    {
        // The centre accepts or refuses the request in its completion handler,
        // after `show` has returned: wait for it, so a refusal such as denied
        // permission reaches the console as an error.
        let added = mac::show(&app.state::<Delivered>(), &notice)?;
        added
            .await
            .map_err(|_| "The notification was not delivered.".to_string())?
    }
    #[cfg(not(target_os = "macos"))]
    {
        plugin_show(app, &app.state::<Delivered>(), notice)
    }
}

#[cfg(not(target_os = "macos"))]
fn plugin_show<R: Runtime>(app: &AppHandle<R>, delivered: &Delivered, notice: Notice) -> Result<(), String> {
    let notifications = app.notification();
    let builder = match &notice {
        Notice::Inbox { title, body, path } => notifications
            .builder()
            .id(delivered.remember(Target::Open(path.clone())))
            .title(bounded(title))
            .body(bounded(body)),
        Notice::Approval {
            title,
            body,
            path,
            approval_id,
            approve_label,
            reject_label,
        } => {
            // Registered on every approval rather than once: the labels are the
            // console's, in the console's language, and the person may have
            // switched it since the last one.
            notifications
                .register_action_types(vec![ActionType::builder(APPROVAL_TYPE)
                    .actions(vec![
                        Action::builder(APPROVE, bounded(approve_label)).build(),
                        Action::builder(REJECT, bounded(reject_label)).destructive(true).build(),
                    ])
                    .build()])
                .map_err(|e| e.to_string())?;
            notifications
                .builder()
                .id(delivered.remember(Target::Decide {
                    path: path.clone(),
                    approval_id: approval_id.clone(),
                }))
                .title(bounded(title))
                .body(bounded(body))
                .action_type_id(APPROVAL_TYPE)
        }
    };
    builder.show().map_err(|e| e.to_string())
}

/// Route an action on a notification: open the console, or hand it a decision.
#[cfg(not(target_os = "macos"))]
pub fn on_action(app: &AppHandle, performed: &ActionPerformed) {
    let target = performed
        .notification()
        .and_then(|shown| app.state::<Delivered>().target(shown.id()));
    route(app, performed.action_id(), target);
}

fn route(app: &AppHandle, action: &str, target: Option<Target>) {
    match outcome(action, target) {
        Outcome::Open(path) => {
            if let Err(e) = crate::open_in_console_at(app, &path) {
                eprintln!("notification: {e}");
            }
        }
        Outcome::Decide(decision) => {
            if let Err(e) = app.emit_to(crate::WINDOW, APPROVAL_EVENT, decision) {
                eprintln!("notification: {e}");
            }
        }
        Outcome::Nothing => {}
    }
}

/// Answer clicks on this app's notifications from now on. Called once, at setup.
#[cfg(target_os = "macos")]
pub fn install(app: &AppHandle) {
    mac::install(app);
}

#[cfg(target_os = "macos")]
mod mac {
    use std::ffi::{c_char, CStr, CString};
    use std::sync::Mutex;

    use block2::{Block, RcBlock};
    use objc2::rc::{autoreleasepool, Retained};
    use objc2::runtime::{AnyObject, NSObject};
    use objc2::{class, define_class, msg_send, AnyThread, DefinedClass};
    use tauri::{AppHandle, Manager};
    use tokio::sync::oneshot;

    use super::{action_of, bounded, route, Delivered, Notice, Target, APPROVAL_TYPE, APPROVE, REJECT};

    #[link(name = "UserNotifications", kind = "framework")]
    extern "C" {}

    /// `UNNotificationActionOptionAuthenticationRequired`.
    const AUTHENTICATION_REQUIRED: usize = 1 << 0;
    /// `UNNotificationActionOptionDestructive`.
    const DESTRUCTIVE: usize = 1 << 1;
    /// `UNNotificationPresentationOptionBanner | List | Sound`: shown while the
    /// app is in front too. The console already skips what it should not show.
    const PRESENT: usize = 16 | 8 | 2;

    define_class!(
        // SAFETY: NSObject has no subclassing requirements, and the class does
        // not implement Drop.
        #[unsafe(super(NSObject))]
        #[name = "AgenticOSNotificationDelegate"]
        #[ivars = AppHandle]
        struct Delegate;

        impl Delegate {
            #[unsafe(method(userNotificationCenter:didReceiveNotificationResponse:withCompletionHandler:))]
            fn did_receive(&self, _center: *mut AnyObject, response: *mut AnyObject, done: &Block<dyn Fn()>) {
                let app = self.ivars();
                // SAFETY: UserNotifications passes a valid UNNotificationResponse,
                // whose notification, request and identifiers are never nil.
                let (action, id) = unsafe {
                    let action: *mut AnyObject = msg_send![response, actionIdentifier];
                    let notification: *mut AnyObject = msg_send![response, notification];
                    let request: *mut AnyObject = msg_send![notification, request];
                    let id: *mut AnyObject = msg_send![request, identifier];
                    (rust_string(action), rust_string(id))
                };
                let target = id
                    .and_then(|id| id.parse::<i32>().ok())
                    .and_then(|id| app.state::<Delivered>().target(id));
                if let Some(action) = action {
                    route(app, action_of(&action), target);
                }
                done.call(());
            }

            #[unsafe(method(userNotificationCenter:willPresentNotification:withCompletionHandler:))]
            fn will_present(&self, _center: *mut AnyObject, _notification: *mut AnyObject, done: &Block<dyn Fn(usize)>) {
                done.call((PRESENT,));
            }
        }
    );

    /// A Rust copy of an NSString, or None for nil.
    ///
    /// # Safety
    /// `string` must be nil or a valid NSString.
    unsafe fn rust_string(string: *mut AnyObject) -> Option<String> {
        if string.is_null() {
            return None;
        }
        // SAFETY: the caller passes a valid NSString; UTF8String lives as long as
        // the surrounding autorelease pool, and is copied out at once.
        let utf8: *const c_char = unsafe { msg_send![string, UTF8String] };
        if utf8.is_null() {
            return None;
        }
        // SAFETY: UTF8String returns a NUL-terminated C string.
        Some(unsafe { CStr::from_ptr(utf8) }.to_string_lossy().into_owned())
    }

    /// An autoreleased NSString. A NUL from the server cannot cross into a C
    /// string, so it is dropped.
    ///
    /// # Safety
    /// Call inside an autorelease pool, and use the result only within it.
    unsafe fn ns_string(text: &str) -> *mut AnyObject {
        let text = CString::new(text.replace('\0', "")).unwrap_or_default();
        // SAFETY: a NUL-terminated UTF-8 string, copied by NSString.
        unsafe { msg_send![class!(NSString), stringWithUTF8String: text.as_ptr()] }
    }

    pub(super) fn install(app: &AppHandle) {
        let delegate: Retained<Delegate> = {
            let this = Delegate::alloc().set_ivars(app.clone());
            // SAFETY: NSObject's init on a freshly allocated instance.
            unsafe { msg_send![super(this), init] }
        };
        // SAFETY: setDelegate: takes any object answering the protocol's
        // optional methods, which Delegate implements with their signatures.
        unsafe {
            let center: *mut AnyObject = msg_send![class!(UNUserNotificationCenter), currentNotificationCenter];
            let _: () = msg_send![center, setDelegate: &*delegate];
        }
        // The centre holds its delegate weakly, and this one answers for the
        // whole life of the app: leak it on purpose.
        let _ = Retained::into_raw(delegate);
    }

    /// Submits the notification; the receiver yields the centre's answer.
    pub(super) fn show(
        delivered: &Delivered,
        notice: &Notice,
    ) -> Result<oneshot::Receiver<Result<(), String>>, String> {
        let (title, body, id, category) = match notice {
            Notice::Inbox { title, body, path } => (title, body, delivered.remember(Target::Open(path.clone())), None),
            Notice::Approval {
                title,
                body,
                path,
                approval_id,
                approve_label,
                reject_label,
            } => (
                title,
                body,
                delivered.remember(Target::Decide {
                    path: path.clone(),
                    approval_id: approval_id.clone(),
                }),
                Some((approve_label, reject_label)),
            ),
        };
        let (answer, answered) = oneshot::channel();
        // The block is Fn; the centre calls it once.
        let answer = Mutex::new(Some(answer));
        autoreleasepool(|_| {
            let added = RcBlock::new(move |error: *mut AnyObject| {
                let result = if error.is_null() {
                    Ok(())
                } else {
                    // SAFETY: a non-nil error is a valid NSError.
                    let message = unsafe {
                        let description: *mut AnyObject = msg_send![error, localizedDescription];
                        rust_string(description)
                    };
                    let message = message.unwrap_or_else(|| "The notification was refused.".to_string());
                    eprintln!("notification: {message}");
                    Err(message)
                };
                if let Some(answer) = answer.lock().ok().and_then(|mut answer| answer.take()) {
                    let _ = answer.send(result);
                }
            });
            // SAFETY: every object is created here and used inside this pool;
            // the UserNotifications calls take the documented argument types,
            // and the centre copies the completion block.
            unsafe {
                let center: *mut AnyObject = msg_send![class!(UNUserNotificationCenter), currentNotificationCenter];
                if center.is_null() {
                    return Err("Notifications are not available.".to_string());
                }
                let content: *mut AnyObject = msg_send![class!(UNMutableNotificationContent), new];
                let _: () = msg_send![content, setTitle: ns_string(&bounded(title))];
                let _: () = msg_send![content, setBody: ns_string(&bounded(body))];
                let sound: *mut AnyObject = msg_send![class!(UNNotificationSound), defaultSound];
                let _: () = msg_send![content, setSound: sound];
                if let Some((approve_label, reject_label)) = category {
                    // Registered on every approval rather than once: the labels
                    // are the console's, in the console's language, and the
                    // person may have switched it since the last one.
                    let approve: *mut AnyObject = msg_send![class!(UNNotificationAction),
                        actionWithIdentifier: ns_string(APPROVE),
                        title: ns_string(&bounded(approve_label)),
                        options: AUTHENTICATION_REQUIRED];
                    let reject: *mut AnyObject = msg_send![class!(UNNotificationAction),
                        actionWithIdentifier: ns_string(REJECT),
                        title: ns_string(&bounded(reject_label)),
                        options: AUTHENTICATION_REQUIRED | DESTRUCTIVE];
                    let actions = [approve, reject];
                    let actions: *mut AnyObject =
                        msg_send![class!(NSArray), arrayWithObjects: actions.as_ptr(), count: actions.len()];
                    let none: *mut AnyObject = msg_send![class!(NSArray), array];
                    let approval: *mut AnyObject = msg_send![class!(UNNotificationCategory),
                        categoryWithIdentifier: ns_string(APPROVAL_TYPE),
                        actions: actions,
                        intentIdentifiers: none,
                        options: 0usize];
                    let categories: *mut AnyObject = msg_send![class!(NSSet), setWithObject: approval];
                    let _: () = msg_send![center, setNotificationCategories: categories];
                    let _: () = msg_send![content, setCategoryIdentifier: ns_string(APPROVAL_TYPE)];
                }
                // The remembered id is the request's identifier, so a click finds
                // its target again.
                let request: *mut AnyObject = msg_send![class!(UNNotificationRequest),
                    requestWithIdentifier: ns_string(&id.to_string()),
                    content: content,
                    trigger: std::ptr::null_mut::<AnyObject>()];
                let _: () = msg_send![content, release];
                let _: () = msg_send![center, addNotificationRequest: request, withCompletionHandler: &*added];
            }
            Ok(answered)
        })
    }
}

#[cfg(test)]
mod tests {
    use super::{action_of, is_console_path, outcome, Decision, Delivered, Notice, Outcome, Target, REMEMBERED};

    #[test]
    fn a_macos_response_names_the_same_actions_as_the_plugin() {
        assert_eq!(action_of("com.apple.UNNotificationDefaultActionIdentifier"), "tap");
        assert_eq!(action_of("approve"), "approve");
        assert_eq!(action_of("reject"), "reject");
        // A dismissal is not an action this app answers.
        assert_eq!(
            outcome(
                action_of("com.apple.UNNotificationDismissActionIdentifier"),
                Some(Target::Open("/runs".into()))
            ),
            Outcome::Nothing
        );
    }

    #[test]
    fn a_click_opens_where_the_notification_points() {
        let target = Target::Open("/runs?tab=approvals".into());
        assert_eq!(
            outcome("tap", Some(target)),
            Outcome::Open("/runs?tab=approvals".into())
        );
    }

    #[test]
    fn approve_and_reject_become_decisions_only_on_an_approval() {
        let approval = || {
            Some(Target::Decide {
                path: "/runs".into(),
                approval_id: "ap1".into(),
            })
        };
        assert_eq!(
            outcome("approve", approval()),
            Outcome::Decide(Decision {
                approval_id: "ap1".into(),
                approved: true
            })
        );
        assert_eq!(
            outcome("reject", approval()),
            Outcome::Decide(Decision {
                approval_id: "ap1".into(),
                approved: false
            })
        );
        assert_eq!(outcome("approve", Some(Target::Open("/runs".into()))), Outcome::Nothing);
        assert_eq!(outcome("tap", approval()), Outcome::Open("/runs".into()));
        assert_eq!(outcome("tap", None), Outcome::Nothing);
    }

    #[test]
    fn only_a_path_on_the_console_may_be_opened() {
        assert!(is_console_path("/runs?tab=approvals"));
        assert!(is_console_path("/pl/chat?id=1"));
        assert!(!is_console_path("https://evil.example/"));
        assert!(!is_console_path("//evil.example/x"));
        assert!(!is_console_path("/\\evil.example"));
        assert!(!is_console_path("runs"));
        assert!(!is_console_path("/redirect?to=https://evil.example"));
    }

    #[test]
    fn the_oldest_target_is_forgotten_once_the_memory_is_full() {
        let delivered = Delivered::default();
        let first = delivered.remember(Target::Open("/first".into()));
        for _ in 0..REMEMBERED {
            delivered.remember(Target::Open("/later".into()));
        }
        assert_eq!(delivered.target(first), None);
    }

    #[test]
    fn a_notice_is_read_in_the_shape_the_console_sends() {
        let notice: Notice = serde_json::from_str(
            r#"{"kind":"approval","title":"Support wants to send_email","body":"to: a@b.c","path":"/runs?tab=approvals","approval_id":"ap1","approve_label":"Approve","reject_label":"Reject"}"#,
        )
        .unwrap();
        assert!(matches!(notice, Notice::Approval { ref approval_id, .. } if approval_id == "ap1"));
    }
}
