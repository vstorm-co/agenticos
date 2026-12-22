import Foundation
import Tauri
import UIKit
import WidgetKit

struct GlanceArgs: Decodable {
  let approvals: Int
  let running: Int
  let budget_left: Int?
}

private struct RecentArgs: Decodable {
  let recent: [WidgetChat]
}

/// Only the console talks to the server. Widgets draw its last snapshot.
class WidgetPlugin: Plugin {
  @objc public func clear(_ invoke: Invoke) throws {
    try WidgetStore.remove(.recent)
    try WidgetStore.remove(.counts)
    try WidgetStore.remove(.pinned)
    if WidgetStore.devGroup == nil {
      // Remove the previous release's individual keys as well.
      for key in [AppGroup.Glance.approvals, AppGroup.Glance.running,
                  AppGroup.Glance.budgetLeft, AppGroup.Glance.countedAt] {
        AppGroup.defaults?.removeObject(forKey: key)
      }
      if let faces = AppGroup.faces, FileManager.default.fileExists(atPath: faces.path) {
        try FileManager.default.removeItem(at: faces)
      }
    }
    DispatchQueue.main.async {
      UIApplication.shared.shortcutItems = []
      WidgetCenter.shared.reloadAllTimelines()
      invoke.resolve()
    }
  }

  @objc public func update(_ invoke: Invoke) throws {
    let args = try invoke.parseArgs(GlanceArgs.self)
    try WidgetStore.write(.counts, WidgetCounts(
      approvals: args.approvals, running: args.running, budgetLeft: args.budget_left,
      countedAt: Date()))
    WidgetCenter.shared.reloadTimelines(ofKind: "co.vstorm.agenticos.glance")
    invoke.resolve()
  }

  @objc public func recent(_ invoke: Invoke) throws {
    let chats = try invoke.parseArgs(RecentArgs.self).recent
    guard chats.count <= 2, chats.allSatisfy({ !$0.agent.isEmpty && $0.agent.count <= 64 }) else {
      invoke.reject("Invalid recent chats.")
      return
    }
    if chats.isEmpty {
      try WidgetStore.remove(.recent)
    } else if WidgetStore.read(.recent, as: [WidgetChat].self) != chats {
      try WidgetStore.write(.recent, chats)
    } else {
      invoke.resolve()
      return
    }
    WidgetCenter.shared.reloadTimelines(ofKind: "co.vstorm.agenticos.recent")
    invoke.resolve()
  }
}

@_cdecl("init_plugin_widget")
func initWidgetPlugin() -> Plugin {
  WidgetPlugin()
}
