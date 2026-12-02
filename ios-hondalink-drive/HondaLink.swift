// SPDX-License-Identifier: GPL-3.0-only
import Foundation

let generalProtocol = "jp.co.honda.rd.dispaudio.app.generals"
let hondaProtocol = "jp.co.honda.rd.dispaudio.app.hondalink"
let hondaProtocols = [generalProtocol, hondaProtocol]
let connectID = "com.honda.hondalink.connect"
// Both IDs occur in the radio's iAP RequestApplicationLaunch path. iOS owns
// that layer; URL registration makes this app an actual launch handler.
let hondaLaunchSchemes = [connectID, "com.honda.hondalink.launcher"]
func isHondaLaunchURL(_ url: URL) -> Bool {
    guard let scheme = url.scheme?.lowercased() else { return false }
    return hondaLaunchSchemes.contains(scheme)
}
let appName = "HondaLink Drive"

func be(_ bytes: ArraySlice<UInt8>) -> Int {
    bytes.reduce(0) { ($0 << 8) | Int($1) }
}

func hex(_ bytes: some Sequence<UInt8>) -> String {
    bytes.map { String(format: "%02X", $0) }.joined(separator: " ")
}

struct HondaContact {
    let slot: Int
    let action: UInt8
    let x: Int
    let y: Int
}

struct HondaTouch {
    let elapsed: Int
    let count: Int
    let contacts: [HondaContact]

    init?(_ bytes: [UInt8]) {
        guard bytes.count >= 4 else { return nil }
        elapsed = be(bytes[0..<3])
        count = Int(bytes[3])
        guard count <= 2, bytes.count == (count == 0 ? 4 : 14) else { return nil }
        var contacts: [HondaContact] = []
        if count > 0 {
            for slot in 0..<2 {
                let index = 4 + 5 * slot
                let action = bytes[index]
                let x = be(bytes[index + 1..<index + 3])
                let y = be(bytes[index + 3..<index + 5])
                guard [0, 1, 2, 255].contains(action),
                      (action != 1 && action != 2) || (x <= 32767 && y <= 32767) else { return nil }
                contacts.append(HondaContact(slot: slot, action: action, x: x, y: y))
            }
        }
        self.contacts = contacts
    }
}

struct CommonLink {
    private var body: [UInt8] = []
    private var escaped = false
    private var framed = false

    static func encode(_ id: UInt8, _ payload: [UInt8]) -> [UInt8] {
        var body = [id] + payload
        body.append(body.reduce(0, ^))
        return [0x9f, 2] + body.flatMap { $0 == 0x9f ? [$0, $0] : [$0] } + [0x9f, 3]
    }

    mutating func feed(_ bytes: [UInt8], receive: (UInt8, [UInt8]) -> Void, invalid: () -> Void) {
        for byte in bytes {
            if escaped {
                escaped = false
                switch byte {
                case 2:
                    body.removeAll(keepingCapacity: true)
                    framed = true
                case 3 where framed:
                    if body.count >= 2 && body.reduce(0, ^) == 0 {
                        receive(body[0], Array(body.dropFirst().dropLast()))
                    } else {
                        invalid()
                    }
                    body.removeAll(keepingCapacity: true)
                    framed = false
                case 0x9f where framed:
                    body.append(byte)
                default:
                    if framed { invalid() }
                    body.removeAll(keepingCapacity: true)
                    framed = false
                }
            } else if byte == 0x9f {
                escaped = true
            } else if framed {
                body.append(byte)
            }
            if body.count > 65536 {
                body.removeAll()
                framed = false
                invalid()
            }
        }
    }
}

enum HondaEvent {
    case log(String)
    case touch(HondaTouch)
    case clearTouch
    case displayReady
    case radioStatus(UInt8)
    case vehicleRecords([Int: [UInt8]])
    case vehicleReset
}

final class HondaLink {
    private enum Stage { case idle, authRequested, started }
    let name: String
    private let deviceID: [UInt8]
    private let sendBytes: ([UInt8]) -> Void
    private let report: (HondaEvent) -> Void
    private let claimVehicle: () -> Bool
    private var parser = CommonLink()
    private var stage = Stage.idle
    private var metadata: Set<UInt8> = []
    private var ready = false
    private var sentIdentity = false
    private var vehicleKey: Data?
    private var subscribed = false
    private var receivedVehicleData = false
    private var authRetries = 0
    private var vehicleSettingsRejected = false

    init(name: String, deviceID: [UInt8], send: @escaping ([UInt8]) -> Void,
         claimVehicle: @escaping () -> Bool, report: @escaping (HondaEvent) -> Void) {
        self.name = name
        self.deviceID = deviceID
        self.sendBytes = send
        self.claimVehicle = claimVehicle
        self.report = report
    }

    func start() {
        guard stage == .idle || (stage == .authRequested && authRetries < 2) else { return }
        stage = .authRequested
        authRetries += 1
        send(0, [0])
        report(.log("CommonLink authentication requested"))
    }

