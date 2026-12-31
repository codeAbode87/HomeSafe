import XCTest

/// Drives the installed app and asks the fake server what the app asked of it. Every wait is for
/// something named, and one that runs out fails with that name, the screen and the server's log.
@MainActor
final class AppDriver {
    enum Tab: String {
        case home = "Home", moments = "Moments", settings = "Settings"
    }

    let serverURL: String
    private let resetURL: URL?
    private let app = XCUIApplication()
    private unowned let test: XCTestCase

    init(test: XCTestCase) throws {
        let environment = ProcessInfo.processInfo.environment
        if environment["HOMESAFE_XCUI_FRESH"] == "1" {
            guard let server = environment["FAKE_FRIGATE_URL"], server == "http://localhost:8971",
                  environment["RESET_URL"] == nil else {
                throw Failure(description: "Expected the isolated Linux fake server and no simulator reinstaller")
            }
            serverURL = server
            resetURL = nil
        } else {
            guard let server = environment["FAKE_FRIGATE_URL"], let reset = environment["RESET_URL"].flatMap(URL.init) else {
                throw XCTSkip("Run these with scripts/ci/ios_ui_tests.py, which starts the fake server they sign in to.")
            }
            serverURL = server
            resetURL = reset
        }
        self.test = test
        app.launchArguments = ["-AppleLanguages", "(en)"]  // the tests read English, whatever the simulator speaks
    }

    // MARK: The app and the server

    /// The Mac reinstalls over HTTP. On Linux each method already has its own container, --fresh and a new fake.
    func reinstall() throws {
        guard let resetURL else {
            guard app.state == .notRunning, try requests().isEmpty else {
                throw Failure(description: "The app or the fake server was already in use before launch")
            }
            return
        }
        var request = URLRequest(url: resetURL, timeoutInterval: 60)
        request.httpMethod = "POST"
        _ = try answer(to: request)
    }

    /// Waits for the answer: XCTest can stop a test at its first failure only when the test isn't `async`.
    private func answer(to request: URLRequest) throws -> Data {
        let answered = test.expectation(description: "An answer from \(request.url!)")
        var result: Result<Data, Error> = .failure(URLError(.timedOut))
        URLSession.shared.dataTask(with: request) { body, response, error in
            let status = (response as? HTTPURLResponse)?.statusCode
            DispatchQueue.main.async {
                if let body, status == 200 {
                    result = .success(body)
                } else {
                    let why = error.map { "\($0)" } ?? String(decoding: body ?? Data(), as: UTF8.self)
                    result = .failure(Failure(description: "\(request.url!) answered \(status ?? 0): \(why)"))
                }
                answered.fulfill()
            }
        }.resume()
        test.wait(for: [answered], timeout: request.timeoutInterval + 5)
        return try result.get()
    }

    func launch() {
        app.launch()
    }

    func terminate() {
        app.terminate()
        XCTAssertTrue(app.wait(for: .notRunning, timeout: 10), "The app stopped")
    }

    /// What the server has been asked so far, as "GET /path".
    func requests() throws -> [String] {
        try JSONDecoder().decode([String].self, from: answer(to: URLRequest(url: URL(string: serverURL + "/fake/requests")!)))
    }

    func assertNoRequests(since before: [String], for seconds: Double) throws {
        let end = Date(timeIntervalSinceNow: seconds)
        repeat {
            let asked = try requests().dropFirst(before.count)
            XCTAssertEqual(Array(asked), [], "Asked of the server before anyone pressed Connect")
            RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.25))
        } while Date() < end
    }

    // MARK: Sign-in

    // Compose's test tags arrive as accessibility identifiers. The type of the element is named as well, because
    // looking through elements of any type takes four times as long: seconds for each look on a busy Mac.

    var serverURLField: XCUIElement { field("sign_in_server_url") }

    func field(_ identifier: String) -> XCUIElement { app.textViews[identifier] }

    private var connect: XCUIElement { app.buttons["sign_in_connect"] }

    func awaitSignInForm() throws {
        try waitFor("the sign-in form") { self.connect.exists && self.connect.isEnabled && self.serverURLField.isHittable }
    }

    func signIn() throws {
        try fillIn()
        // The form scrolls, and ends at the keyboard, which may be over the button.
        let middle = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.3))
        try reach(connect, "the Connect button") { middle.press(forDuration: 0.05, thenDragTo: middle.withOffset(CGVector(dx: 0, dy: -120))) }
        connect.tap()
        try awaitTabs()
    }

    private func fillIn() throws {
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
    }

    private func awaitTabs() throws {
        let notNow = app.buttons["Not now"]
        var answered = false
        try waitFor("the tabs in place of the sign-in form") {
            // The app's offer to remember the login behind Face ID or the passcode. Once: it fades out after the tap.
            if !answered && notNow.isHittable {
                notNow.tap()
                answered = true
            }
            return self.button(.home).isHittable && !self.connect.exists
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

    private var cameraList: XCUIElement { app.otherElements["home_feed"] }

    /// A card is a button that says the camera's name and how its picture is doing: "Back Yard, Connecting".
    private func card(_ camera: String) -> XCUIElement {
        cameraList.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", camera)).firstMatch
    }

    /// Pulls the list up until the camera's card is on screen: a list makes only the cards it shows.
    func scrollToCamera(_ name: String) throws {
        try waitFor("the camera list") { self.cameraList.exists }
        try reach(card(name), "the \(name) card") { self.cameraList.swipeUp(velocity: .slow) }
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
        var looks = 1
        while !condition() {
            // A stalled simulator can take a minute over one look, and that alone mustn't use up the wait.
            if Date() > end && looks >= 5 {
                screenshot("Failed")
                throw Failure(description: "Waited \(Int(timeout)) seconds for \(what). On screen:\n\(app.debugDescription)")
            }
            RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.1))
            looks += 1
        }
    }

    /// Pulls the page until a touch would reach `element`, and then waits until it has stopped: a page that is still moving
    /// takes a tap to mean "stop". Where the keyboard is doesn't tell: its frame leaves out the "Passwords" bar above the keys.
    private func reach(_ element: XCUIElement, _ what: String, pull: () -> Void) throws {
        var last: CGRect?
        try waitFor("\(what) to be within reach and still") {
            guard element.isHittable else {
                last = nil
                pull()
                return false
            }
            let now = element.frame
            defer { last = now }
            return now == last
        }
    }

    func screenshot(_ name: String) {
        let picture = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        picture.name = name
        picture.lifetime = .keepAlways
        test.add(picture)
    }
}

struct Failure: Error, CustomStringConvertible {
    let description: String
}

extension XCUIElement {
    /// What a text field holds.
    var text: String { value as? String ?? "" }
}
