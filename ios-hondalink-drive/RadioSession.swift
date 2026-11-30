// SPDX-License-Identifier: GPL-3.0-only
import ExternalAccessory
import UIKit

final class RadioSession {
    var onTouch: ((HondaTouch) -> Void)?
    var onCancelTouch: (() -> Void)?
    var onChange: (() -> Void)?
    var ready: Bool { primaryReady.contains(generalProtocol) }
    private(set) var status = "Waiting for HondaLink"
    private(set) var display = "Phone display"
    private(set) var log: [String] = []
    private(set) var frames = 0
    private(set) var lastTouch = "No radio touch received"
    private(set) var markers: [Int: CGPoint] = [:]
    private(set) var activeTouches = Set<Int>()
    private(set) var parkingBrake: UInt8?
    private var parkingBrakeAt: TimeInterval?
    var parkingEvidence: ParkingEvidence {
        var evidence = ParkingEvidence(connected: ready, brakeEngaged: parkingBrake.map { $0 & 16 != 0 }, brakeAt: parkingBrakeAt)
        if !records.isEmpty, let speed = HondaVehicle.configuration.signals.first(where: { $0.unit == "km/h" }) {
            for source in speed.sources {
                if let record = records[source.message], record.bytes.count >= source.length,
                   evidence.speedAt == nil || record.time > evidence.speedAt! {
                    evidence.speedKMH = source.decode(record.bytes); evidence.speedAt = record.time
                }
            }
        }
        return evidence
    }
    private var clearStatus: DispatchWorkItem?
    private var connections: [String: AccessoryConnection] = [:]
    private var records: [Int: (bytes: [UInt8], time: TimeInterval)] = [:]
    private var vehicleOwner: String?
    private var primaryReady = Set<String>()
    private var lastInventory: [String]?
    private let manager = EAAccessoryManager.shared()
    private lazy var deviceID: [UInt8] = {
        let key = "hondaDeviceID"
        let defaults = UserDefaults.standard
        if let data = defaults.data(forKey: key), data.count == 6 { return Array(data) }
        var uuid = UUID().uuid
        var bytes = withUnsafeBytes(of: &uuid) { Array($0.prefix(6)) }
        bytes[0] = (bytes[0] & 0xfc) | 2
        defaults.set(Data(bytes), forKey: key)
        return bytes
    }()