    func feed(_ bytes: [UInt8]) {
        // Parse first so frame handlers can reset session state independently.
        var frames: [(UInt8, [UInt8])] = []
        parser.feed(bytes, receive: { frames.append(($0, $1)) },
                    invalid: { report(.log("Invalid CommonLink frame")) })
        for (message, payload) in frames { handle(message, payload) }
    }

    private func send(_ message: UInt8, _ payload: [UInt8]) {
        sendBytes(CommonLink.encode(message, payload))
    }

    private func handle(_ message: UInt8, _ payload: [UInt8]) {
        switch message {
        case 1 where payload == [0, 0x10, 0, 0, 0, 0] || payload == [0, 0x10, 0, 1, 0, 0]:
            guard stage == .authRequested else { return }
            stage = .started
            send(0, [1, 1])
            if name == generalProtocol { send(8, [1] + Array(connectID.utf8) + [0]) }
            report(.log("CommonLink handshake started"))
        case 9 where payload.count == 1 && stage == .started:
            let field = payload[0]
            switch field {
            case 1: send(8, [1] + Array(connectID.utf8) + [0])
            case 2: send(8, [2] + Array(appName.utf8) + [0])
            case 3: send(8, [3, 1])
            default: return
            }
            metadata.insert(field)
        case 0x62 where payload == [0x10, 0xff] && stage == .started:
            send(0x63, [0x10, 0x60])
            if !ready {
                ready = true
                send(0x10, [])
                report(.log("HondaLink display ready. Touch the radio."))
                report(.displayReady)
            }
        case 1 where payload == [0x13] && stage == .started && metadata.isSuperset(of: [2, 3]):
            send(0, [0x13, 1])
        case 0xb1 where payload == [0]:
            let maker = Array("Apple".utf8)
            let model = Array("iPhone".utf8)
            let identity = [UInt8(0), UInt8(maker.count)] + maker + [UInt8(model.count)] + model
            sentIdentity = true
            // The 0x060c field is the protocol compatibility value sent by HLauncher.
            send(0xb2, identity + [6, 12, UInt8(deviceID.count)] + deviceID + [0, 0, 0, 0, 0, 0xff])
        case 0xb1 where payload.count == 13 && payload[0] == 1:
            let accepted = payload[1] != 0
            let can = payload[10] & 8 != 0
            report(.log("Honda auth result \(payload[1]), flags \(hex([payload[10]])), CAN \(can ? "available" : "unavailable")"))
            if !accepted {
                resetVehicle()
            } else if can && vehicleKey == nil && sentIdentity {
                if let seed = Data(base64Encoded: Data(payload[2..<10])), !seed.isEmpty {
                    vehicleKey = HondaVehicle.key(seed: seed, deviceID: deviceID)
                } else {
                    report(.log("Invalid CAN authorization seed"))
                }
            }
        case 0x61 where name == generalProtocol && payload.count == 7 && payload[0] == 0x10:
            report(.radioStatus(payload[1]))
        case 0x43 where stage == .started:
            if let touch = HondaTouch(payload) { report(.touch(touch)) }
            else { report(.log("Invalid radio touch payload: \(hex(payload.prefix(16)))")) }
        case 0xc1 where subscribed:
            receiveVehicle(payload)
        case 0xb3 where payload == [0]:
            stage = .idle
            authRetries = 0
            ready = false
            sentIdentity = false
            metadata.removeAll()
            resetVehicle()
            report(.clearTouch)
            report(.log("HondaLink closed. Reopen it on the radio or tap Reconnect."))
        default:
            if message != 0x43 {
                report(.log("RX \(hex([message])): \(hex(payload.prefix(12))) (\(payload.count) B)"))
            }
        }
        if stage == .started { requestVehicle() }
    }

    private func resetVehicle() {
        vehicleKey = nil
        if subscribed { report(.vehicleReset) }
        subscribed = false
        receivedVehicleData = false
        vehicleSettingsRejected = false
    }

    func requestVehicle() {
        guard stage == .started, vehicleKey != nil, !subscribed, claimVehicle() else { return }
        subscribed = true
        send(0xc2, HondaVehicle.subscription)
        report(.log("Requested read-only speed, RPM and coolant"))
    }

    private func receiveVehicle(_ payload: [UInt8]) {
        if payload.count == 3 && payload[0] == 2 {
            vehicleSettingsRejected = payload[1] != 0
            report(.log("CAN subscription result \(payload[1])"))
        } else if !vehicleSettingsRejected, payload.starts(with: [0, 2]), let vehicleKey {
            guard let records = HondaVehicle.records(payload, key: vehicleKey) else {
                report(.log("Invalid encrypted CAN data or unsupported record type"))
                return
            }
            if !receivedVehicleData {
                receivedVehicleData = true
                report(.log("Receiving encrypted vehicle data"))
            }
            report(.vehicleRecords(records))
        }
    }
}
