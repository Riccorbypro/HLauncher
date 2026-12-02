// SPDX-License-Identifier: GPL-3.0-only
import CryptoKit
import Darwin
import Foundation
import Network

/// Probe the wireless CarPlay invitation and first RTSP exchange without accessory credentials.
final class CarPlayBootstrap: NSObject, NetServiceBrowserDelegate, NetServiceDelegate {
    private let log: (String) -> Void
    private let deviceID: UInt64 = 0x02484c435001
    private let pairingID = UUID().uuidString
    private let publicKey = Curve25519.Signing.PrivateKey().publicKey.rawRepresentation
    private let features = UInt64(0x615653aee2)
    private var listener: NWListener?
    private var browser: NetServiceBrowser?
    private var services: [NetService] = []
    private var invitation: NWConnection?
    private var incoming: [ObjectIdentifier: NWConnection] = [:]
    private var deadline: DispatchWorkItem?
    private var foundService = false
    private var invited = false
    private var sawCallback = false

    init(log: @escaping (String) -> Void) {
        self.log = log
    }

    private var mac: String {
        (0..<6).reversed().map { String(format: "%02X", Int((deviceID >> (8 * $0)) & 255)) }
            .joined(separator: ":")
    }

    func start() {
        stop()
        foundService = false
        invited = false
        sawCallback = false
        let listener: NWListener
        do {
            listener = try NWListener(using: .tcp)
        } catch {
            log("This iPhone: could not open the CarPlay listener")
            return
        }
        self.listener = listener
        let record = NWTXTRecord([
            "deviceid": mac, "features": "0x5653AEE2,0x61", "flags": "0x4",
            "model": "HLauncherProbe1,1", "srcvers": "950.7.1", "protovers": "1.1",
            "pi": pairingID, "pk": publicKey.map { String(format: "%02x", $0) }.joined(),
        ])
        listener.service = NWListener.Service(name: "HLauncher Loopback Probe", type: "_airplay._tcp",
                                               txtRecord: record)
        listener.stateUpdateHandler = { [weak self, weak listener] state in
            guard let self, let listener, self.listener === listener else { return }
            switch state {
            case .ready:
                self.log("This iPhone: RTSP listener ready on port \(listener.port?.rawValue ?? 0)")
                let browser = NetServiceBrowser()
                self.browser = browser
                browser.delegate = self
                browser.searchForServices(ofType: "_carplay-ctrl._tcp.", inDomain: "local.")
            case .failed(let error):
                self.log("This iPhone: listener failed (\(error))")
                self.stop()
            default:
                break
            }
        }
        listener.newConnectionHandler = { [weak self] in self?.acceptCallback($0) }
        listener.start(queue: .main)
        log("This iPhone: testing local CarPlay discovery for 25 seconds")
        let deadline = DispatchWorkItem { [weak self] in self?.finish() }
        self.deadline = deadline
        DispatchQueue.main.asyncAfter(deadline: .now() + 25, execute: deadline)
    }

    private func finish() {
        if sawCallback {
            log("This iPhone: iOS reached the local receiver; CarPlay pairing and video are unimplemented")
        } else if invited {
            log("This iPhone: invitation attempted; no RTSP request arrived")
        } else if foundService {
            log("This iPhone: no discovered CarPlay control service resolved to this phone")
        } else {
            log("This iPhone: no CarPlay control service discovered")
        }
        stop()
    }

    func stop() {
        deadline?.cancel()
        deadline = nil
        browser?.stop()
        browser = nil
        for service in services { service.stop() }
        services.removeAll()
        listener?.cancel()
        listener = nil
        invitation?.cancel()
        invitation = nil
        for connection in incoming.values { connection.cancel() }
        incoming.removeAll()
    }

    func netServiceBrowser(_ browser: NetServiceBrowser, didNotSearch errorDict: [String: NSNumber]) {
        let code = errorDict["NSNetServicesErrorCode"]?.intValue ?? 0
        log("This iPhone: Bonjour search failed (\(code)); check Local Network permission")
    }

    func netServiceBrowser(_ browser: NetServiceBrowser, didFind service: NetService, moreComing: Bool) {
        guard self.browser === browser, !invited, services.count < 16 else { return }
        foundService = true
        services.append(service)
        service.delegate = self
        service.resolve(withTimeout: 5)
    }

    func netServiceDidResolveAddress(_ sender: NetService) {
        guard !invited, listener != nil, services.contains(where: { $0 === sender }),
              let port = UInt16(exactly: sender.port).flatMap(NWEndpoint.Port.init(rawValue:)),
              let host = sender.addresses?.compactMap(Self.numericAddress)
                .first(where: { Self.ownAddresses().contains(Self.withoutScope($0)) }) else { return }

        // Use the verified address directly. Do not invite another device on the LAN.
        invited = true
        log("This iPhone: found this phone’s CarPlay control endpoint")
        let connection = NWConnection(host: NWEndpoint.Host(host), port: port, using: .tcp)
        invitation = connection
        connection.stateUpdateHandler = { [weak self, weak connection] state in
            guard let self, let connection, self.invitation === connection else { return }
            switch state {
            case .ready:
                let authority = host.contains(":") ? "[\(Self.withoutScope(host))]" : host
                let request = "GET /ctrl-int/1/connect HTTP/1.1\r\nHost: \(authority):\(port.rawValue)\r\nUser-Agent: AirPlay/950.7.1\r\nAirPlay-Receiver-Device-ID: \(self.deviceID)\r\nConnection: close\r\n\r\n"
                connection.send(content: Data(request.utf8), completion: .contentProcessed { error in
                    if let error { self.log("This iPhone: invitation send failed (\(error))") }
                    else { self.readInvitationResponse(connection, data: Data()) }
                })
            case .failed(let error):
                self.log("This iPhone: invitation connection failed (\(error))")
            default:
                break
            }
        }
        connection.start(queue: .main)
    }

