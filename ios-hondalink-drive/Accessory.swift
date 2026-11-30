// SPDX-License-Identifier: GPL-3.0-only
import ExternalAccessory
import Foundation

final class AccessoryConnection: NSObject, StreamDelegate {
    let accessory: EAAccessory
    let name: String
    var event: ((HondaEvent) -> Void)?
    var closed: ((String) -> Void)?
    var claimVehicle: (() -> Bool)?
    private let session: EASession
    private let input: InputStream
    private let output: OutputStream
    private let deviceID: [UInt8]
    private var pending: [UInt8] = []
    private var active = true
    private var opened = false
    private var reportedBytes = false
    private var retry: DispatchWorkItem?
    private lazy var link = HondaLink(name: name, deviceID: deviceID, send: { [weak self] bytes in
        self?.enqueue(bytes)
    }, claimVehicle: { [weak self] in
        self?.claimVehicle?() ?? false
    }, report: { [weak self] event in
        self?.event?(event)
    })

    init?(accessory: EAAccessory, name: String, deviceID: [UInt8]) {
        guard let session = EASession(accessory: accessory, forProtocol: name),
              let input = session.inputStream, let output = session.outputStream else { return nil }
        self.accessory = accessory
        self.name = name
        self.session = session
        self.input = input
        self.output = output
        self.deviceID = deviceID
        super.init()
    }

    func start() {
        for stream: Stream in [input, output] {
            stream.delegate = self
            stream.schedule(in: .main, forMode: .common)
            stream.open()
        }
    }

    func requestVehicle() {
        if active { link.requestVehicle() }
    }

    func stop() {
        guard active else { return }
        active = false
        retry?.cancel()
        for stream: Stream in [input, output] {
            stream.delegate = nil
            stream.close()
            stream.remove(from: .main, forMode: .common)
        }
        pending.removeAll()
    }

    private func fail(_ reason: String) {
        stop()
        closed?(reason)
    }

    private func enqueue(_ bytes: [UInt8]) {
        guard active else { return }
        guard pending.count + bytes.count <= 65536 else {
            fail("Output queue full")
            return
        }
        pending.append(contentsOf: bytes)
        flush()
    }

    private func flush() {
        while active, output.hasSpaceAvailable, !pending.isEmpty {
            let result = pending.withUnsafeBufferPointer {
                output.write($0.baseAddress!, maxLength: $0.count)
            }
            if result < 0 {
                fail(output.streamError?.localizedDescription ?? "Accessory write failed")
                return
            }
            if result == 0 { return }
            pending.removeFirst(result)
        }
    }

    func stream(_ stream: Stream, handle eventCode: Stream.Event) {
        guard active else { return }
        if eventCode.contains(.errorOccurred) || eventCode.contains(.endEncountered) {
            fail(stream.streamError?.localizedDescription ?? "Accessory stream ended")
            return
        }
        if stream === output, !opened,
           eventCode.contains(.openCompleted) || eventCode.contains(.hasSpaceAvailable) {
            opened = true
            event?(.log("Accessory output stream open"))
            // Give iOS a moment to publish the session before the first request.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { [weak self] in
                guard let self, self.active else { return }
                self.link.start()
                let retry = DispatchWorkItem { [weak self] in self?.link.start() }
                self.retry = retry
                DispatchQueue.main.asyncAfter(deadline: .now() + 1.5, execute: retry)
            }
        }
        if eventCode.contains(.hasSpaceAvailable) { flush() }
        if stream === input, eventCode.contains(.hasBytesAvailable) {
            var buffer = [UInt8](repeating: 0, count: 4096)
            while active, input.hasBytesAvailable {
                let count = input.read(&buffer, maxLength: buffer.count)
                if count < 0 {
                    fail(input.streamError?.localizedDescription ?? "Accessory read failed")
                    return
                }
                if count == 0 { return }
                if !reportedBytes {
                    reportedBytes = true
                    event?(.log("First accessory bytes: \(hex(buffer.prefix(min(count, 12))))"))
                }
                link.feed(Array(buffer.prefix(count)))
            }
        }
    }
}
