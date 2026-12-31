import UIKit

/// How the console looked when it was last open, so that the next start can show
/// the same before the first page arrives.
enum StartupAppearance {
  private static let canvasKey = "startup.canvas"
  private static let styleKey = "startup.interfaceStyle"

  static var canvas: UIColor? {
    get {
      guard let parts = UserDefaults.standard.array(forKey: canvasKey) as? [Double],
        parts.count == 3
      else { return nil }
      return UIColor(red: parts[0], green: parts[1], blue: parts[2], alpha: 1)
    }
    set {
      var red: CGFloat = 0
      var green: CGFloat = 0
      var blue: CGFloat = 0
      var alpha: CGFloat = 0
      guard let newValue, newValue.getRed(&red, green: &green, blue: &blue, alpha: &alpha),
        alpha == 1
      else { return }
      UserDefaults.standard.set([red, green, blue].map(Double.init), forKey: canvasKey)
    }
  }

  static var interfaceStyle: UIUserInterfaceStyle {
    get {
      UIUserInterfaceStyle(rawValue: UserDefaults.standard.integer(forKey: styleKey)) ?? .unspecified
    }
    set { UserDefaults.standard.set(newValue.rawValue, forKey: styleKey) }
  }
}