    private func readInvitationResponse(_ connection: NWConnection, data: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 2048) { [weak self] chunk, _, complete, error in
            guard let self, self.invitation === connection else { return }
            let response = data + (chunk ?? Data())
            if let end = response.firstIndex(of: 10) {
                let line = String(decoding: response[..<end], as: UTF8.self)
                let status = line.split(separator: " ").dropFirst().first.flatMap { Int($0) }
                self.log(status.map { "This iPhone: invitation returned HTTP \($0)" }
                    ?? "This iPhone: no HTTP status in invitation response")
                connection.cancel()
            } else if complete || error != nil || response.count >= 2048 {
                self.log("This iPhone: no HTTP status in invitation response")
                connection.cancel()
            } else {
                self.readInvitationResponse(connection, data: response)
            }
        }
    }

    private func acceptCallback(_ connection: NWConnection) {
        guard listener != nil, incoming.count < 4,
              case let .hostPort(host, _) = connection.endpoint,
              Self.ownAddresses().contains(Self.withoutScope(String(describing: host))) else {
            connection.cancel()
            return
        }
        incoming[ObjectIdentifier(connection)] = connection
        connection.start(queue: .main)
        readCallback(connection, data: Data())
    }

    private func readCallback(_ connection: NWConnection, data: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 4096) { [weak self] chunk, _, complete, error in
            guard let self, self.incoming[ObjectIdentifier(connection)] === connection else { return }
            let request = data + (chunk ?? Data())
            if let delimiter = request.range(of: Data("\r\n\r\n".utf8)) {
                self.answer(connection, header: String(decoding: request[..<delimiter.lowerBound], as: UTF8.self))
            } else if complete || error != nil || request.count >= 8192 {
                self.closeCallback(connection)
            } else {
                self.readCallback(connection, data: request)
            }
        }
    }

    private func answer(_ connection: NWConnection, header: String) {
        let lines = header.components(separatedBy: "\r\n")
        let start = lines.first?.split(separator: " ") ?? []
        guard start.count == 3, start[2] == "RTSP/1.0" else {
            closeCallback(connection)
            return
        }
        let method = start[0]
        let path = URLComponents(string: String(start[1]))?.path ?? ""
        sawCallback = true
        let known = ["/info", "/pair-setup", "/pair-verify", "/auth-setup"]
        log("This iPhone: local RTSP callback \(String(method.prefix(20))) \(known.contains(path) ? path : "")")

        let sequence = lines.dropFirst().first { $0.lowercased().hasPrefix("cseq:") }
            .flatMap { UInt32($0.dropFirst(5).trimmingCharacters(in: .whitespaces)) }
        let isInfo = method == "GET" && path == "/info"
        let isOptions = method == "OPTIONS"
        let body = isInfo ? receiverInfo() : Data()
        var response = isInfo || isOptions ? "RTSP/1.0 200 OK\r\n" : "RTSP/1.0 501 Not Implemented\r\n"
        if let sequence { response += "CSeq: \(sequence)\r\n" }
        if isInfo { response += "Content-Type: application/x-apple-binary-plist\r\n" }
        if isOptions { response += "Public: OPTIONS, GET, POST\r\n" }
        response += "Content-Length: \(body.count)\r\n\r\n"
        connection.send(content: Data(response.utf8) + body, completion: .contentProcessed { [weak self] error in
            guard let self else { return }
            if error == nil && (isInfo || isOptions) { self.readCallback(connection, data: Data()) }
            else { self.closeCallback(connection) }
        })
    }

    private func receiverInfo() -> Data {
        let info: [String: Any] = [
            "name": "HLauncher Loopback Probe", "deviceID": mac, "model": "HLauncherProbe1,1",
            "sourceVersion": "950.7.1", "protocolVersion": "1.1", "features": NSNumber(value: features),
            "statusFlags": 4, "pi": pairingID, "pk": publicKey,
            "displays": [["uuid": pairingID, "widthPixels": 720, "heightPixels": 480]],
        ]
        return (try? PropertyListSerialization.data(fromPropertyList: info, format: .binary, options: 0)) ?? Data()
    }

    private func closeCallback(_ connection: NWConnection) {
        incoming.removeValue(forKey: ObjectIdentifier(connection))
        connection.cancel()
    }

    private static func withoutScope(_ address: String) -> String {
        String(address.split(separator: "%", maxSplits: 1).first ?? "").lowercased()
    }

    private static func numericAddress(_ data: Data) -> String? {
        data.withUnsafeBytes { buffer in
            guard let base = buffer.baseAddress, buffer.count >= MemoryLayout<sockaddr>.size else { return nil }
            return numericAddress(base.assumingMemoryBound(to: sockaddr.self))
        }
    }

    private static func numericAddress(_ address: UnsafePointer<sockaddr>) -> String? {
        guard address.pointee.sa_family == AF_INET || address.pointee.sa_family == AF_INET6 else { return nil }
        var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
        guard getnameinfo(address, socklen_t(address.pointee.sa_len), &host, socklen_t(host.count),
                          nil, 0, NI_NUMERICHOST) == 0 else { return nil }
        return String(cString: host)
    }

    private static func ownAddresses() -> Set<String> {
        var list: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&list) == 0, let list else { return [] }
        defer { freeifaddrs(list) }
        var matches = Set<String>()
        var current: UnsafeMutablePointer<ifaddrs>? = list
        while let entry = current {
            if let address = entry.pointee.ifa_addr, let value = numericAddress(UnsafePointer(address)) {
                matches.insert(withoutScope(value))
            }
            current = entry.pointee.ifa_next
        }
        return matches
    }
}
