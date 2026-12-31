import XCTest

/// Drives the installed app and asks the fake server what the app asked of it. Every wait is for
/// something named, and one that runs out fails with that name, the screen and the server's log.
@MainActor
final class AppDriver {
    enum Tab: String {
        case home = "Home", moments = "Moments", settings = "Settings"
    }

    let serverURL: String
    private let resetURL: URL
    private let app = XCUIApplication()
    private unowned let test: XCTestCase

    init(test: XCTestCase) throws {
        let environment = ProcessInfo.processInfo.environment
        guard let server = environment["FAKE_FRIGATE_URL"], let reset = environment["RESET_URL"].flatMap(URL.init) else {
            throw XCTSkip("Run these with scripts/ci/ios_ui_tests.py, which starts the fake server they sign in to.")
        }
        serverURL = server
        resetURL = reset
        self.test = test
        app.launchArguments = ["-AppleLanguages", "(en)"]  // the tests read English, whatever the simulator speaks
    }

    // MARK: The app and the server

    /// Removes the app with everything it stored and installs it again. Only the Mac can do that, so the script does.
    func reinstall() async throws {
        var request = URLRequest(url: resetURL, timeoutInterval: 60)
        request.httpMethod = "POST"
        let (body, response) = try await URLSession.shared.data(for: request)
        XCTAssertEqual((response as? HTTPURLResponse)?.statusCode, 200, "Reinstalling the app: \(String(decoding: body, as: UTF8.self))")
    }

    func launch() {
        app.launch()
    }

    func terminate() {
        app.terminate()
        XCTAssertTrue(app.wait(for: .notRunning, timeout: 10), "The app stopped")
    }

    /// What the server has been asked so far, as "GET /path".
    func requests() async throws -> [String] {
        let (body, _) = try await URLSession.shared.data(from: URL(string: serverURL + "/fake/requests")!)
        return try JSONDecoder().decode([String].self, from: body)
    }

    func assertNoRequests(since before: [String], for seconds: Double) async throws {
        let end = Date(timeIntervalSinceNow: seconds)
        repeat {
            let asked = try await requests().dropFirst(before.count)
            XCTAssertEqual(Array(asked), [], "Asked of the server before anyone pressed Connect")
            try await Task.sleep(for: .milliseconds(250))
        } while Date() < end
    }

    // MARK: Sign-in

    var serverURLField: XCUIElement { field("sign_in_server_url") }

