import SwiftUI

/// The POC's test screens, behind the Settings Version row's seven taps.
struct DiagnosticsView: View {
  private enum Page: String, CaseIterable {
    case status = "Status"
    case local = "Local"
    case asks = "Asks"
    case log = "Log"
    case card = "Card"
  }

  @State private var page = DemoLaunch.diagnosticsPage.flatMap(Page.init(rawValue:)) ?? .status

  var body: some View {
    VStack(spacing: 0) {
      Picker("Page", selection: $page) {
        ForEach(Page.allCases, id: \.self) { Text($0.rawValue).tag($0) }
      }
      .pickerStyle(.segmented)
      .padding(.horizontal)
      .padding(.vertical, 8)
      switch page {
      case .status: StatusView()
      case .local: LocalTestView()
      case .asks: AsksView()
      case .log: LogView()
      case .card: CardPreviewView()
      }
    }
    // Behind the strip and the Card page, which bring none of their own.
    .background(Palette.ground)
    .navigationBarTitleDisplayMode(.inline)
  }
}
