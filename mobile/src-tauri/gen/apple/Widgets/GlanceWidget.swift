import SwiftUI
import WidgetKit

/// Approvals waiting for the person and their runs in flight, as the console
/// last counted them (`WidgetPlugin`). Nothing here reads the server - the app
/// holds no session of its own - so the time they were counted is shown, and
/// an old number says it is old.
struct GlanceEntry: TimelineEntry {
  let date: Date
  let approvals: Int
  let running: Int
  /// Percent of this month's cap left; absent with no cap.
  let budgetLeft: Int?
  /// Absent until the console first counted.
  let countedAt: Date?

  static func read() -> GlanceEntry {
    if let counts = WidgetStore.read(.counts, as: WidgetCounts.self) {
      return GlanceEntry(date: Date(), approvals: counts.approvals, running: counts.running,
                         budgetLeft: counts.budgetLeft, countedAt: counts.countedAt)
    }
    // Older store builds wrote separate attributes. Dev has no production App Group.
    let defaults = WidgetStore.devGroup == nil ? AppGroup.defaults : nil
    let counted = defaults?.double(forKey: AppGroup.Glance.countedAt) ?? 0
    let budget = defaults?.object(forKey: AppGroup.Glance.budgetLeft) as? Int ?? -1
    return GlanceEntry(
      date: Date(),
      approvals: defaults?.integer(forKey: AppGroup.Glance.approvals) ?? 0,
      running: defaults?.integer(forKey: AppGroup.Glance.running) ?? 0,
      budgetLeft: budget >= 0 ? budget : nil,
      countedAt: counted > 0 ? Date(timeIntervalSince1970: counted) : nil
    )
  }

  static let preview = GlanceEntry(
    date: Date(), approvals: 2, running: 1, budgetLeft: 64, countedAt: Date())
}

struct GlanceProvider: TimelineProvider {
  func placeholder(in context: Context) -> GlanceEntry { .preview }

  func getSnapshot(in context: Context, completion: @escaping (GlanceEntry) -> Void) {
    completion(context.isPreview ? .preview : .read())
  }

  // The app reloads the timeline whenever the console counts again.
  func getTimeline(in context: Context, completion: @escaping (Timeline<GlanceEntry>) -> Void) {
    completion(Timeline(entries: [.read()], policy: .never))
  }
}

struct GlanceWidget: Widget {
  var body: some WidgetConfiguration {
    StaticConfiguration(kind: "co.vstorm.agenticos.glance", provider: GlanceProvider()) { entry in
      GlanceView(entry: entry)
    }
    .contentMarginsDisabled()
    .configurationDisplayName("AgenticOS")
    .description("glance.description")
    .supportedFamilies([
      .systemSmall, .systemMedium, .accessoryCircular, .accessoryRectangular, .accessoryInline,
    ])
  }
}

struct GlanceView: View {
  let entry: GlanceEntry
  @Environment(\.widgetFamily) private var family

  private var known: Bool { entry.countedAt != nil }
  private var waiting: Bool { entry.approvals > 0 }

  var body: some View {
    switch family {
    case .accessoryCircular:
      ZStack {
        AccessoryWidgetBackground()
        VStack(spacing: 0) {
          Image(systemName: "hand.raised.fill").font(.caption)
          Text(known ? "\(entry.approvals)" : "–").font(.title3.weight(.semibold))
        }
      }
      .widgetURL(ActivityLink.approvals)
      .widgetBackground(.clear)
    case .accessoryRectangular:
      VStack(alignment: .leading, spacing: 2) {
        Text("AgenticOS").font(.headline)
        if known {
          Text("glance.waiting.count \(entry.approvals)")
          Text("glance.running.count \(entry.running)")
        } else {
          Text("glance.never")
        }
      }
      .frame(maxWidth: .infinity, alignment: .leading)
      .widgetURL(waiting ? ActivityLink.approvals : ActivityLink.dashboard)
      .widgetBackground(.clear)
    case .accessoryInline:
      Group {
        if known {
          Text("glance.inline \(entry.approvals) \(entry.running)")
        } else {
          Text("glance.never")
        }
      }
      .widgetURL(ActivityLink.approvals)
      .widgetBackground(.clear)
    case .systemMedium:
      GlanceCard(entry: entry, wide: true)
    default:
      GlanceCard(entry: entry, wide: false)
    }
  }
}

struct GlanceCard: View {
  let entry: GlanceEntry
  let wide: Bool

  private var waiting: Bool { entry.approvals > 0 }
  private var palette: WidgetPalette { waiting ? .orchid : .dusk }
  private var destination: URL {
    waiting ? ActivityLink.approvals : (entry.running > 0 ? ActivityLink.runs : ActivityLink.dashboard)
  }

  var body: some View {
    HomeCard(palette: palette) {
      VStack(alignment: .leading, spacing: 5) {
        HStack(spacing: 5) {
          Image(systemName: waiting ? "hand.raised.fill" : "waveform.path.ecg")
          if wide { Text("AgenticOS").fontWeight(.semibold) }
          Spacer(minLength: 0)
          if let counted = entry.countedAt {
            WidgetTimestamp(date: counted)
              .opacity(0.82).lineLimit(1).minimumScaleFactor(0.7)
          }
        }
        .font(.caption.weight(.medium))
        if entry.countedAt == nil {
          Spacer(minLength: 0)
          Text("glance.never").font(.subheadline.weight(.semibold))
            .lineLimit(2).minimumScaleFactor(0.75)
          Spacer(minLength: 0)
        } else if wide {
          Spacer(minLength: 0)
          HStack(spacing: 7) {
            Link(destination: ActivityLink.approvals) {
              tile("\(entry.approvals)", "glance.waiting")
            }
            Link(destination: ActivityLink.runs) {
              tile("\(entry.running)", "glance.running")
            }
            if let left = entry.budgetLeft {
              Link(destination: ActivityLink.dashboard) {
                tile("\(left)%", "glance.budgetLeft")
              }
            }
          }
        } else {
          Spacer(minLength: 0)
          VStack(alignment: .leading, spacing: 0) {
            Text("\(waiting ? entry.approvals : entry.running)")
              .font(.system(size: 39, weight: .semibold, design: .rounded))
              .monospacedDigit().minimumScaleFactor(0.62)
            Text(waiting ? "glance.waiting" : "glance.running")
              .font(.subheadline.weight(.semibold)).lineLimit(1).minimumScaleFactor(0.75)
          }
          Spacer(minLength: 0)
          if waiting {
            Text("glance.running.count \(entry.running)")
              .font(.caption).lineLimit(1).minimumScaleFactor(0.7).padding(.trailing, 38)
          }
        }
      }
      .background(alignment: .bottomTrailing) {
        if !wide {
          CornerAgent(tint: palette.tones.2, size: 60).offset(x: 24, y: 29)
        }
      }
    }
    .widgetURL(destination)
  }

  private func tile(_ value: String, _ label: LocalizedStringKey) -> some View {
    VStack(alignment: .leading, spacing: 2) {
      Text(value)
        .font(.system(.title, design: .rounded).weight(.semibold))
        .monospacedDigit().lineLimit(1).minimumScaleFactor(0.55)
      Text(label).font(.caption).lineLimit(2).minimumScaleFactor(0.8).opacity(0.9)
    }
    .padding(.horizontal, 10)
    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    .background(.white.opacity(0.115), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
  }
}
