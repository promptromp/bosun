import SwiftUI

/// The POC's test screens, behind the Settings Version row's seven taps.
struct DiagnosticsView: View {
    private enum Page: String, CaseIterable {
        case status = "Status", local = "Local", asks = "Asks", log = "Log", card = "Card"
    }

    @State private var page = Page.status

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
        .navigationBarTitleDisplayMode(.inline)
    }
}
