// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "SkydiveMenu",
    platforms: [.macOS(.v13)],
    products: [.executable(name: "SkydiveMenu", targets: ["SkydiveMenu"])],
    targets: [
        .target(name: "SkydiveMenuCore"),
        .executableTarget(name: "SkydiveMenu", dependencies: ["SkydiveMenuCore"]),
        .testTarget(name: "SkydiveMenuTests", dependencies: ["SkydiveMenuCore"]),
    ]
)
