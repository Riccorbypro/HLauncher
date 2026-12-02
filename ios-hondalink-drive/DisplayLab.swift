// SPDX-License-Identifier: GPL-3.0-only
import UIKit
import ObjectiveC

/// Reversible experiments, disabled on every launch. Public scene-accessory
/// selectors are documented by Apple. Runtime lookup lets the existing 26.1
/// SDK build test those APIs on 27 without silently depending on private APIs.
final class DisplayLab {
    private weak var model: DriveModel?
    private weak var owner: UIViewController?
    private var registration: NSObject?
    private var accessory: NSObject?
    private var retainedWindow: UIWindow?
    private var retainedScene: UIWindowScene?
    private weak var retainedScreen: UIScreen?
    private var observer: NSObjectProtocol?
    private(set) var retentionEnabled = false
    private(set) var status = "Display experiments are off"
    var registrationEnabled: Bool { registration != nil }
    private static let factorySelector = NSSelectorFromString("externalNonInteractiveSceneAccessoryWithConfiguration:")
    private static let registerSelector = NSSelectorFromString("registerSceneAccessory:")
    private static let unregisterSelector = NSSelectorFromString("unregisterSceneAccessory:")
    var registrationSupported: Bool {
        guard #available(iOS 27.0, *), let type = NSClassFromString("UISceneAccessory"),
              class_getClassMethod(type, Self.factorySelector) != nil,
              let owner, owner.responds(to: Self.registerSelector), owner.responds(to: Self.unregisterSelector) else { return false }
        return true
    }
    var summary: String {
        let registrationState: String
        if let registration, registration.responds(to: NSSelectorFromString("isAvailable")) {
            registrationState = (registration.value(forKey: "available") as? Bool ?? false) ? "available" : "registered; system reports unavailable"
        } else { registrationState = registrationSupported ? "off" : "unavailable on this runtime" }
        return "iOS 27 registration: \(registrationState)\nRetain on scene disconnect: \(retentionEnabled ? "on" : "off")\n\(status)"
    }
    init(model: DriveModel) {
        self.model = model
        observer = NotificationCenter.default.addObserver(forName: UIScreen.didDisconnectNotification, object: nil, queue: .main) { [weak self] notification in
            guard let self, let screen = notification.object as? UIScreen, screen === self.retainedScreen else { return }
            self.releaseRetainedWindow(); self.model?.hdmi.detach()
            self.report("Display disconnect notification; released retained window")
        }
    }
    deinit { if let observer { NotificationCenter.default.removeObserver(observer) } }
    func setRegistrationHost(_ controller: UIViewController) { owner = controller }
    private func report(_ text: String) { status = text; model?.radio.addLog("Display test: " + text) }
    func toggleRegistration() {
        if let registration, let owner {
            guard let method = class_getInstanceMethod(type(of: owner), Self.unregisterSelector) else { return }
            typealias Unregister = @convention(c) (AnyObject, Selector, AnyObject) -> Void
            let call = unsafeBitCast(method_getImplementation(method), to: Unregister.self)
            call(owner, Self.unregisterSelector, registration)
            self.registration = nil; accessory = nil
            report("Removed iOS 27 display registration; reconnect HDMI if needed")
            return
        }
        guard registrationSupported, let owner, let type = NSClassFromString("UISceneAccessory"),
              let factoryMethod = class_getClassMethod(type, Self.factorySelector),
              let registerMethod = class_getInstanceMethod(Swift.type(of: owner), Self.registerSelector) else {
            report("Documented iOS 27 registration API is unavailable; normal display path retained")
            return
        }
        let configuration = UISceneConfiguration(name: nil, sessionRole: .windowExternalDisplayNonInteractive)
        configuration.delegateClass = DriveSceneDelegate.self
        typealias Factory = @convention(c) (AnyClass, Selector, UISceneConfiguration) -> Unmanaged<AnyObject>
        typealias Register = @convention(c) (AnyObject, Selector, AnyObject) -> Unmanaged<AnyObject>
        let create = unsafeBitCast(method_getImplementation(factoryMethod), to: Factory.self)
        let register = unsafeBitCast(method_getImplementation(registerMethod), to: Register.self)
        guard let accessory = create(type, Self.factorySelector, configuration).takeUnretainedValue() as? NSObject,
              let registration = register(owner, Self.registerSelector, accessory).takeUnretainedValue() as? NSObject else {
            report("iOS 27 registration returned no accessory; normal display path retained"); return
        }
        self.accessory = accessory; self.registration = registration
        report("Registered iOS 27 display accessory. Background HDMI remains an unverified experiment.")
    }
    func toggleRetention() {
        retentionEnabled.toggle()
        if !retentionEnabled { releaseRetainedWindow() }
        report(retentionEnabled ? "Will retain the HDMI window on scene disconnect; test Home, app switch and return" : "Window retention test disabled; reconnect HDMI if needed")
    }
    @discardableResult func retainOnDisconnect(_ window: UIWindow?, scene: UIWindowScene? = nil) -> Bool {
        guard retentionEnabled, let window, let scene = scene ?? window.windowScene else { return false }
        retainedWindow = window; retainedScene = scene; retainedScreen = window.screen
        report("iOS disconnected HDMI scene; retained its existing window without detaching the canvas. Visibility is not confirmed.")
        return true
    }
    func releaseRetainedWindow() {
        guard let window = retainedWindow else { return }
        if model?.externalCanvas === window.rootViewController?.view {
            model?.cancelInput(); model?.externalCanvas = nil; model?.hdmi.detach()
        }
        window.isHidden = true; window.rootViewController = nil
        retainedWindow = nil; retainedScene = nil; retainedScreen = nil
    }
}

final class DarkPhoneController: UIViewController {
    override func loadView() {
        let button = UIButton(type: .custom); button.backgroundColor = .black
        button.setTitle("Tap to return", for: .normal); button.setTitleColor(UIColor(white: 0.25, alpha: 1), for: .normal)
        button.titleLabel?.font = .systemFont(ofSize: 15)
        button.accessibilityLabel = "Return to Drive"
        button.addAction(UIAction { [weak self] _ in self?.dismiss(animated: false) }, for: .touchUpInside)
        view = button
    }
    override var prefersStatusBarHidden: Bool { true }
    override var prefersHomeIndicatorAutoHidden: Bool { true }
}
