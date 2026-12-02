// SPDX-License-Identifier: GPL-3.0-only
import Foundation
import Network
import Darwin

/// Check whether a stock app can reach its own lockdown service. No pairing or
/// service-start requests are sent.
final class CarPlayUSBProbe {
    private let log: (String) -> Void
    private var connections: [String: NWConnection] = [:]
    private var timeout: DispatchWorkItem?
    private var reachable = false

    init(log: @escaping (String) -> Void) {
        self.log = log
    }

    func start() {
        timeout?.cancel()
        for connection in connections.values { connection.cancel() }
        connections.removeAll()
        reachable = false

        let targets = [("IPv4 loopback", "127.0.0.1"), ("IPv6 loopback", "::1")]
            + Self.wifiAddresses()
        log("USB service test: checking only this iPhone’s addresses on TCP 62078")
        guard let plist = try? PropertyListSerialization.data(
            fromPropertyList: ["Request": "QueryType", "Label": "HLauncher Probe"],
            format: .xml, options: 0
        ) else { return }
        var length = UInt32(plist.count).bigEndian
        let request = withUnsafeBytes(of: &length) { Data($0) } + plist

        for (label, host) in targets {
            let connection = NWConnection(host: NWEndpoint.Host(host), port: 62078, using: .tcp)
            connections[label] = connection
            connection.stateUpdateHandler = { [weak self, weak connection] state in
                guard let self, let connection, self.connections[label] === connection else { return }
                switch state {
                case .ready:
                    connection.send(content: request, completion: .contentProcessed { error in
                        guard self.connections[label] === connection else { return }
                        if let error { self.finish(label, "request failed (\(error))") }
                        else { self.receive(label, connection, data: Data()) }
                    })
                case .waiting(let error):
                    self.finish(label, "unreachable (\(error))")
                case .failed(let error):
                    self.finish(label, "failed (\(error))")
                default:
                    break
                }
            }
            connection.start(queue: .main)
        }
        let timeout = DispatchWorkItem { [weak self] in
            guard let self else { return }
            for label in Array(self.connections.keys) { self.finish(label, "timed out") }
        }
        self.timeout = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 8, execute: timeout)
    }

    private func receive(_ label: String, _ connection: NWConnection, data: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 4096) {
            [weak self, weak connection] chunk, _, complete, error in
            guard let self, let connection, self.connections[label] === connection else { return }
            let buffer = data + (chunk ?? Data())
            if buffer.count >= 4 {
                let length = buffer.prefix(4).reduce(0) { ($0 << 8) | Int($1) }
                guard (1...8192).contains(length) else {
                    self.finish(label, "unexpected response framing")
                    return
                }
                if buffer.count >= 4 + length {
                    let value = try? PropertyListSerialization.propertyList(
                        from: Data(buffer.dropFirst(4).prefix(length)), options: [], format: nil
                    )
                    if let reply = value as? [String: Any], reply["Type"] as? String == "com.apple.mobile.lockdown" {
                        self.reachable = true
                        self.finish(label, "lockdownd answered QueryType; no CarPlay session started")
                    } else {
                        self.finish(label, "reply did not identify itself as lockdownd")
                    }
                    return
                }
            }
            if complete || error != nil { self.finish(label, "closed before a complete reply") }
            else { self.receive(label, connection, data: buffer) }
        }
    }

    private func finish(_ label: String, _ result: String) {
        connections.removeValue(forKey: label)?.cancel()
        log("USB service test: \(label): \(result)")
        if connections.isEmpty {
            timeout?.cancel()
            timeout = nil
            log(reachable ? "USB service test: local transport reached; trusted startup remains untested"
                : "USB service test: no reachable lockdown service on tested addresses")
        }
    }

    private static func wifiAddresses() -> [(String, String)] {
        var interfaces: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&interfaces) == 0, let interfaces else { return [] }
        defer { freeifaddrs(interfaces) }
        var result: [(String, String)] = []
        var current: UnsafeMutablePointer<ifaddrs>? = interfaces
        while let entry = current {
            let info = entry.pointee
            current = info.ifa_next
            guard String(cString: info.ifa_name) == "en0",
                  let address = info.ifa_addr, Int32(address.pointee.sa_family) == AF_INET else { continue }
            var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            if getnameinfo(address, socklen_t(address.pointee.sa_len), &host, socklen_t(host.count),
                           nil, 0, NI_NUMERICHOST) == 0 {
                result.append(("own Wi-Fi address \(result.count + 1)", String(cString: host)))
            }
        }
        return result
    }
}
