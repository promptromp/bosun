// swift-tools-version: 6.0
// Only for `phone/build.sh test`: the shared record codec and its tests. The apps compile the
// same sources (Shared/Codec) directly, through project.yml.
import PackageDescription

let package = Package(
  name: "BosunCodec",
  platforms: [.macOS(.v15), .iOS(.v18)],
  products: [.library(name: "BosunCodec", targets: ["BosunCodec"])],
  dependencies: [
    // Its command plugin is the linter (`swift package plugin swiftlint`); Package.resolved pins the
    // version, as the menu bar app's does.
    .package(url: "https://github.com/SimplyDanny/SwiftLintPlugins", from: "0.65.1")
  ],
  targets: [
    .target(name: "BosunCodec", path: "Shared/Codec"),
    .testTarget(
      name: "CodecTests", dependencies: ["BosunCodec"], path: "Tests/CodecTests",
      resources: [.copy("Fixtures")]),
  ]
)
