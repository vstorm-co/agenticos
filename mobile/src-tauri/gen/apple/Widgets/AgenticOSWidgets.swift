import SwiftUI
import WidgetKit

/// Everything the app draws outside itself on iOS (#2097): the home- and
/// lock-screen widgets, the live activities in the Dynamic Island and on the
/// lock screen, and the Control Center buttons. The app keeps what they show
/// in the App Group (`Shared.swift`); none of them reads the server.
@main
struct AgenticOSWidgets: WidgetBundle {
  @WidgetBundleBuilder
  var body: some Widget {
    QuickChatWidget()
    GlanceWidget()
    RecentChatsWidget()
    PinnedAgentsWidget()
    AgentLiveActivity()
    if #available(iOS 18.0, *) {
      NewChatControl()
      CallControl()
      DictateControl()
    }
  }
}

/// The face on the app's icon, drawn rather than pictured so it stays sharp
/// from the Dynamic Island's 20 points to a widget's 60: a soft square, two
/// eyes. Waiting for the person, it wears a dot.
struct Blob: View {
  var waiting = false

  static let skin = Color(red: 0xBB / 255, green: 0xD1 / 255, blue: 0xFF / 255)
  static let ink = Color(red: 0x0B / 255, green: 0x0F / 255, blue: 0x18 / 255)

  var body: some View {
    GeometryReader { space in
      let side = min(space.size.width, space.size.height)
      ZStack {
        RoundedRectangle(cornerRadius: side * 0.42, style: .continuous)
          .fill(Self.skin)
        HStack(spacing: side * 0.2) {
          Capsule().fill(Self.ink).frame(width: side * 0.09, height: side * 0.26)
          Capsule().fill(Self.ink).frame(width: side * 0.09, height: side * 0.26)
        }
        .offset(y: -side * 0.04)
        if waiting {
          Circle()
            .fill(Color.orange)
            .frame(width: side * 0.32, height: side * 0.32)
            .overlay(Circle().stroke(Color.black, lineWidth: side * 0.06))
            .offset(x: side * 0.38, y: -side * 0.38)
        }
      }
      .frame(width: side, height: side)
      .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
    .aspectRatio(1, contentMode: .fit)
    .accessibilityHidden(true)
  }
}

extension View {
  /// The widget's background, the way the running iOS asks for it.
  @ViewBuilder
  func widgetBackground(_ color: Color) -> some View {
    if #available(iOS 17.0, *) {
      containerBackground(color, for: .widget)
    } else {
      background(color)
    }
  }
}

/// Shared home-screen treatment. Let iOS take over the foreground in tinted
/// and clear mode. The accessory families use the system's own material.
enum WidgetPalette {
  case tide, orchid, dusk, ink

  var tones: (Color, Color, Color) {
    switch self {
    case .tide:
      return (Color(red: 0.06, green: 0.39, blue: 0.38),
              Color(red: 0.04, green: 0.15, blue: 0.20),
              Color(red: 0.46, green: 0.96, blue: 0.79))
    case .orchid:
      return (Color(red: 0.54, green: 0.19, blue: 0.39),
              Color(red: 0.20, green: 0.09, blue: 0.24),
              Color(red: 1, green: 0.62, blue: 0.85))
    case .dusk:
      return (Color(red: 0.28, green: 0.32, blue: 0.61),
              Color(red: 0.09, green: 0.12, blue: 0.29),
              Blob.skin)
    case .ink:
      return (Color(white: 0.15), Color(white: 0.065), Blob.skin)
    }
  }

  var background: LinearGradient {
    LinearGradient(colors: [tones.0, tones.1], startPoint: .topLeading, endPoint: .bottomTrailing)
  }
}

struct HomeCard<Content: View>: View {
  let palette: WidgetPalette
  @ViewBuilder let content: () -> Content
  @Environment(\.widgetRenderingMode) private var mode

  var body: some View {
    if #available(iOS 17.0, *) {
      surface.containerBackground(for: .widget) { palette.background }
    } else {
      surface.background(palette.background)
    }
  }

  private var surface: some View {
    content()
      .padding(15)
      .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
      .buttonStyle(.plain)
      .foregroundStyle(mode == .fullColor ? Color.white : Color.primary)
      .clipped()
  }
}

/// Home-screen illustration. The two eyes stay at the same angle and spacing
/// as the small Blobby used by the lock-screen widgets.
struct CornerAgent: View {
  let tint: Color
  var size: CGFloat = 66

  var body: some View {
    ZStack {
      RoundedRectangle(cornerRadius: size * 0.43, style: .continuous)
        .fill(LinearGradient(colors: [tint, tint.opacity(0.7)],
                             startPoint: .topLeading, endPoint: .bottomTrailing))
        .overlay(alignment: .topLeading) {
          Capsule().fill(.white.opacity(0.55)).frame(width: size * 0.17, height: size * 0.052)
            .rotationEffect(.degrees(-35)).offset(x: size * 0.16, y: size * 0.15)
        }
      HStack(spacing: size * 0.16) {
        ForEach(0..<2, id: \.self) { _ in
          Capsule().fill(Blob.ink).frame(width: size * 0.09, height: size * 0.23)
        }
      }
      .offset(x: -size * 0.055, y: -size * 0.10)
    }
    .frame(width: size, height: size)
    .rotationEffect(.degrees(-9))
    .accessibilityHidden(true)
    .allowsHitTesting(false)
  }
}

