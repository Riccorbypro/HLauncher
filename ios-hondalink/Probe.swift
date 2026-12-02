// SPDX-License-Identifier: GPL-3.0-only
import ExternalAccessory
import UIKit

enum HDMIChoice: String, CaseIterable {
    case automatic = "Automatic"
    case civic = "720×480"
    case vga = "640×480"

    var resolution: CGSize? {
        switch self {
        case .automatic: nil
        case .civic: CGSize(width: 720, height: 480)
        case .vga: CGSize(width: 640, height: 480)
        }
    }
}

final class Probe {
    let carPlayViewer = CarPlayViewer()
    private lazy var carPlayUSBProbe = CarPlayUSBProbe { [weak self] in self?.addLog($0) }
    private lazy var carPlayBootstrap = CarPlayBootstrap { [weak self] in self?.addLog($0) }

    private(set) var hdmiChoice = HDMIChoice(rawValue: UserDefaults.standard.string(forKey: "hdmiChoice") ?? "") ?? .civic
    private(set) var staticHDMI = false
    private weak var externalView: UIView?
    private var externalAttachedAt: TimeInterval?

    private(set) var status = "Waiting for HondaLink"
    private(set) var display = "Phone display"
    private(set) var log: [String] = []
    private(set) var frames = 0
    private(set) var lastTouch = "No radio touch received"
    private(set) var markers: [Int: CGPoint] = [:]
    private(set) var activeTouches = Set<Int>()
    private(set) var parkingBrake: UInt8?
    private var clearStatus: DispatchWorkItem?
    private var connections: [String: AccessoryConnection] = [:]
    private var records: [Int: (bytes: [UInt8], time: TimeInterval)] = [:]
    private var vehicleOwner: String?
    private var primaryReady = Set<String>()
    private var lastInventory: [String]?
    private let manager = EAAccessoryManager.shared()
    private let listeners = NSHashTable<UIView>.weakObjects()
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

    func watch(_ view: UIView) {
        listeners.add(view)
        view.setNeedsDisplay()
    }

    private func refresh() {
        for view in listeners.allObjects where !staticHDMI || view !== externalView {
            view.setNeedsDisplay()
        }
    }

    func selectHDMI(_ choice: HDMIChoice) {
        hdmiChoice = choice
        UserDefaults.standard.set(choice.rawValue, forKey: "hdmiChoice")
        addLog("HDMI preference \(choice.rawValue) for the next plug-in")
    }

    func toggleStaticHDMI() {
        staticHDMI.toggle()
        carPlayViewer.setHDMI(staticHDMI ? nil : externalView)
        externalView?.setNeedsDisplay()
        addLog(staticHDMI ? "Static HDMI pattern enabled" : "Live HDMI canvas enabled")
    }

    func attachDisplay(_ view: UIView, mode: String, details: String) {
        externalView = view
        if !staticHDMI { carPlayViewer.setHDMI(view) }
        externalAttachedAt = ProcessInfo.processInfo.systemUptime
        display = "External \(mode)"
        addLog("HDMI scene attached: \(details)")
    }

    func detachDisplay(_ view: UIView?) {
        guard let view, view === externalView else { return }
        let seconds = ProcessInfo.processInfo.systemUptime - (externalAttachedAt ?? 0)
        externalView = nil
        carPlayViewer.setHDMI(nil)
        externalAttachedAt = nil
        display = "Phone display"
        addLog(String(format: "HDMI scene detached after %.1f s", seconds))
    }

    func testCarPlayUSBService() {
        carPlayUSBProbe.start()
    }

    func testCarPlayBootstrap() {
        carPlayBootstrap.start()
    }

    func startCarPlayViewer(_ url: URL) {
        carPlayViewer.start(url: url) { [weak self] message in self?.addLog(message) }
    }

    func logDisplayEvent(_ value: String) {
        addLog(value)
    }

    private func addLog(_ value: String) {
        let timestamp = Date().formatted(date: .omitted, time: .standard)
        log.append("\(timestamp)  \(value)")
        if log.count > 150 { log.removeFirst(log.count - 150) }
        refresh()
    }

    func setDisplayModes(_ list: String) {
        addLog("External display modes: \(list)")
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
            if touch.contacts.contains(where: { $0.action == 1 }) { addLog("Radio touch \(lastTouch)") }
        case .clearTouch:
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
            clearStatus?.cancel()
            let expire = DispatchWorkItem { [weak self] in
                self?.parkingBrake = nil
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
}
