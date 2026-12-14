import UIKit
import WebKit

/// One owner of keyboard layout: resize the native frame before WebKit pans it.
/// DOM scroll containers remain enabled; only WebKit's duplicate keyboard
/// notifications are detached, as in Capacitor's native resize mode.
final class NativeKeyboardResize: NSObject {
  private weak var webview: WKWebView?
  private var keyboardInScreen = CGRect.null
  private let margins: UIEdgeInsets
  private let keyboardEdge = UIView()
  private var displayLink: CADisplayLink?
  private var offsetObservation: NSKeyValueObservation?

  init(webview: WKWebView) {
    self.webview = webview
    let bounds = webview.superview?.bounds ?? webview.frame
    margins = UIEdgeInsets(
      top: webview.frame.minY - bounds.minY,
      left: webview.frame.minX - bounds.minX,
      bottom: bounds.maxY - webview.frame.maxY,
      right: bounds.maxX - webview.frame.maxX)
    super.init()
    let center = NotificationCenter.default
    for name in [UIResponder.keyboardWillShowNotification, UIResponder.keyboardWillHideNotification,
      UIResponder.keyboardWillChangeFrameNotification, UIResponder.keyboardDidChangeFrameNotification]
    {
      center.removeObserver(webview, name: name, object: nil)
    }
    center.addObserver(
      self, selector: #selector(keyboardChanged(_:)),
      name: UIResponder.keyboardWillChangeFrameNotification, object: nil)
    center.addObserver(
      self, selector: #selector(keyboardHidden(_:)),
      name: UIResponder.keyboardWillHideNotification, object: nil)
    center.addObserver(
      self, selector: #selector(restoreLayout),
      name: UIApplication.didBecomeActiveNotification, object: nil)
    center.addObserver(
      self, selector: #selector(rotated),
      name: UIDevice.orientationDidChangeNotification, object: nil)
  }

  @objc private func keyboardChanged(_ notification: Notification) {
    guard let frame = notification.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? CGRect else {
      return
    }
    keyboardInScreen = frame
    resize(notification)
  }

  @objc private func keyboardHidden(_ notification: Notification) {
    keyboardInScreen = .null
    resize(notification)
  }

  @objc private func restoreLayout() {
    DispatchQueue.main.async { [weak self] in
      guard let self, let host = self.webview?.superview,
        let window = self.webview?.window else { return }
      host.layoutIfNeeded()
      let frame = host.keyboardLayoutGuide.layoutFrame
      self.keyboardInScreen = frame.height > host.safeAreaInsets.bottom
        ? host.convert(frame, to: window.screen.coordinateSpace) : .null
      self.resize(nil)
    }
  }

  @objc private func rotated() { restoreLayout() }

  private func resize(_ notification: Notification?) {
    guard let webview, let host = webview.superview, let window = webview.window else { return }
    let base = host.bounds.inset(by: margins)
    let keyboard = keyboardInScreen.isNull
      ? CGRect.null : host.convert(keyboardInScreen, from: window.screen.coordinateSpace)
    let target = keyboardAdjustedFrame(base: base, keyboard: keyboard)
    // UIKit can send both willChangeFrame and willHide for the same move.
    if notification != nil, displayLink != nil, keyboardEdge.center.y == target.maxY { return }
    stopTracking()
    guard let info = notification?.userInfo, webview.frame != target else {
      apply(target)
      return
    }

    // A hide can report zero duration inside the keyboard's own animation block.
    let duration = max(
      UIView.inheritedAnimationDuration,
      info[UIResponder.keyboardAnimationDurationUserInfoKey] as? Double ?? 0)
    guard duration > 0 else {
      apply(target)
      return
    }
    let curve = info[UIResponder.keyboardAnimationCurveUserInfoKey] as? UInt ?? 0

    // Animating WKWebView.frame gives WebKit the final height immediately. It
    // pans to reveal the old caret while the page is already moving it up.
    // Animate a zero-size marker instead and lay out only the visible height.
    UIView.performWithoutAnimation {
      keyboardEdge.center.y = webview.frame.maxY
      host.insertSubview(keyboardEdge, belowSubview: webview)
    }
    // A rapid refocus can pan the outer scroll view between display frames.
    // Only the page's own scrollers should move during a keyboard transition.
    offsetObservation = webview.scrollView.observe(\.contentOffset) { scroll, _ in
      guard scroll.zoomScale == 1, scroll.contentOffset != .zero else { return }
      UIView.performWithoutAnimation {
        scroll.setContentOffset(.zero, animated: false)
        scroll.layer.removeAnimation(forKey: "bounds.origin")
      }
    }
    let link = CADisplayLink(target: self, selector: #selector(followKeyboard))
    displayLink = link
    link.add(to: .main, forMode: .common)
    UIView.animate(
      withDuration: duration, delay: 0,
      options: [UIView.AnimationOptions(rawValue: curve << 16), .allowUserInteraction],
      animations: { self.keyboardEdge.center.y = target.maxY },
      completion: { [weak self] _ in
        guard let self, self.displayLink === link else { return }
        self.stopTracking()
        self.apply(target)
      })
  }

  @objc private func followKeyboard() {
    // Before UIKit commits the animation the presentation layer can still
    // contain the destination. Sampling that frame would reintroduce the jump.
    guard var frame = webview?.frame, let edge = keyboardEdge.layer.presentation(),
      edge.animationKeys() != nil else { return }
    frame.size.height = max(0, edge.position.y.rounded() - frame.minY)
    apply(frame)
  }

  private func stopTracking() {
    offsetObservation = nil
    displayLink?.invalidate()
    displayLink = nil
    keyboardEdge.layer.removeAllAnimations()
    keyboardEdge.removeFromSuperview()
  }

  private func apply(_ target: CGRect) {
    guard let webview else { return }
    UIView.performWithoutAnimation {
      webview.frame = target
      webview.scrollView.contentInset = .zero
      webview.scrollView.scrollIndicatorInsets = .zero
      if webview.scrollView.zoomScale == 1 {
        webview.scrollView.setContentOffset(.zero, animated: false)
      }
    }
  }

  deinit { NotificationCenter.default.removeObserver(self) }
}