struct QuickChatWidget: Widget {
  var body: some WidgetConfiguration {
    StaticConfiguration(kind: "co.vstorm.agenticos.quick", provider: QuickProvider()) { _ in
      QuickChatCard()
    }
    .configurationDisplayName("quick.name")
    .description("quick.description")
    .supportedFamilies([.systemMedium])
    .contentMarginsDisabled()
  }
}

private struct QuickEntry: TimelineEntry { let date = Date() }

private struct QuickProvider: TimelineProvider {
  func placeholder(in context: Context) -> QuickEntry { QuickEntry() }

  func getSnapshot(in context: Context, completion: @escaping (QuickEntry) -> Void) {
    completion(QuickEntry())
  }

  func getTimeline(in context: Context, completion: @escaping (Timeline<QuickEntry>) -> Void) {
    completion(Timeline(entries: [QuickEntry()], policy: .never))
  }
}

struct QuickChatCard: View {
  var body: some View {
    HomeCard(palette: .tide) {
      VStack(spacing: 8) {
        Link(destination: ActivityLink.newChat) {
          HStack(spacing: 10) {
            Image(systemName: "square.and.pencil")
            Text("quick.ask").lineLimit(1).minimumScaleFactor(0.75)
            Spacer(minLength: 0)
          }
          .font(.body.weight(.medium))
          .padding(.horizontal, 17)
          .frame(maxHeight: .infinity)
          .background(.white.opacity(0.15), in: Capsule())
        }
        HStack(spacing: 9) {
          shortcut("tray", "quick.inbox", ActivityLink.open("/inbox"))
          shortcut("person.2", "quick.agents", ActivityLink.open("/agents"))
          shortcut("mic", "control.dictate", ActivityLink.start("dictate"))
          shortcut("waveform", "control.call", ActivityLink.start("call"))
          Spacer(minLength: 0)
        }
        .frame(height: 52)
        .background(alignment: .bottomTrailing) {
          CornerAgent(tint: WidgetPalette.tide.tones.2, size: 78).offset(x: 18, y: 29)
        }
      }
    }
    .widgetURL(ActivityLink.newChat)
  }

  private func shortcut(_ icon: String, _ label: LocalizedStringKey, _ url: URL) -> some View {
    Link(destination: url) {
      Image(systemName: icon)
        .font(.system(size: 19, weight: .medium))
        .frame(width: 44, height: 44)
        .background(.white.opacity(0.14), in: Circle())
        .accessibilityLabel(label)
    }
  }
}

/// A last refresh time stays still while reading the card. Show the day
/// instead of making an old time look like fresh activity.
struct WidgetTimestamp: View {
  let date: Date

  var body: some View {
    if Calendar.current.isDateInToday(date) {
      Text(date, style: .time)
    } else {
      Text(date, format: .dateTime.day().month(.abbreviated))
    }
  }
}

struct RecentEntry: TimelineEntry {
  let date: Date
  let chats: [WidgetChat]

  static let preview = RecentEntry(date: Date(), chats: ["Research", "Studio"].enumerated().map {
    WidgetChat(id: UUID(), agent: $0.element, updated: Int64(Date().timeIntervalSince1970) - 60 * Int64($0.offset * 6 + 1))
  })
}

struct RecentProvider: TimelineProvider {
  func placeholder(in context: Context) -> RecentEntry { .preview }

  func getSnapshot(in context: Context, completion: @escaping (RecentEntry) -> Void) {
    completion(context.isPreview ? .preview : read())
  }

  func getTimeline(in context: Context, completion: @escaping (Timeline<RecentEntry>) -> Void) {
    completion(Timeline(entries: [read()], policy: .never))
  }

  private func read() -> RecentEntry {
    RecentEntry(date: Date(), chats: WidgetStore.read(.recent, as: [WidgetChat].self) ?? [])
  }
}

struct RecentChatsWidget: Widget {
  var body: some WidgetConfiguration {
    StaticConfiguration(kind: "co.vstorm.agenticos.recent", provider: RecentProvider()) { entry in
      RecentCard(entry: entry)
    }
    .configurationDisplayName("recent.name")
    .description("recent.description")
    .supportedFamilies([.systemMedium])
    .contentMarginsDisabled()
  }
}

struct RecentCard: View {
  let entry: RecentEntry

  var body: some View {
    HomeCard(palette: .ink) {
      VStack(alignment: .leading, spacing: 5) {
        Label("recent.name", systemImage: "bubble.left.and.bubble.right.fill")
          .font(.subheadline.weight(.semibold))
          .lineLimit(1)
        if entry.chats.isEmpty {
          Spacer(minLength: 0)
          Text("recent.empty").font(.footnote).opacity(0.78)
          Spacer(minLength: 0)
        } else {
          ForEach(entry.chats) { chat in
            Link(destination: chat.link) {
              HStack(spacing: 10) {
                CornerAgent(tint: chat.id == entry.chats.first?.id ? WidgetPalette.tide.tones.2 : Blob.skin, size: 31)
                Text(chat.agent).font(.subheadline.weight(.medium)).lineLimit(1)
                Spacer(minLength: 4)
                WidgetTimestamp(date: Date(timeIntervalSince1970: TimeInterval(chat.updated)))
                  .font(.caption).lineLimit(1).opacity(0.7).layoutPriority(1)
                Image(systemName: "chevron.right").font(.caption2.weight(.bold)).opacity(0.5)
              }
              .frame(maxHeight: .infinity)
              .contentShape(Rectangle())
              .privacySensitive()
            }
          }
        }
      }
    }
    .widgetURL(ActivityLink.newChat)
  }
}
