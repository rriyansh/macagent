import SkydiveMenuCore
import XCTest

final class ShellStatusTests: XCTestCase {
    func testPreviewDoesNotClaimConnection() {
        XCTAssertEqual(ShellStatus.menuTitle, "Skydive")
        XCTAssertEqual(ShellStatus.summary, "Preview only · no runtime connected")
    }

    func testAboutExplainsPrivacyBoundaries() {
        for boundary in ["screen", "microphone", "input", "credentials"] {
            XCTAssertTrue(ShellStatus.description.contains(boundary))
        }
    }
}
