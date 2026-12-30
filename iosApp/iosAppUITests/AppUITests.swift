import XCTest

/// The real app on Apple's simulator, driven from outside as a person drives it, against the fake
/// Frigate. Each test starts from an app that was just installed. `scripts/ci/ios_ui_tests.py` runs
/// these: it makes the simulator, starts the server and reinstalls the app between tests.
///
/// The screens themselves are covered in depth by the Kotlin tests. These are the few things that
/// only the installed app shows: the launch, SwiftUI's own tab bar over the Compose pages, the
/// keyboard, and what is still there after a relaunch. Android's are in `AppE2eTest.kt`.
@MainActor
final class AppUITests: XCTestCase {
    private var app: AppDriver!

    override func setUp() async throws {
        continueAfterFailure = false
        app = try AppDriver(test: self)
        try await app.reinstall()
    }

    func testAColdLaunchShowsTheSignInFormAndAsksNothingOfTheServer() async throws {
        let before = try await app.requests()
        app.launch()

        try app.awaitSignInForm()
        app.screenshot("Sign-in form")
        XCTAssertEqual(app.serverURLField.text, "", "A new install remembers no server")
        try await app.assertNoRequests(since: before, for: 3)
    }

    func testSigningInOpensHomeWithTheServersCameras() async throws {
        let before = try await app.requests()
        app.launch()
        try app.signIn()

        try app.assertSelected(.home)
        for camera in ["Back Yard", "Driveway", "Front Door"] {
            try app.scrollToCamera(camera)
            app.screenshot("Home, \(camera)")
        }
        let asked = try await app.requests().dropFirst(before.count)
        XCTAssertTrue(asked.contains("POST /api/login"), "The login reached the fake server: \(asked)")
    }

    func testEveryTabOpensFromTheNativeTabBar() async throws {
        app.launch()
        try app.signIn()

        for tab in [AppDriver.Tab.moments, .settings, .home] {
            try app.open(tab)
            app.screenshot("\(tab)")
        }
    }

    func testBackFromACameraReturnsToTheCameraList() async throws {
        app.launch()
        try app.signIn()

        try app.openCamera("Back Yard")
        app.screenshot("Camera")
        app.goBack()
        try app.assertCameraList()
        app.screenshot("Back by the button")

        try app.openCamera("Driveway")
        app.swipeBack()
        try app.assertCameraList()
        app.screenshot("Back by the swipe")
    }

    func testARelaunchOffersTheLastServerSignedInTo() async throws {
        app.launch()
        try app.signIn()

        app.terminate()
        let before = try await app.requests()
        app.launch()

        try app.awaitSignInForm()
        try app.waitFor("the address field to hold \(app.serverURL)") { self.app.serverURLField.text == self.app.serverURL }
        app.screenshot("Relaunched")
        XCTAssertEqual(app.field("sign_in_password").text, "", "The password isn't kept")
        try await app.assertNoRequests(since: before, for: 3)
    }
}