    func start() {
        manager.registerForLocalNotifications()
        for notification in [Notification.Name.EAAccessoryDidConnect, .EAAccessoryDidDisconnect,
                             UIApplication.didBecomeActiveNotification] {
            NotificationCenter.default.addObserver(forName: notification, object: nil, queue: .main) { [weak self] _ in
                self?.scan()
            }
        }
        Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in self?.refresh() }
        scan(force: true)
    }

    private func refresh() { onChange?() }

    func addLog(_ value: String, publish: Bool = true) {
        let timestamp = Date().formatted(date: .omitted, time: .standard)
        log.append("\(timestamp)  \(value)")
        if log.count > 300 { log.removeFirst(log.count - 300) }
        if publish { refresh() }
    }

    func reconnect() {
        for connection in connections.values { connection.stop() }
        connections.removeAll()
        primaryReady.removeAll()
        resetParkingBrake()
        records.removeAll()
        vehicleOwner = nil
        frames = 0
        lastTouch = "No radio touch received"
        clearTouch()
        scan(force: true)
    }

    private func clearTouch() {
        onCancelTouch?()
        markers.removeAll()
        activeTouches.removeAll()
        refresh()
    }

    func scan(force: Bool = false) {
        let accessories = manager.connectedAccessories.filter(\.isConnected)
        let inventory = accessories.map { "\($0.name): \($0.protocolStrings.joined(separator: ", "))" }
        if force || inventory != lastInventory {
            lastInventory = inventory
            addLog(inventory.isEmpty ? "iOS exposes no External Accessory" : inventory.joined(separator: " | "))
            if !inventory.isEmpty && accessories.allSatisfy({ Set($0.protocolStrings).isDisjoint(with: hondaProtocols) }) {
                addLog("Neither HondaLink protocol is exposed to this app")
            }
        }
        for (name, connection) in connections where !accessories.contains(where: {
            $0.connectionID == connection.accessory.connectionID && $0.protocolStrings.contains(name)
        }) {
            connection.stop()
            remove(name)
            addLog("\(shortName(name)) accessory disconnected")
        }
        // Prefer both streams on the same radio if multiple accessories are connected.
        let radio = connections.values.first?.accessory ?? accessories.first {
            !Set($0.protocolStrings).isDisjoint(with: hondaProtocols)
        }
        if let radio {
            for name in hondaProtocols where connections[name] == nil && radio.protocolStrings.contains(name) {
                guard let connection = AccessoryConnection(accessory: radio, name: name, deviceID: deviceID) else {
                    addLog("\(shortName(name)): iOS declined EASession")
                    continue
                }
                connection.claimVehicle = { [weak self] in
                    guard let self, self.vehicleOwner == nil || self.vehicleOwner == name else { return false }
                    self.vehicleOwner = name
                    return true
                }
                connection.event = { [weak self] in self?.receive($0, from: name) }
                connection.closed = { [weak self] reason in
                    self?.remove(name)
                    self?.updateStatus()
                    self?.addLog("\(self?.shortName(name) ?? name): \(reason)")
                }
                connections[name] = connection
                addLog("Opening \(shortName(name)) accessory streams")
                connection.start()
            }
        }
        updateStatus()
        refresh()
    }

    private func remove(_ name: String) {
        if name == generalProtocol { onCancelTouch?() }
        connections.removeValue(forKey: name)
        primaryReady.remove(name)
        if name == generalProtocol { resetParkingBrake() }
        releaseVehicle(from: name)
        if connections.isEmpty { clearTouch() }
    }

    private func resetParkingBrake() {
        clearStatus?.cancel()
        clearStatus = nil
        parkingBrake = nil
        parkingBrakeAt = nil
    }

    private func releaseVehicle(from name: String) {
        guard vehicleOwner == name else { return }
        vehicleOwner = nil
        records.removeAll()
        for (other, connection) in connections where other != name {
            connection.requestVehicle()
        }
    }

    private func updateStatus() {
        if !primaryReady.isEmpty { status = "HondaLink display ready" }
        else if !connections.isEmpty { status = "HondaLink handshaking" }
        else { status = "Waiting for HondaLink" }
    }

    private func shortName(_ name: String) -> String {
        name == generalProtocol ? "General" : "HondaLink"
    }

    private func receive(_ event: HondaEvent, from name: String) {
        switch event {
        case .log(let value):
            addLog("\(shortName(name)): \(value)")
        case .touch(let touch):
            guard name == generalProtocol, ready else { return }
            onTouch?(touch)
            frames += 1
            var detail: [String] = []
            for contact in touch.contacts where contact.action != 0 {
                let slot = contact.slot
                let action = contact.action == 1 ? "down" : contact.action == 2 ? "move" : "up"
                detail.append("#\(slot + 1) \(action) \(contact.x), \(contact.y)")
                if contact.action == 255 {
                    activeTouches.remove(slot)
                } else {
                    markers[slot] = CGPoint(x: CGFloat(contact.x) / 32767, y: CGFloat(contact.y) / 32767)
                    activeTouches.insert(slot)
                }
            }
            if touch.count == 0 { activeTouches.removeAll() }
            lastTouch = detail.isEmpty ? "All contacts released" : detail.joined(separator: "   ")
            if touch.contacts.contains(where: { $0.action == 1 }) { addLog("Radio touch \(lastTouch)", publish: false) }
            // Input already went directly to the canvas. The one-second telemetry
            // tick updates counters without rebuilding the UI for every contact.
            return
        case .clearTouch:
            onCancelTouch?()
            primaryReady.remove(name)
            if name == generalProtocol { resetParkingBrake() }
            updateStatus()
            clearTouch()
        case .displayReady:
            primaryReady.insert(name)
            updateStatus()
        case .radioStatus(let flags):
            if flags != parkingBrake { addLog("Radio status flags \(hex([flags]))") }
            parkingBrake = flags
            parkingBrakeAt = ProcessInfo.processInfo.systemUptime
            clearStatus?.cancel()
            let expire = DispatchWorkItem { [weak self] in
                self?.parkingBrake = nil
                self?.parkingBrakeAt = nil
                self?.refresh()
            }
            clearStatus = expire
            DispatchQueue.main.asyncAfter(deadline: .now() + 5, execute: expire)
        case .vehicleRecords(let values):
            if vehicleOwner == name {
                let now = ProcessInfo.processInfo.systemUptime
                for (id, bytes) in values { records[id] = (bytes, now) }
            }
        case .vehicleReset:
            releaseVehicle(from: name)
        }
        refresh()
    }

    var vehicleText: String {
        let now = ProcessInfo.processInfo.systemUptime
        var result = HondaVehicle.configuration.signals.map { signal in
            var selected: (value: Double, time: TimeInterval)?
            for source in signal.sources {
                if let record = records[source.message], !record.bytes.isEmpty,
                   selected.map({ record.time - $0.time > 30 }) ?? true {
                    selected = (source.decode(record.bytes), record.time)
                }
            }
            guard let selected else { return "\(signal.label)  —" }
            let value = signal.unit == "km/h" ? String(format: "%.1f", selected.value) : String(Int(selected.value))
            return "\(signal.label)  \(value) \(signal.unit)\(now - selected.time > 5 ? " (stale)" : "")"
        }
        if let flags = parkingBrake {
            result.append("Parking brake  \(flags & 16 != 0 ? "set" : "released") · flags \(hex([flags]))")
        } else {
            result.append("Parking brake  —")
        }
        return result.joined(separator: "   •   ")
    }

    #if DRIVE_RENDER
    func touchFixture(_ touch: HondaTouch) { primaryReady.insert(generalProtocol); receive(.touch(touch), from: generalProtocol) }
    func parkingFixture(_ flags: UInt8?, age: TimeInterval = 0) {
        primaryReady.insert(generalProtocol)
        parkingBrake = flags
        parkingBrakeAt = flags == nil ? nil : ProcessInfo.processInfo.systemUptime-age
        refresh()
    }
    func clearParkingFixture() { primaryReady.removeAll(); parkingBrake = nil; parkingBrakeAt = nil; refresh() }
    #endif
}
