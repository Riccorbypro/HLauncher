// SPDX-License-Identifier: GPL-3.0-only
import Foundation
import CoreGraphics

struct ParkingEvidence {
    var connected = false
    var brakeEngaged: Bool?
    var brakeAt: TimeInterval?
    var speedKMH: Double?
    var speedAt: TimeInterval?
    func permitsKeyboard(at now: TimeInterval) -> Bool {
        guard connected, brakeEngaged == true, let brakeAt,
              now >= brakeAt, now-brakeAt < 5 else { return false }
        if let speedKMH, let speedAt, now >= speedAt, now-speedAt < 5 {
            guard speedKMH.isFinite, speedKMH >= 0, speedKMH < 1 else { return false }
        }
        return true
    }
}

enum RemoteGesture {
    case began(CGPoint)
    case moved(CGPoint, CGPoint)
    case ended(CGPoint, CGPoint)
    case pinch(CGFloat, CGPoint)
    case cancelled
}

/// Honda coordinates cover the entire HDMI signal, including any letterboxing.
enum CanvasGeometry {
    static let size = CGSize(width: 720, height: 480)
    static func fitted(in bounds: CGRect) -> CGRect {
        guard bounds.width > 0, bounds.height > 0 else { return .zero }
        let scale = min(bounds.width / size.width, bounds.height / size.height)
        let size = CGSize(width: size.width * scale, height: size.height * scale)
        return CGRect(x: bounds.midX - size.width / 2, y: bounds.midY - size.height / 2,
                      width: size.width, height: size.height)
    }
    static func logical(_ point: CGPoint, in bounds: CGRect) -> CGPoint? {
        let frame = fitted(in: bounds)
        guard frame.width > 0, frame.height > 0, frame.contains(point) else { return nil }
        return CGPoint(x: (point.x - frame.minX) * size.width / frame.width,
                       y: (point.y - frame.minY) * size.height / frame.height)
    }
}

/// No synthetic UIKit events: gestures drive the same actions as local controls.
struct RemoteInput {
    private(set) var points: [Int: CGPoint] = [:]
    private var start: CGPoint?
    private var last: CGPoint?
    private var pinching = false
    private var previousDistance: CGFloat?

    mutating func cancel() -> [RemoteGesture] {
        let hadContact = !points.isEmpty || start != nil
        points.removeAll(); start = nil; last = nil
        pinching = false; previousDistance = nil
        return hadContact ? [.cancelled] : []
    }

    mutating func feed(_ frame: HondaTouch) -> [RemoteGesture] {
        let before = points
        for contact in frame.contacts {
            switch contact.action {
            case 1, 2:
                points[contact.slot] = CGPoint(x: CGFloat(contact.x) / 32767,
                                              y: CGFloat(contact.y) / 32767)
            case 255: points.removeValue(forKey: contact.slot)
            default: break
            }
        }
        if frame.count == 0 { points.removeAll() }
        if points.count >= 2 {
            let pair = points.sorted { $0.key < $1.key }.map(\.value)
            let distance = hypot(pair[1].x - pair[0].x, pair[1].y - pair[0].y)
            let center = CGPoint(x: (pair[0].x + pair[1].x) / 2,
                                 y: (pair[0].y + pair[1].y) / 2)
            var events: [RemoteGesture] = []
            if !pinching { events.append(.cancelled) }
            if let old = previousDistance, old > 0.005, distance > 0.005 {
                events.append(.pinch(min(2, max(0.5, distance / old)), center))
            }
            pinching = true; previousDistance = distance
            start = nil; last = nil
            return events
        }
        if pinching {
            if points.isEmpty { _ = cancel() }
            // Do not turn the last finger of a pinch into a new tap or drag.
            return []
        }
        if let point = points.sorted(by: { $0.key < $1.key }).first?.value {
            if let old = last {
                last = point
                return [.moved(CGPoint(x: point.x - old.x, y: point.y - old.y), point)]
            }
            // A move after reconnect never creates a press; wait for a real down.
            guard frame.contacts.contains(where: { $0.action == 1 }) else { return [] }
            start = point; last = point
            return [.began(point)]
        }
        if let origin = start, let end = last, !before.isEmpty {
            start = nil; last = nil
            return [.ended(end, CGPoint(x: end.x - origin.x, y: end.y - origin.y))]
        }
        return []
    }
}

/// Measures display-link callback spacing, not physical HDMI scanout or GPU FPS.
struct FrameTiming {
    let targetFPS: Double
    init(targetFPS: Double) { self.targetFPS = targetFPS.isFinite && targetFPS > 0 ? targetFPS : 60 }
    private(set) var intervals = 0
    private(set) var lateIntervals = 0
    private(set) var largestGap: Double = 0
    private var first: Double?
    private var last: Double?
    var observedFPS: Double? {
        guard let first, let last, intervals > 0, last > first else { return nil }
        return Double(intervals)/(last-first)
    }
    mutating func add(_ timestamp: Double) {
        guard timestamp.isFinite else { return }
        guard let previous = last else { first = timestamp; last = timestamp; return }
        guard timestamp > previous else { return }
        let gap = timestamp-previous
        intervals += 1; largestGap = max(largestGap, gap)
        if gap > 1.5/max(1,targetFPS) { lateIntervals += 1 }
        last = timestamp
    }
}
