import ObjectiveC
import Tauri
import UIKit
import WebKit

struct InterfaceStyleArgs: Decodable {
  /// The console's theme: `light`, `dark` or `system`.
  let mode: String
}

/// What makes the console feel like an iPhone app rather than a page in one:
/// the system's own chrome follows the console's theme, a tap on the status bar
/// scrolls back to the top, and the keyboard opens without a browser's form bar.
class NativeChromePlugin: Plugin, UIScrollViewDelegate {
  private weak var webview: WKWebView?
  private let speech = PhoneDictation()

  @objc public func dictate(_ invoke: Invoke) throws {
    let args = try invoke.parseArgs(DictationArgs.self)
    DispatchQueue.main.async {
      guard let view = self.webview, view.window != nil else {
        invoke.resolve(["status": "unavailable"])
        return
      }
      self.speech.handle(args, invoke: invoke, webview: view)
    }
  }

  private var interfaceStyle = StartupAppearance.interfaceStyle
  private var windowObserver: NSObjectProtocol?
  /// The status bar's scroll-to-top goes to the one scroll view in the window
  /// that asks for it. The console scrolls `#main`, never the document, so the
  /// webview's own scroll view is turned off and this one stands in for it:
  /// it never scrolls, and passes the tap on to the page.
  private var statusBarTap: UIScrollView?

  override func load(webview: WKWebView) {
    self.webview = webview
    // A long press opens the context menu a button would, not a page preview.
    webview.allowsLinkPreview = false
    webview.scrollView.scrollsToTop = false
    installStatusBarTap(in: webview)
    NativeChromePlugin.hideFormAccessoryBar()
    if windowObserver == nil {
      windowObserver = NotificationCenter.default.addObserver(
        forName: UIWindow.didBecomeKeyNotification, object: nil, queue: .main
      ) { [weak self] _ in
        self?.applyInterfaceStyle()
      }
    }
  }

  deinit {
    if let windowObserver { NotificationCenter.default.removeObserver(windowObserver) }
  }

  /// The status bar, the keyboard, alerts and the attach sheet are drawn by the
  /// system in the window's style; the console's own choice has to reach it,
  /// or a dark console under a light phone gets dark text on a dark bar.
  @objc public func setInterfaceStyle(_ invoke: Invoke) throws {
    let args = try invoke.parseArgs(InterfaceStyleArgs.self)
    let style: UIUserInterfaceStyle
    switch args.mode {
    case "light": style = .light
    case "dark": style = .dark
    case "system": style = .unspecified
    default:
      invoke.reject("Unknown interface style: \(args.mode)")
      return
    }
    DispatchQueue.main.async {
      self.interfaceStyle = style
      StartupAppearance.interfaceStyle = style
      self.applyInterfaceStyle()
      invoke.resolve()
    }
  }

  private func applyInterfaceStyle() {
    guard let window = webview?.window else { return }
    window.overrideUserInterfaceStyle = interfaceStyle
    window.rootViewController?.setNeedsStatusBarAppearanceUpdate()
  }

  private func installStatusBarTap(in webview: WKWebView) {
    let proxy = UIScrollView(frame: CGRect(x: 0, y: 0, width: webview.bounds.width, height: 1))
    proxy.autoresizingMask = [.flexibleWidth]
    proxy.backgroundColor = .clear
    proxy.showsVerticalScrollIndicator = false
    proxy.contentSize = CGSize(width: webview.bounds.width, height: 2)
    proxy.contentOffset = CGPoint(x: 0, y: 1)
    proxy.scrollsToTop = true
    proxy.delegate = self
    // Behind the page, so it never takes a touch of its own.
    webview.insertSubview(proxy, at: 0)
    statusBarTap = proxy
  }

  func scrollViewShouldScrollToTop(_ scrollView: UIScrollView) -> Bool {
    webview?.evaluateJavaScript(
      "window.dispatchEvent(new Event('agenticos:scroll-top'))", completionHandler: nil)
    return false
  }

  /// WebKit puts its own bar - previous, next, Done - above the keyboard for
  /// every field, as Safari does; no native app has it. It comes from the
  /// content view's `inputAccessoryView`, overridden here for that class alone.
  private static var formAccessoryBarHidden = false

  private static func hideFormAccessoryBar() {
    guard !formAccessoryBarHidden, let contentView = NSClassFromString("WKContentView") else {
      return
    }
    formAccessoryBarHidden = true
    let selector = #selector(getter: UIResponder.inputAccessoryView)
    let none: @convention(block) (AnyObject) -> UIView? = { _ in nil }
    let implementation = imp_implementationWithBlock(none)
    // Added to WebKit's class when only UIResponder's inherited getter answers;
    // replaced when the class declares its own. Never UIResponder's.
    if !class_addMethod(contentView, selector, implementation, "@@:"),
      let method = class_getInstanceMethod(contentView, selector)
    {
      method_setImplementation(method, implementation)
    }
  }
}

@_cdecl("init_plugin_native_chrome")
func initNativeChromePlugin() -> Plugin {
  NativeChromePlugin()
}
