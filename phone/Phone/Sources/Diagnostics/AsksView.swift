import SwiftUI

struct AsksView: View {
    @EnvironmentObject var model: PhoneModel

    var body: some View {
        List {
            if let err = model.asksError { Text(err).font(.caption).foregroundStyle(.red) }
            ForEach(model.asks, id: \.askId) { ask in
                NavigationLink(value: ask.askId) {
                    VStack(alignment: .leading) {
                        Text(ask.title).font(.headline)
                        Text("\(ask.deployment) · \(ask.window) · \(ask.variant.rawValue)"
                             + (ask.isChoice ? " · \(ask.options.count) options" : "") + " · \(ISO.format(ask.sentAt))")
                            .font(.caption)
                    }
                }
            }
        }
        .navigationDestination(for: String.self) { id in
            if let ask = model.asks.first(where: { $0.askId == id }) { AnswerView(ask: ask) }
        }
        .navigationTitle("Asks")
        .refreshable { await model.loadAsks() }
        .task { await model.loadAsks() }
    }
}
