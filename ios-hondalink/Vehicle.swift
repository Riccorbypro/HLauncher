// SPDX-License-Identifier: GPL-3.0-only
import CommonCrypto
import CryptoKit
import Foundation

enum HondaVehicle {
    struct Source: Decodable {
        let message: Int
        let length: Int
        let bits: Int
        let shift: Int
        let factor: Double
        let offset: Double

        func decode(_ bytes: [UInt8]) -> Double {
            let value = bytes.prefix(length).reduce(UInt64(0)) { ($0 << 8) | UInt64($1) }
            let padded = value << (8 * max(0, length - bytes.count))
            return Double((padded >> shift) & ((1 << bits) - 1)) * factor + offset
        }
    }

    struct Signal: Decodable {
        let label: String
        let unit: String
        let sources: [Source]
    }

    struct Configuration: Decodable {
        let prefix: [UInt8]
        let subscription: [UInt8]
        let signals: [Signal]
    }

    static let configuration: Configuration = {
        guard let url = Bundle.main.url(forResource: "Vehicle", withExtension: "json") else {
            preconditionFailure("Missing HondaLink vehicle definitions")
        }
        do {
            return try JSONDecoder().decode(Configuration.self, from: Data(contentsOf: url))
        } catch {
            preconditionFailure("Invalid HondaLink vehicle definitions: \(error)")
        }
    }()

    static var subscription: [UInt8] { configuration.subscription }

    static func key(seed: Data, deviceID: [UInt8], prefix: [UInt8] = configuration.prefix) -> Data {
        // MD5 is required by this legacy application protocol.
        Data(Insecure.MD5.hash(data: Data(prefix) + seed + Data(deviceID)))
    }

    static func records(_ payload: [UInt8], key: Data) -> [Int: [UInt8]]? {
        guard payload.count >= 31, payload.starts(with: [0, 2]), payload[11] == 0,
              be(payload[12..<15]) == payload.count - 15, key.count == 16 else { return nil }
        let source = Array(payload.dropFirst(15))
        guard source.count % 16 == 0 else { return nil }
        var output = [UInt8](repeating: 0, count: source.count + 16)
        let capacity = output.count
        let iv = [UInt8](repeating: 0, count: 16)
        var written = 0
        let status = key.withUnsafeBytes { keyBytes in
            CCCrypt(CCOperation(kCCDecrypt), CCAlgorithm(kCCAlgorithmAES), CCOptions(kCCOptionPKCS7Padding),
                    keyBytes.baseAddress, key.count, iv, source, source.count, &output, capacity, &written)
        }
        guard status == kCCSuccess, written >= 2 else { return nil }
        let count = be(output[0..<2])
        guard count <= (written - 2) / 5 else { return nil }
        var cursor = 2
        var records: [Int: [UInt8]] = [:]
        for _ in 0..<count {
            guard cursor + 5 <= written else { return nil }
            let id = be(output[cursor..<cursor + 4])
            let size = Int(output[cursor + 4])
            cursor += 5
            guard cursor + size <= written else { return nil }
            records[id] = Array(output[cursor..<cursor + size])
            cursor += size
        }
        return cursor == written ? records : nil
    }
}
