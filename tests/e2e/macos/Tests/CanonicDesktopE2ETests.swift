import XCTest

/// Real macOS desktop journey against a copied, ad-hoc-signed Canonic bundle.
///
/// The runner (`run.sh`) seeds a disposable workspace and profile and writes
/// `E2EPaths.root`. Nothing here touches the developer's profile, and the copy
/// has its own bundle id so a running Canonic instance is never terminated.
final class CanonicDesktopE2ETests: XCTestCase {
    private let expected = "# Editor smoke\n\nOriginal paragraph.\n\nDesktop save verified.\n"
    private let neighbor = "# Neighbor\n\nThis document must not change.\n"

    private func launchApp() -> XCUIApplication {
        let app = XCUIApplication(url: URL(fileURLWithPath: E2EPaths.app))
        app.launchEnvironment["CANONIC_CONFIG_DIR"] = E2EPaths.root + "/config"
        app.launchEnvironment["HOME"] = E2EPaths.root + "/home"
        app.launch()
        XCTAssertTrue(
            app.windows.firstMatch.waitForExistence(timeout: 30),
            "Canonic E2E window did not appear:\n\(app.debugDescription)"
        )
        app.activate()
        // Default 800x600 is the compact layout, where the tree is a drawer that
        // overlays the editor. Zooming the window (not full screen) gives the
        // regular docked layout on the same Space.
        let window = app.windows.firstMatch
        if window.frame.width < 900 {
            window.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.01)).doubleClick()
            sleep(2)
        }
        return app
    }

    /// Open Review.md and return the editor's accessibility text view.
    ///
    /// File rows are labelled without the extension (`File: Review`). At the
    /// default 800x600 size the tree is a full-width drawer, so it is opened
    /// here; `launchApp` zooms the window so the editor is hittable afterwards.
    private func openReview(_ app: XCUIApplication) -> XCUIElement {
        let web = app.webViews.firstMatch
        let review = app.descendants(matching: .any)
            .matching(NSPredicate(format: "label == %@", "File: Review"))
            .firstMatch

        if !review.waitForExistence(timeout: 3), app.buttons["Files"].exists {
            app.buttons["Files"].click()
            sleep(1)
        }
        XCTAssertTrue(review.waitForExistence(timeout: 10), web.debugDescription)
        review.click()

        let textView = web.textViews.firstMatch
        XCTAssertTrue(textView.waitForExistence(timeout: 15), web.debugDescription)
        return textView
    }

    private func waitForFile(_ path: String, toEqual value: String, timeout: TimeInterval = 20) -> String {
        let deadline = Date().addingTimeInterval(timeout)
        var current = ""
        while Date() < deadline {
            current = (try? String(contentsOfFile: path, encoding: .utf8)) ?? ""
            if current == value { return current }
            usleep(250_000)
        }
        return current
    }

    func testSaveRestartAndDiskBytes() throws {
        var app = launchApp()
        sleep(5)

        var textView = openReview(app)
        let initial = textView.value as? String ?? ""
        XCTAssertTrue(initial.contains("Editor smoke"))
        XCTAssertTrue(initial.contains("Original paragraph."))
        XCTAssertFalse(initial.contains("Desktop save verified."))
        XCTAssertFalse(app.webViews.firstMatch.buttons["Save"].isEnabled)

        if !textView.isHittable {
            let window = app.windows.firstMatch
            if window.frame.width < 900 {
                window.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.01)).doubleClick()
                sleep(2)
            }
            if !textView.isHittable, app.buttons["_XCUI:FullScreenWindow"].exists {
                app.buttons["_XCUI:FullScreenWindow"].click()
                sleep(3)
            }
        }
        try XCTSkipUnless(
            textView.isHittable,
            "Canonic's editor is covered by another app window. Bring Canonic to the foreground (or close the covering window) and rerun; this is desktop occupancy, not a product failure."
        )

        app.activate()
        let paragraph = app.webViews.firstMatch.staticTexts["Original paragraph."]
        XCTAssertTrue(paragraph.exists)
        paragraph.coordinate(withNormalizedOffset: CGVector(dx: 0.99, dy: 0.5)).click()
        app.typeKey(.end, modifierFlags: [])

        // XCUITest's typeText() can mutate the WebView without firing
        // ProseMirror's input handlers. Real per-key events do fire them and
        // flip the dirty flag, which is what Save depends on.
        for character in "\nDesktop save verified." {
            if character == "\n" {
                app.typeKey(.return, modifierFlags: [])
            } else {
                let flags: XCUIElement.KeyModifierFlags = character.isUppercase ? .shift : []
                app.typeKey(String(character), modifierFlags: flags)
            }
        }
        sleep(2)

        let save = app.webViews.firstMatch.buttons["Save"]
        XCTAssertTrue(save.isEnabled, "Save stayed disabled after real typing")
        save.click()

        let reviewPath = E2EPaths.root + "/workspace/Review.md"
        XCTAssertEqual(waitForFile(reviewPath, toEqual: expected), expected)
        XCTAssertEqual(try String(contentsOfFile: E2EPaths.root + "/workspace/Neighbor.md", encoding: .utf8), neighbor)

        // Restart the real process; the document must come back from disk.
        app.terminate()
        app = launchApp()
        sleep(5)

        textView = openReview(app)
        let reopened = textView.value as? String ?? ""
        XCTAssertTrue(reopened.contains("Original paragraph."))
        XCTAssertEqual(reopened.components(separatedBy: "Desktop save verified.").count - 1, 1)
        XCTAssertFalse(app.webViews.firstMatch.staticTexts["Unsaved"].exists)

        XCTAssertEqual(try String(contentsOfFile: reviewPath, encoding: .utf8), expected)
        XCTAssertEqual(try String(contentsOfFile: E2EPaths.root + "/workspace/Neighbor.md", encoding: .utf8), neighbor)
    }
}