    /// Compose's test tags arrive as accessibility identifiers, on elements whose type is Compose's choice.
    func field(_ identifier: String) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: identifier).firstMatch
    }

    private var connect: XCUIElement { field("sign_in_connect") }

    func awaitSignInForm() throws {
        try waitFor("the sign-in form") { self.connect.exists && self.connect.isEnabled && self.serverURLField.exists }
    }

    func signIn() throws {
        try awaitSignInForm()
        serverURLField.tap()
        for (identifier, text) in [("sign_in_server_url", serverURL), ("sign_in_username", "admin"), ("sign_in_password", "correct-horse")] {
            // The keyboard's Next, which also brings the next field up from under the keyboard.
            if identifier != "sign_in_server_url" { app.typeText("\n") }
            try waitFor("the cursor in \(identifier)") { self.field(identifier).value(forKey: "hasKeyboardFocus") as? Bool == true }
            field(identifier).typeText(text)
        }
        screenshot("Filled in")
        XCTAssertEqual(serverURLField.text, serverURL, "The address as typed")
        try bringAboveKeyboard(connect, "the Connect button")
        connect.tap()
        let notNow = app.buttons["Not now"]
        var answered = false
        try waitFor("the tabs in place of the sign-in form") {
            // The app's offer to remember the login behind Face ID or the passcode. Once: it fades out after the tap.
            if !answered && notNow.exists {
                notNow.tap()
                answered = true
            }
            return self.button(.home).exists && !self.connect.exists
        }
    }

    private var keyboard: XCUIElement { app.keyboards.firstMatch }

    /// The form scrolls, and ends at the keyboard: what is below that has to be pulled up first.
    private func bringAboveKeyboard(_ element: XCUIElement, _ what: String) throws {
        try waitFor("\(what) above the keyboard") {
            let bottom = self.keyboard.exists ? self.keyboard.frame.minY : self.app.frame.maxY
            if !element.frame.isEmpty && element.frame.maxY <= bottom { return true }
            let from = self.app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.3))
            from.press(forDuration: 0.05, thenDragTo: from.withOffset(CGVector(dx: 0, dy: -120)))
            return false
        }
    }

    // MARK: The shell

    /// The bar draws the selected tab's button twice, once in the glass that marks it.
    private func button(_ tab: Tab) -> XCUIElement { app.tabBars.buttons[tab.rawValue].firstMatch }

    func assertSelected(_ tab: Tab) throws {
        try waitFor("the \(tab.rawValue) tab, and no other, to be selected") {
            // Asked as whole questions: a button may come or go between finding it and reading it.
            let selected = self.app.tabBars.buttons.matching(NSPredicate(format: "selected == true"))
            return selected.matching(NSPredicate(format: "label == %@", tab.rawValue)).firstMatch.exists
                && !selected.matching(NSPredicate(format: "label != %@", tab.rawValue)).firstMatch.exists
        }
    }

    /// Opens `tab` from the bar and waits for its own page.
    func open(_ tab: Tab) throws {
        XCTAssertFalse(content(of: tab).exists, "\(tab.rawValue) shows only once it is opened")
        button(tab).tap()
        try assertSelected(tab)
        try waitFor("the \(tab.rawValue) page") { self.content(of: tab).isHittable }
    }

    /// Something that the server said and that only this page shows. (Moments names cameras as well.)
    private func content(of tab: Tab) -> XCUIElement {
        switch tab {
        case .home: card("Back Yard")
        case .moments: app.staticTexts["Person in the porch"].firstMatch
        case .settings: app.staticTexts["Detection on for all 3 cameras"].firstMatch
        }
    }

    // MARK: Cameras

    private var cameraList: XCUIElement { field("home_feed") }

    /// A card is a button that says the camera's name and how its picture is doing: "Back Yard, Connecting".
    private func card(_ camera: String) -> XCUIElement {
        cameraList.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", camera)).firstMatch
    }

    /// Pulls the list up until the camera's card is on screen: a list makes only the cards it shows.
    func scrollToCamera(_ name: String) throws {
        try waitFor("the camera list") { self.cameraList.exists }
        try waitFor("the \(name) card") {
            if self.card(name).isHittable { return true }
            self.cameraList.swipeUp(velocity: .slow)
            return false
        }
    }

    private var back: XCUIElement { app.buttons["Back"].firstMatch }

    func openCamera(_ name: String) throws {
        try scrollToCamera(name)
        card(name).tap()
        try waitFor("the \(name) camera's page in place of the list") {
            self.back.isHittable && self.app.buttons["More options"].exists && self.app.staticTexts[name].exists && !self.cameraList.exists
        }
    }

    func goBack() {
        back.tap()
    }

    /// The system's way back: a pull from the left edge of the screen.
    func swipeBack() {
        let edge = app.coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0.5))
        edge.press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5)))
    }

    func assertCameraList() throws {
        try waitFor("the camera list in place of the camera") { !self.back.exists && self.card("Back Yard").isHittable }
        try assertSelected(.home)
    }

    // MARK: Waiting and looking

    func waitFor(_ what: String, timeout: Double = 30, _ condition: () -> Bool) throws {
        let end = Date(timeIntervalSinceNow: timeout)
        while !condition() {
            if Date() > end {
                screenshot("Failed")
                throw Timeout(description: "Waited \(Int(timeout)) seconds for \(what). On screen:\n\(app.debugDescription)")
            }
            RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.1))
        }
    }

    func screenshot(_ name: String) {
        let picture = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        picture.name = name
        picture.lifetime = .keepAlways
        test.add(picture)
    }
}

struct Timeout: Error, CustomStringConvertible {
    let description: String
}

extension XCUIElement {
    /// What a text field holds.
    var text: String { value as? String ?? "" }
}
