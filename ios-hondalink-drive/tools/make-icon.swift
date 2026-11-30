// SPDX-License-Identifier: GPL-3.0-only
import AppKit

let output = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
for (pixels, name) in [(120,"AppIcon60x60@2x.png"),(180,"AppIcon60x60@3x.png"),(1024,"AppIcon.png")] {
    let image = NSImage(size:NSSize(width:pixels,height:pixels))
    image.lockFocus()
    let context = NSGraphicsContext.current!.cgContext
    context.scaleBy(x:CGFloat(pixels)/1024,y:CGFloat(pixels)/1024)
    NSColor(calibratedRed:0.025,green:0.12,blue:0.25,alpha:1).setFill()
    NSBezierPath(rect:NSRect(x:0,y:0,width:1024,height:1024)).fill()
    let stripe = NSBezierPath()
    stripe.move(to:NSPoint(x:90,y:0));stripe.curve(to:NSPoint(x:810,y:1024),controlPoint1:NSPoint(x:1020,y:500),controlPoint2:NSPoint(x:220,y:600))
    NSColor(calibratedRed:0.03,green:0.57,blue:0.83,alpha:1).setStroke();stripe.lineWidth=175;stripe.stroke()
    NSColor.white.setStroke();stripe.lineWidth=90;stripe.stroke()
    NSColor(calibratedRed:0.02,green:0.25,blue:0.48,alpha:1).setStroke();stripe.lineWidth=48;stripe.stroke()
    let arrow=NSBezierPath();arrow.move(to:NSPoint(x:512,y:700));arrow.line(to:NSPoint(x:355,y:335));arrow.line(to:NSPoint(x:512,y:410));arrow.line(to:NSPoint(x:669,y:335));arrow.close()
    NSColor.white.setFill();arrow.fill()
    image.unlockFocus()
    let bitmap=NSBitmapImageRep(cgImage:image.cgImage(forProposedRect:nil,context:nil,hints:nil)!)
    try bitmap.representation(using:.png,properties:[:])!.write(to:output.appendingPathComponent(name))
}
