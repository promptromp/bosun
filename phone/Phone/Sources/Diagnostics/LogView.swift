import SwiftUI

struct LogView: View {
    @EnvironmentObject var model: PhoneModel

    var body: some View {
        List(Array(model.log.enumerated()), id: \.offset) { _, line in
            VStack(alignment: .leading, spacing: 2) {
                Text("\(line.name) [\(line.source)]\(line.locked ? " locked" : "")").font(.subheadline.bold())
                Text(ISO.format(line.at)).font(.caption2.monospaced())
                if !line.detail.isEmpty { Text(line.detail).font(.caption) }
                if let text = line.text {
                    Text("“\(text)” → \(line.askId ?? "?") @ \(line.deployment ?? Deployment.fallback)").font(.caption)
                }
            }
        }
        .navigationTitle("Event log")
        .refreshable { model.loadLog() }
        .onAppear { model.loadLog() }
    }
}
