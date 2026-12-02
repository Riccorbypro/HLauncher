// SPDX-License-Identifier: GPL-3.0-only
import Foundation
import CoreGraphics
import CommonCrypto

@main
enum ProtocolTests {
    static var checks = 0
    static func check(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        if !condition() { fatalError("FAIL: \(message)") }
    }
    static func touch(_ count: Int, _ a: (UInt8, Int, Int) = (0,0,0), _ b: (UInt8, Int, Int) = (0,0,0)) -> HondaTouch {
        var bytes: [UInt8] = [0,0,1,UInt8(count)]
        if count > 0 {
            for item in [a,b] {
                bytes += [item.0, UInt8(item.1 >> 8), UInt8(item.1 & 255), UInt8(item.2 >> 8), UInt8(item.2 & 255)]
            }
        }
        return HondaTouch(bytes)!
    }
    static func main() {
        var frameTiming = FrameTiming(targetFPS: 60)
        for i in 0...60 { frameTiming.add(Double(i)/60) }
        check(abs((frameTiming.observedFPS ?? 0)-60) < 0.01 && frameTiming.lateIntervals == 0, "steady 60 Hz callback cadence")
        frameTiming.add(1.05)
        check(frameTiming.lateIntervals == 1 && abs(frameTiming.largestGap-0.05) < 0.001, "frame sampler detects a 50 ms callback gap")
        let intervalCount = frameTiming.intervals
        frameTiming.add(.nan); frameTiming.add(0.5); frameTiming.add(1.05)
        check(frameTiming.intervals == intervalCount, "invalid and repeated timestamps cannot inflate reported cadence")
        check(isHondaLaunchURL(URL(string: "com.honda.hondalink.connect://")!), "Connect launch URL is handled")
        check(isHondaLaunchURL(URL(string: "com.honda.hondalink.launcher://")!), "Launcher launch URL is handled")
        check(!isHondaLaunchURL(URL(string: "hondalinkdrive://spotify-callback#access_token=secret")!), "Spotify callback stays outside Honda handler")
        check(!isHondaLaunchURL(URL(string: "https://example.com")!), "unrelated URLs cannot trigger Honda sessions")
        var parking = ParkingEvidence()
        check(!parking.permitsKeyboard(at: 100),"unknown parking cannot enable keyboard")
        parking = ParkingEvidence(connected:true,brakeEngaged:true,brakeAt:99)
        check(parking.permitsKeyboard(at:100),"fresh engaged brake permits keyboard")
        check(!parking.permitsKeyboard(at:104),"parking evidence expires at five seconds")
        check(!parking.permitsKeyboard(at:98),"future timestamp cannot enable keyboard")
        parking.brakeEngaged = false
        check(!parking.permitsKeyboard(at:100),"released brake blocks keyboard")
        parking.brakeEngaged = true; parking.connected = false
        check(!parking.permitsKeyboard(at:100),"disconnect blocks keyboard")
        parking.connected = true; parking.speedKMH = 5; parking.speedAt = 99
        check(!parking.permitsKeyboard(at:100),"reported movement overrides engaged brake")
        parking.speedKMH = 0
        check(parking.permitsKeyboard(at:100),"fresh stationary vehicle permits parked input")
        parking.speedKMH = .nan
        check(!parking.permitsKeyboard(at:100),"invalid speed is not stationary evidence")
        let payload: [UInt8] = [0,0,1,1,1,0,159,0,255,0,0,0,0,0]
        let encoded = CommonLink.encode(0x43,payload)
        for split in 0...encoded.count {
            var parser = CommonLink(); var received = 0; var invalid = 0
            let handler: (UInt8,[UInt8]) -> Void = { id,bytes in
                check(id == 0x43 && bytes == payload,"fragmented frame contents")
                received += 1
            }
            parser.feed(Array(encoded.prefix(split)),receive:handler,invalid:{invalid += 1})
            parser.feed(Array(encoded.dropFirst(split)),receive:handler,invalid:{invalid += 1})
            check(received == 1 && invalid == 0,"split \(split), escaped payload survives")
        }
        var parser = CommonLink(); var received = 0; var invalid = 0
        var damaged = encoded; damaged[3] ^= 1
        parser.feed(damaged+encoded,receive:{_,_ in received += 1},invalid:{invalid += 1})
        check(received == 1 && invalid == 1,"checksum rejection and resynchronization")
        check(HondaTouch([0,0,0,3]) == nil,"reject unsupported contact count")
        check(HondaTouch([0,0,0,1]) == nil,"reject truncated touch packet")
        check(HondaTouch([0,0,0,1,1,128,0,0,0,0,0,0,0,0]) == nil,"reject out-of-range down")

        var input = RemoteInput()
        check(input.feed(touch(1,(2,2000,3000))).isEmpty,"orphan move cannot press")
        _ = input.cancel()
        let began = input.feed(touch(1,(1,1000,2000)))
        check(began.count == 1,"down starts gesture")
        let moved = input.feed(touch(1,(2,5000,7000)))
        check(moved.count == 1,"move emits delta")
        let ended = input.feed(touch(1,(255,0,0)))
        if case .ended(let point,_) = ended.first {
            check(abs(point.x-5000.0/32767) < 0.0001,"up uses last real position, not zeroed release coordinates")
        } else { check(false,"explicit up ends gesture") }
        check(input.feed(touch(0)).isEmpty,"duplicate all-up cannot click twice")
        _ = input.feed(touch(1,(1,1000,2000)))
        check(input.feed(touch(0)).count == 1,"count-zero ends active gesture")
        _ = input.feed(touch(1,(1,9000,9000)))
        let two = input.feed(touch(2,(2,9000,9000),(1,22000,22000)))
        if case .cancelled = two.first {} else { check(false,"second contact cancels pending tap") }
        check(input.feed(touch(2,(2,6000,6000),(2,25000,25000))).count == 1,"pinch emits incremental scale")
        check(input.feed(touch(1,(2,6000,6000),(255,0,0))).isEmpty,"lifting one pinch finger cannot click")
        check(input.feed(touch(0)).isEmpty,"pinch final release cannot click")
        _ = input.feed(touch(1,(1,8000,8000)))
        check(input.cancel().count == 1,"disconnect cancels press")
        check(input.feed(touch(0)).isEmpty,"release after disconnect cannot click")

        for size in [CGSize(width:720,height:480),CGSize(width:1920,height:1080),CGSize(width:800,height:600),CGSize(width:390,height:300)] {
            let bounds = CGRect(origin:.zero,size:size)
            let rect = CanvasGeometry.fitted(in:bounds)
            check(abs(rect.width/rect.height-1.5)<0.00001,"canvas aspect ratio for \(size)")
            let center = CanvasGeometry.logical(CGPoint(x:bounds.midX,y:bounds.midY),in:bounds)!
            check(abs(center.x-360)<0.001 && abs(center.y-240)<0.001,"center mapping for \(size)")
            if rect.minX > 1 { check(CanvasGeometry.logical(CGPoint(x:0,y:bounds.midY),in:bounds)==nil,"ignore pillarbox touch") }
            if rect.minY > 1 { check(CanvasGeometry.logical(CGPoint(x:bounds.midX,y:0),in:bounds)==nil,"ignore letterbox touch") }
        }

        // Exercise the exact CommonLink authentication/display-ready exchange.
        var sent: [[UInt8]] = []; var events: [HondaEvent] = []
        let link = HondaLink(name:generalProtocol,deviceID:[2,1,2,3,4,5],send:{sent.append($0)},claimVehicle:{false},report:{events.append($0)})
        link.start()
        link.feed(CommonLink.encode(1,[0,0x10,0,0,0,0]))
        link.feed(CommonLink.encode(9,[2])); link.feed(CommonLink.encode(9,[3]))
        link.feed(CommonLink.encode(0x62,[0x10,0xff]))
        link.feed(CommonLink.encode(0x43,payload))
        check(events.contains { if case .displayReady = $0 {return true};return false },"display ready handshake")
        check(events.contains { if case .touch = $0 {return true};return false },"authenticated touch forwarding")
        check(sent.contains(CommonLink.encode(0x63,[0x10,0x60])),"same display-ready reply as working probe")
        link.feed(CommonLink.encode(0xb3,[0]))
        check(events.contains { if case .clearTouch = $0 {return true};return false },"session close clears touches")
        let before = events.count
        link.feed(CommonLink.encode(0x43,payload))
        check(events.count == before,"touch rejected after close")

        let key = HondaVehicle.key(seed:Data([4,5,6]),deviceID:[7,8,9,10,11,12],prefix:[1,2,3])
        check(key.count==16,"legacy CAN key length")
        check(key.map { String(format:"%02x",$0) }.joined() == "d2bc225f9724ea69812867fc45794a2e",
              "CAN key derivation matches independent MD5 fixture")
        let plain: [UInt8] = [0,1,0x99,0xf0,0,1,2,0x12,0x34]
        var encrypted = [UInt8](repeating:0,count:32); var written = 0
        let status = key.withUnsafeBytes { k in
            CCCrypt(CCOperation(kCCEncrypt),CCAlgorithm(kCCAlgorithmAES),CCOptions(kCCOptionPKCS7Padding),
                    k.baseAddress,16,[UInt8](repeating:0,count:16),plain,plain.count,&encrypted,32,&written)
        }
        check(status==kCCSuccess,"create encrypted CAN fixture")
        var header: [UInt8] = [0,2,0,0,0,0,0,0,0,0,0,0,0,0,UInt8(written)]
        header += encrypted.prefix(written)
        check(HondaVehicle.records(header,key:key)?[0x99f00001] == [0x12,0x34],"encrypted vehicle record survives")
        check(HondaVehicle.records(Array(header.dropLast()),key:key)==nil,"truncated encrypted CAN rejected")
        if case .coordinate(let latitude,let longitude,_) = MapsLink.parse("https://maps.apple.com/?daddr=37.3317%2C-122.0307&dirflg=d") {
            check(abs(latitude-37.3317)<0.0001 && abs(longitude+122.0307)<0.0001,"Apple Maps driving destination import")
        } else { check(false,"parse Apple Maps direction link") }
        if case .search(let address) = MapsLink.parse("https://maps.apple.com/?daddr=1+Infinite+Loop%2C+Cupertino") {
            check(address == "1 Infinite Loop, Cupertino","decode shared address")
        } else { check(false,"parse address direction link") }
        if case .unsupported = MapsLink.parse("https://example.com/?daddr=37,-122") {} else { check(false,"reject unrelated URL") }
        if case .unsupported = MapsLink.parse("https://maps.apple.com/?ll=37,-122") {} else { check(false,"viewport is not a destination") }
        if case .search(let address) = MapsLink.parse("Cupertino Library") { check(address=="Cupertino Library","plain copied destination") }
        else { check(false,"plain address import") }
        print("PASS: \(checks) protocol, framing, touch lifecycle, CAN and aspect-fit checks")
    }
}
