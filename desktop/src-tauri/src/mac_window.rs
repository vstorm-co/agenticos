//! The windows' own manners on macOS: where the console's close, minimise and zoom
//! buttons stand, how it closes from full screen, and how blobby learns of the cursor.
//!
//! The window has no title bar of its own to show, so the three buttons sit over
//! the console's sidebar, level with the header of the page beside it. AppKit puts
//! them back in the corner whenever it lays the title bar out again - on a new
//! theme, material, title or size - and the window layer restores them for only
//! some of those. Here the buttons are watched instead: each time AppKit moves one,
//! all three go back to their place before anything is drawn.

use std::cell::Cell;
use std::ffi::CStr;
use std::ptr::NonNull;
use std::rc::Rc;
use std::sync::atomic::{AtomicBool, Ordering};

use block2::RcBlock;
use objc2::encode::{Encode, Encoding};
use objc2::runtime::{AnyObject, Bool};
use objc2::{class, msg_send};
use tauri::{AppHandle, Emitter, Manager, WebviewWindow};

/// A close asked for in full screen, to finish once the window has left it.
#[derive(Default)]
pub struct Closing(AtomicBool);

/// The left edge of the first button, which centres the three over the 84 px rail
/// (`aside[data-collapsed]` in the console's `desktop.css`).
const INSET: f64 = 15.0;
/// From one button's left edge to the next one's, as macOS draws them. Fixed, not
/// measured: AppKit moves them one at a time, and a measure taken between two
/// moves left the three touching.
const SPACING: f64 = 20.0;
/// The middle of the buttons, level with a chat's header in the sheet beside them.
/// `desktop.css` names it `--window-controls-center`.
const CENTER: f64 = 33.0;
/// Close, minimise and zoom, as `NSWindowButton` numbers them.
const BUTTONS: [usize; 3] = [0, 1, 2];
const FULL_SCREEN: usize = 1 << 14;
/// Closer than this is in place: a pixel on a Retina screen is half a point.
const TOLERANCE: f64 = 0.1;

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
struct Point {
    x: f64,
    y: f64,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
struct Size {
    width: f64,
    height: f64,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
struct Rect {
    origin: Point,
    size: Size,
}

// SAFETY: these are NSPoint, NSSize and NSRect, field for field.
unsafe impl Encode for Point {
    const ENCODING: Encoding = Encoding::Struct("CGPoint", &[f64::ENCODING, f64::ENCODING]);
}
unsafe impl Encode for Size {
    const ENCODING: Encoding = Encoding::Struct("CGSize", &[f64::ENCODING, f64::ENCODING]);
}
unsafe impl Encode for Rect {
    const ENCODING: Encoding = Encoding::Struct("CGRect", &[Point::ENCODING, Size::ENCODING]);
}

/// Where a button of this size goes in a title bar as tall as `CENTER` twice over.
fn place(index: usize, size: Size) -> Point {
    Point {
        x: INSET + index as f64 * SPACING,
        y: CENTER - size.height / 2.0,
    }
}

fn apart(a: Point, b: Point) -> bool {
    (a.x - b.x).abs() > TOLERANCE || (a.y - b.y).abs() > TOLERANCE
}

/// Put the three buttons in their place.
///
/// # Safety
/// `window` is a live NSWindow, and this runs on the main thread.
unsafe fn arrange(window: &AnyObject) {
    let mask: usize = msg_send![window, styleMask];
    // In full screen the buttons live in the menu bar's drop-down, not here.
    if mask & FULL_SCREEN != 0 {
        return;
    }
    let buttons = BUTTONS.map(|kind| -> Option<NonNull<AnyObject>> {
        let button: *mut AnyObject = msg_send![window, standardWindowButton: kind];
        NonNull::new(button)
    });
    let [Some(close), Some(minimize), Some(zoom)] = buttons else {
        return;
    };
    let bar: *mut AnyObject = msg_send![close.as_ref(), superview];
    let Some(bar) = NonNull::new(bar) else { return };
    let container: *mut AnyObject = msg_send![bar.as_ref(), superview];
    let Some(container) = NonNull::new(container) else {
        return;
    };
    // A click only reaches a button inside its title bar, so the bar grows with them.
    let frame: Rect = msg_send![window, frame];
    let mut bounds: Rect = msg_send![container.as_ref(), frame];
    let height = CENTER * 2.0;
    let top = frame.size.height - height;
    if (bounds.size.height - height).abs() > TOLERANCE || (bounds.origin.y - top).abs() > TOLERANCE {
        bounds.size.height = height;
        bounds.origin.y = top;
        let _: () = msg_send![container.as_ref(), setFrame: bounds];
    }
    for (index, button) in [close, minimize, zoom].into_iter().enumerate() {
        let now: Rect = msg_send![button.as_ref(), frame];
        let there = place(index, now.size);
        if apart(now.origin, there) {
            let _: () = msg_send![button.as_ref(), setFrameOrigin: there];
        }
    }
}

/// Hide the console, out of full screen first: a window hidden there leaves its
/// whole space behind, black.
pub fn hide(window: &WebviewWindow) -> tauri::Result<()> {
    if !window.is_fullscreen()? {
        return window.hide();
    }
    window.state::<Closing>().0.store(true, Ordering::Relaxed);
    window.set_fullscreen(false)
}

/// Tell the page whether it fills the screen, where nothing stands over it.
pub fn say_full_screen(window: &WebviewWindow, full: bool) {
    let script = format!("document.documentElement.toggleAttribute(\"data-full-screen\", {full})");
    if let Err(error) = window.eval(script) {
        eprintln!("full screen: {error}");
    }
}

/// Keep the buttons in place for as long as the window lives, and follow it in and
/// out of full screen.
pub fn watch(window: &WebviewWindow) -> tauri::Result<()> {
    let ns_window = window.ns_window()? as usize;
    let console = window.clone();
    // SAFETY: the console's NSWindow lives as long as the app, and this is its thread.
    window.run_on_main_thread(move || unsafe { observe(ns_window, &console) })
}

/// # Safety
/// `ns_window` is an NSWindow that outlives the app's run loop, and this runs on the
/// main thread.
unsafe fn observe(ns_window: usize, console: &WebviewWindow) {
    let window = &*(ns_window as *const AnyObject);
    arrange(window);
    let arranging = Rc::new(Cell::new(false));
    let keep = move || {
        // Moving a button announces itself too.
        if !arranging.replace(true) {
            arrange(&*(ns_window as *const AnyObject));
            arranging.set(false);
        }
    };
    for kind in BUTTONS {
        let button: *mut AnyObject = msg_send![window, standardWindowButton: kind];
        let Some(button) = button.as_ref() else { continue };
        let _: () = msg_send![button, setPostsFrameChangedNotifications: Bool::YES];
        on(c"NSViewFrameDidChangeNotification", button, keep.clone());
    }
    on(c"NSWindowDidResizeNotification", window, keep.clone());
    let entering = console.clone();
    on(c"NSWindowWillEnterFullScreenNotification", window, move || {
        say_full_screen(&entering, true)
    });
    let leaving = console.clone();
    on(c"NSWindowWillExitFullScreenNotification", window, move || {
        say_full_screen(&leaving, false)
    });
    let left = console.clone();
    on(c"NSWindowDidExitFullScreenNotification", window, move || {
        keep();
        if left.state::<Closing>().0.swap(false, Ordering::Relaxed) {
            if let Err(error) = left.hide() {
                eprintln!("close: {error}");
            }
        }
    });
}

/// Call back on this object's notification, on the thread that posts it: the main one.
///
/// # Safety
/// `name` is a notification's name, and this runs on the main thread.
unsafe fn on(name: &CStr, object: &AnyObject, callback: impl Fn() + 'static) {
    let block = RcBlock::new(move |_notification: NonNull<AnyObject>| callback());
    let name: *mut AnyObject = msg_send![class!(NSString), stringWithUTF8String: name.as_ptr()];
    let center: *mut AnyObject = msg_send![class!(NSNotificationCenter), defaultCenter];
    let none: *mut AnyObject = std::ptr::null_mut();
    // The centre keeps the observer, and nothing ever takes it away.
    let _: *mut AnyObject =
        msg_send![center, addObserverForName: name, object: object, queue: none, usingBlock: &*block];
}

/// The event the page over which the cursor moves hears, with the point or null.
const CURSOR_EVENT: &str = "blobby:cursor";
const MOUSE_MOVED: u64 = 1 << 5;

/// Tell a window that takes no focus where the cursor is over it: WebKit reports
/// nothing to a page whose window is not the one in use. The system calls back only
/// when the mouse moves, so a still one costs nothing. Called once, on the main thread.
pub fn follow_cursor(app: &AppHandle, label: &'static str) {
    let app = app.clone();
    let over = Rc::new(Cell::new(false));
    let moved = move || {
        // Looked up each time: blobby can be sent away and called back.
        let Some(window) = app.get_webview_window(label) else {
            return;
        };
        let Ok(ns_window) = window.ns_window() else { return };
        // SAFETY: the handle was just resolved to a live window, on its own thread.
        let at = unsafe { cursor_in(&*(ns_window as *const AnyObject)) };
        if at.is_none() && !over.get() {
            return;
        }
        over.set(at.is_some());
        let point = at.map(|at| serde_json::json!({ "x": at.x, "y": at.y }));
        if let Err(error) = app.emit_to(label, CURSOR_EVENT, point) {
            eprintln!("cursor: {error}");
        }
    };
    let moved = Rc::new(moved);
    let here = Rc::clone(&moved);
    let elsewhere = RcBlock::new(move |_event: NonNull<AnyObject>| moved());
    let ours = RcBlock::new(move |event: NonNull<AnyObject>| {
        here();
        event.as_ptr()
    });
    // SAFETY: both are NSEvent's own class methods, which copy the blocks they keep.
    unsafe {
        let _: *mut AnyObject =
            msg_send![class!(NSEvent), addGlobalMonitorForEventsMatchingMask: MOUSE_MOVED, handler: &*elsewhere];
        let _: *mut AnyObject =
            msg_send![class!(NSEvent), addLocalMonitorForEventsMatchingMask: MOUSE_MOVED, handler: &*ours];
    }
}

/// Where the cursor is from the window's top left corner, when it is over it.
///
/// # Safety
/// `window` is a live NSWindow, and this runs on the main thread.
unsafe fn cursor_in(window: &AnyObject) -> Option<Point> {
    let visible: Bool = msg_send![window, isVisible];
    if !visible.as_bool() {
        return None;
    }
    let cursor: Point = msg_send![class!(NSEvent), mouseLocation];
    within(msg_send![window, frame], cursor)
}

/// A point of the screen, counted up from its bottom, in a window counted down from its top.
fn within(frame: Rect, cursor: Point) -> Option<Point> {
    let x = cursor.x - frame.origin.x;
    let y = frame.origin.y + frame.size.height - cursor.y;
    (x >= 0.0 && y >= 0.0 && x < frame.size.width && y < frame.size.height).then_some(Point { x, y })
}

#[cfg(test)]
mod tests {
    use super::{apart, place, within, Point, Rect, Size, CENTER, INSET};

