// SPDX-License-Identifier: GPL-3.0-only
import UIKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    let probe = Probe()

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        application.isIdleTimerDisabled = true
        probe.start()
        return true
    }
}

@objc(ProbeSceneDelegate)
final class ProbeSceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?
    private var modeObserver: NSObjectProtocol?
    private var probe: Probe { (UIApplication.shared.delegate as! AppDelegate).probe }

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession,
               options connectionOptions: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        let external = session.role == .windowExternalDisplayNonInteractive
        let controller: UIViewController
        if external {
            let screen = scene.screen
            let modes = screen.availableModes
            let initial = modeLabel(screen.currentMode)
            let preference = probe.hdmiChoice
            if let size = preference.resolution {
                if let mode = modes.first(where: { $0.size == size }) {
                    if screen.currentMode?.size != mode.size { screen.currentMode = mode }
                } else {
                    probe.logDisplayEvent("Requested HDMI mode \(preference.rawValue) unavailable")
                }
            }
            let view = Display(probe: probe, localPreview: false)
            let selected = modeLabel(screen.currentMode)
            let details = "initial \(initial), preference \(preference.rawValue), selected \(selected), screen max \(screen.maximumFramesPerSecond) fps"
            probe.attachDisplay(view, mode: selected, details: details)
            let list = modes.map(modeLabel).joined(separator: ", ")
            if !list.isEmpty { probe.setDisplayModes(list) }
            modeObserver = NotificationCenter.default.addObserver(
                forName: UIScreen.modeDidChangeNotification, object: screen, queue: .main
            ) { [weak self, weak screen] _ in
                guard let self, let screen else { return }
                self.probe.logDisplayEvent("HDMI mode changed to \(self.modeLabel(screen.currentMode))")
            }
            controller = UIViewController()
            controller.view = view
        } else {
            controller = PhoneViewController(probe: probe)
        }
        let window = UIWindow(windowScene: scene)
        window.rootViewController = controller
        self.window = window
        if external { window.isHidden = false } else { window.makeKeyAndVisible() }
    }

    func sceneDidDisconnect(_ scene: UIScene) {
        if scene.session.role == .windowExternalDisplayNonInteractive {
            if let modeObserver { NotificationCenter.default.removeObserver(modeObserver) }
            modeObserver = nil
            probe.detachDisplay(window?.rootViewController?.viewIfLoaded)
        }
        window = nil
    }

    private func modeLabel(_ mode: UIScreenMode?) -> String {
        guard let size = mode?.size else { return "unknown" }
        return "\(Int(size.width))×\(Int(size.height))"
    }

    func sceneDidEnterBackground(_ scene: UIScene) {
        let name = scene.session.role == .windowExternalDisplayNonInteractive ? "HDMI scene" : "Phone scene"
        probe.logDisplayEvent("\(name) entered background")
    }

    func sceneWillEnterForeground(_ scene: UIScene) {
        let name = scene.session.role == .windowExternalDisplayNonInteractive ? "HDMI scene" : "Phone scene"
        probe.logDisplayEvent("\(name) entered foreground")
    }

    func scene(_ scene: UIScene, openURLContexts URLContexts: Set<UIOpenURLContext>) {
        probe.scan(force: true)
    }
}
