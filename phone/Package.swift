// swift-tools-version: 6.0
// Only for `make test`: the shared record codec and its tests. The apps compile the
// same sources (Shared/Codec) directly, through project.yml.
import PackageDescription

let package = Package(
    name: "BosunCodec",
    platforms: [.macOS(.v15), .iOS(.v18)],
    products: [.library(name: "BosunCodec", targets: ["BosunCodec"])],
    targets: [
        .target(name: "BosunCodec", path: "Shared/Codec"),
        .testTarget(name: "CodecTests", dependencies: ["BosunCodec"], path: "Tests/CodecTests"),
    ]
)