    #[test]
    fn the_buttons_stand_in_the_middle_of_the_rail_on_the_headers_line() {
        // macOS 26 draws them 14 points wide; the rail is 84 wide.
        let size = Size {
            width: 14.0,
            height: 14.0,
        };
        let last = place(2, size);
        assert_eq!(INSET, 84.0 - (last.x + size.width));
        assert_eq!(last.y + size.height / 2.0, CENTER);
        assert!(place(1, size).x - place(0, size).x > size.width);
    }

    #[test]
    fn a_button_is_left_alone_within_a_tenth_of_a_point() {
        let there = Point { x: 15.0, y: 26.0 };
        assert!(!apart(there, Point { x: 15.05, y: 26.0 }));
        assert!(apart(there, Point { x: 8.0, y: 26.0 }));
        assert!(apart(there, Point { x: 15.0, y: 9.0 }));
    }

    #[test]
    fn the_cursor_is_counted_from_the_windows_top_left_and_only_over_it() {
        let frame = Rect {
            origin: Point { x: 100.0, y: 50.0 },
            size: Size {
                width: 200.0,
                height: 232.0,
            },
        };
        assert_eq!(
            within(frame, Point { x: 110.0, y: 280.0 }),
            Some(Point { x: 10.0, y: 2.0 })
        );
        assert_eq!(within(frame, Point { x: 99.0, y: 100.0 }), None);
        assert_eq!(within(frame, Point { x: 110.0, y: 283.0 }), None);
        assert_eq!(within(frame, Point { x: 300.0, y: 100.0 }), None);
    }
}
