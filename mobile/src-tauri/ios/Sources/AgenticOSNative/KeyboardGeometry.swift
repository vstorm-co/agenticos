import Foundation
import CoreGraphics

/// Only a docked keyboard occludes the whole WebView. Floating and off-screen
/// keyboards must not turn a split-screen iPad window into a keyboard-sized page.
func keyboardAdjustedFrame(base: CGRect, keyboard: CGRect) -> CGRect {
  guard !keyboard.isNull, keyboard.intersects(base), keyboard.maxY >= base.maxY,
    keyboard.minX <= base.minX, keyboard.maxX >= base.maxX
  else { return base }
  return CGRect(
    x: base.minX, y: base.minY, width: base.width,
    height: max(0, min(base.maxY, keyboard.minY) - base.minY))
}

/// WebKit paints the resized frame one refresh later. Start at the visible
/// edge on the first tick and after an interrupted move. As the keyboard
/// slows, a smaller prediction must not pull the editor back under it.
func keyboardFrameBottom(previous: CGFloat?, current: CGFloat, applied: CGFloat, target: CGFloat) -> CGFloat {
  let travel = current - (previous ?? applied)
  let projected = travel * (target - current) > 0 ? current + travel : current
  if target < applied { return max(target, min(applied, projected)) }
  return min(target, max(applied, projected))
}
