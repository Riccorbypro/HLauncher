// SPDX-License-Identifier: GPL-3.0-only
import UIKit

final class HDMIController {
    private weak var screen: UIScreen?
    private var observer: NSObjectProtocol?
    private var retry: DispatchWorkItem?
    private var attempts = 0
    private var lastModeRequest: TimeInterval = -.infinity
    private(set) var maximumFPS = 0
    var onChange: (() -> Void)?
    private(set) var attached = false
    private(set) var status = "Connect HDMI to the radio"
    private(set) var modes = "No external display"
    var log: ((String) -> Void)?

    func attach(_ screen: UIScreen) {
        detach()
        self.screen = screen; attached = true; attempts = 0; lastModeRequest = -.infinity
        maximumFPS = screen.maximumFramesPerSecond
        log?("HDMI UIKit maximum refresh: \(maximumFPS) FPS (capability, not measured signal timing); UI target 60 FPS")
        modes = screen.availableModes.map { Self.label($0.size) }.joined(separator: ", ")
        log?("HDMI connected; advertised modes: \(modes)")
        // Apply before constructing the external UIWindow, as required by UIKit.
        apply()
        observer = NotificationCenter.default.addObserver(forName: UIScreen.modeDidChangeNotification,
            object: screen, queue: .main) { [weak self] _ in
                guard let self else { return }
                self.describe()
                guard self.attempts < 3 else {
                    self.log?("HDMI changed repeatedly; retaining negotiated timing and fitting canvas")
                    return
                }
                self.retry?.cancel()
                let work = DispatchWorkItem { [weak self] in self?.apply() }
                self.retry = work
                DispatchQueue.main.asyncAfter(deadline: .now() + 1, execute: work)
            }
    }

    func apply(resetAttempts: Bool = false) {
        guard let screen else { return }
        if resetAttempts { attempts = 0; lastModeRequest = -.infinity }
        let exact = screen.availableModes.first { $0.size == CanvasGeometry.size }
        let sameAspect = screen.availableModes.filter {
            abs($0.size.width / max(1, $0.size.height) - 1.5) < 0.01
        }.min { $0.size.width < $1.size.width }
        // If no matching aspect mode exists, keep negotiated timing and letterbox.
        if let mode = exact ?? sameAspect,
           screen.currentMode?.size != mode.size || screen.currentMode?.pixelAspectRatio != mode.pixelAspectRatio {
            let now = ProcessInfo.processInfo.systemUptime
            if attempts < 3, now-lastModeRequest >= 1 {
                attempts += 1; lastModeRequest = now
                log?("Selecting HDMI \(Self.label(mode.size)); attempt \(attempts)")
                screen.currentMode = mode
            }
            if attempts < 3 {
                retry?.cancel()
                let work = DispatchWorkItem { [weak self] in self?.apply() }; retry = work
                DispatchQueue.main.asyncAfter(deadline: .now()+1, execute: work)
            }
        }
        screen.overscanCompensation = .none
        describe()
    }

    private func describe() {
        guard let screen else { return }
        let selected = screen.currentMode.map { Self.label($0.size) } ?? "system mode"
        status = "HDMI \(selected) · 720×480 canvas, aspect fit"
        log?(status)
        onChange?()
    }

    func detach() {
        if let observer { NotificationCenter.default.removeObserver(observer) }
        observer = nil; retry?.cancel(); retry = nil; screen = nil
        attached = false; maximumFPS = 0; status = "Connect HDMI to the radio"
        onChange?()
    }

    private static func label(_ size: CGSize) -> String { "\(Int(size.width))×\(Int(size.height))" }
}

/// Active only during drags/transitions. It adds no per-frame view/layout work.
final class DisplayLinkSampler: NSObject {
    private var link: CADisplayLink?
    private var timing = FrameTiming(targetFPS: 60)
    func start(screen: UIScreen?) {
        _ = stop()
        guard let screen else { return }
        let preferred = screen.maximumFramesPerSecond > 0 ? min(60, screen.maximumFramesPerSecond) : 60
        timing = FrameTiming(targetFPS: Double(preferred))
        link = screen.displayLink(withTarget: self, selector: #selector(tick(_:)))
        link?.preferredFrameRateRange = CAFrameRateRange(minimum: Float(preferred), maximum: Float(preferred), preferred: Float(preferred))
        link?.add(to: .main, forMode: .common)
    }
    @objc private func tick(_ link: CADisplayLink) { timing.add(link.timestamp) }
    func stop() -> String? {
        link?.invalidate(); link = nil
        guard timing.intervals >= 3, let rate = timing.observedFPS else { return nil }
        let result = String(format: "display-link %.1f callbacks/s; largest gap %.1f ms; late intervals %d/%d (UIKit cadence, not measured HDMI scanout)", rate, timing.largestGap*1000, timing.lateIntervals, timing.intervals)
        timing = FrameTiming(targetFPS: 60)
        return result
    }
}
