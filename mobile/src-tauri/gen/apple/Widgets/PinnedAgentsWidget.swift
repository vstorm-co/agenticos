import SwiftUI
import UIKit
import WidgetKit

/// The agents pinned from the console (`PinShortcutPlugin`), with their faces:
/// iOS's answer to Android's pinned home-screen shortcut. A tap on a face is a
/// new chat with that agent.
struct PinnedEntry: TimelineEntry {
  struct Agent: Identifiable {
    let id: String
    let name: String
    let face: UIImage?
  }

  let date: Date
  let agents: [Agent]

  static func read() -> PinnedEntry {
    let agents = PinnedAgent.all().map { agent in
      Agent(
        id: agent.id, name: agent.name,
        face: agent.faceURL.flatMap { UIImage(contentsOfFile: $0.path) })
    }
    return PinnedEntry(date: Date(), agents: agents)
  }

  static let preview = PinnedEntry(
    date: Date(),
    agents: ["Support", "Research", "Sales", "Legal"].enumerated().map {
      Agent(id: "\($0.offset)", name: $0.element, face: nil)
    })
}

struct PinnedProvider: TimelineProvider {
  func placeholder(in context: Context) -> PinnedEntry { .preview }

  func getSnapshot(in context: Context, completion: @escaping (PinnedEntry) -> Void) {
    let pinned = PinnedEntry.read()
    completion(context.isPreview && pinned.agents.isEmpty ? .preview : pinned)
  }

  func getTimeline(in context: Context, completion: @escaping (Timeline<PinnedEntry>) -> Void) {
    completion(Timeline(entries: [.read()], policy: .never))
  }
}

struct PinnedAgentsWidget: Widget {
  var body: some WidgetConfiguration {
    StaticConfiguration(kind: "co.vstorm.agenticos.pinned", provider: PinnedProvider()) { entry in
      PinnedView(entry: entry)
    }
    .contentMarginsDisabled()
    .configurationDisplayName("pinned.name")
    .description("pinned.description")
    .supportedFamilies([.systemSmall, .systemMedium, .accessoryCircular])
  }
}

struct PinnedView: View {
  let entry: PinnedEntry
  @Environment(\.widgetFamily) private var family

  var body: some View {
    if family == .accessoryCircular {
      if let agent = entry.agents.first {
        PinnedFace(agent: agent, size: 54)
          .clipShape(Circle())
          .accessibilityElement(children: .ignore)
          .accessibilityLabel(Text(agent.name))
          .widgetURL(ActivityLink.chat(with: agent.id))
          .widgetBackground(.clear)
      } else {
        Image(systemName: "person.badge.plus")
          .accessibilityLabel(Text("pinned.empty"))
          .widgetURL(ActivityLink.open("/agents"))
          .widgetBackground(.clear)
      }
    } else {
      PinnedCard(entry: entry, wide: family == .systemMedium)
    }
  }
}

struct PinnedCard: View {
  let entry: PinnedEntry
  let wide: Bool

  var body: some View {
    HomeCard(palette: .dusk) {
      if let first = entry.agents.first {
        VStack(alignment: .leading, spacing: 6) {
          Label(wide ? "pinned.name" : "pinned.newChat", systemImage: wide ? "pin.fill" : "square.and.pencil")
            .font(.caption.weight(.medium))
            .opacity(0.85)
            .lineLimit(1)
            .minimumScaleFactor(0.8)
          if wide {
            HStack(spacing: 6) {
              ForEach(entry.agents.prefix(4)) { agent in
                Link(destination: ActivityLink.chat(with: agent.id)) {
                  VStack(spacing: 6) {
                    PinnedFace(agent: agent, size: 48)
                    Text(agent.name).font(.caption.weight(.semibold)).lineLimit(1)
                  }
                  .frame(maxWidth: .infinity, maxHeight: .infinity)
                  .contentShape(Rectangle())
                }
              }
            }
          } else {
            Text(first.name)
              .font(.system(.title2, design: .rounded).weight(.bold))
              .lineLimit(2).minimumScaleFactor(0.68)
              .frame(maxWidth: .infinity, alignment: .leading)
            Spacer(minLength: 24)
          }
        }
        .background(alignment: .bottomTrailing) {
          if !wide {
            if first.face == nil {
              CornerAgent(tint: Blob.skin, size: 67).offset(x: 19, y: 27)
            } else {
              PinnedFace(agent: first, size: 44).offset(x: 3, y: 4)
            }
          }
        }
        .privacySensitive()
      } else {
        VStack(alignment: .leading, spacing: 8) {
          CornerAgent(tint: Blob.skin, size: 40)
          Text("pinned.empty").font(.footnote.weight(.medium)).minimumScaleFactor(0.8)
        }
        .frame(maxHeight: .infinity, alignment: .center)
      }
    }
    .widgetURL(entry.agents.first.map { ActivityLink.chat(with: $0.id) } ?? ActivityLink.open("/agents"))
  }
}

private struct PinnedFace: View {
  let agent: PinnedEntry.Agent
  let size: CGFloat

  var body: some View {
    if let face = agent.face {
      Image(uiImage: face).resizable().scaledToFill()
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: size * 0.36, style: .continuous))
        .accessibilityHidden(true)
    } else {
      let colors = [Blob.skin, WidgetPalette.tide.tones.2, WidgetPalette.orchid.tones.2, Color.orange]
      let index = agent.id.utf8.reduce(0) { ($0 + Int($1)) % colors.count }
      CornerAgent(tint: colors[index], size: size)
    }
  }
}
