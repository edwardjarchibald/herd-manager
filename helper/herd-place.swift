// herd-place: put Terminal windows at exact rects through the Accessibility API (0.6.39).
// Terminal's AppleScript `set bounds` is unreliable on macOS 26 with several displays (a window lands 8 px off, is
// pushed to the bottom of another display, or a second identical set moves it again). AXPosition/AXSize are exact.
// Usage: herd-place '<json {"<CGWindowID>": [l, t, r, b], ...}>'   (top-left coordinates of the primary display)
// Prints one JSON object {"<id>": [l, t, r, b]} with the rect each FOUND window really has afterwards (windows that
// are not in Terminal's AX window list, e.g. hidden ones, are simply absent: the caller falls back to AppleScript).
// Sets position, size, position again, and repeats up to 3 times until the origin is within 2 px (size within one character cell). Never touches any
// window that is not listed. Exit 3 = Accessibility not granted to the calling app (normally Terminal).
import AppKit
import ApplicationServices

@_silgen_name("_AXUIElementGetWindow") func _AXUIElementGetWindow(_ e: AXUIElement, _ out: UnsafeMutablePointer<CGWindowID>) -> AXError

guard CommandLine.arguments.count > 1,
      let data = CommandLine.arguments[1].data(using: .utf8),
      let raw = try? JSONSerialization.jsonObject(with: data) as? [String: [Double]] else { print("{}"); exit(2) }
guard AXIsProcessTrusted() else { print("{}"); exit(3) }
guard let term = NSWorkspace.shared.runningApplications.first(where: { $0.bundleIdentifier == "com.apple.Terminal" }) else { print("{}"); exit(0) }
let app = AXUIElementCreateApplication(term.processIdentifier)
var wins: CFTypeRef?
guard AXUIElementCopyAttributeValue(app, kAXWindowsAttribute as CFString, &wins) == .success, let list = wins as? [AXUIElement] else { print("{}"); exit(0) }

func rect(_ w: AXUIElement) -> [Double]? {
    var p: CFTypeRef?, s: CFTypeRef?; var pt = CGPoint.zero, sz = CGSize.zero
    guard AXUIElementCopyAttributeValue(w, kAXPositionAttribute as CFString, &p) == .success,
          AXUIElementCopyAttributeValue(w, kAXSizeAttribute as CFString, &s) == .success,
          AXValueGetValue(p as! AXValue, .cgPoint, &pt), AXValueGetValue(s as! AXValue, .cgSize, &sz) else { return nil }
    return [Double(pt.x), Double(pt.y), Double(pt.x + sz.width), Double(pt.y + sz.height)]
}
func put(_ w: AXUIElement, _ r: [Double]) {
    var pt = CGPoint(x: r[0], y: r[1]), sz = CGSize(width: r[2] - r[0], height: r[3] - r[1])
    if let pv = AXValueCreate(.cgPoint, &pt) { AXUIElementSetAttributeValue(w, kAXPositionAttribute as CFString, pv) }
    if let sv = AXValueCreate(.cgSize, &sz) { AXUIElementSetAttributeValue(w, kAXSizeAttribute as CFString, sv) }
    if let pv = AXValueCreate(.cgPoint, &pt) { AXUIElementSetAttributeValue(w, kAXPositionAttribute as CFString, pv) }   // again: a size change can clamp the origin
}
// Terminal snaps a window's size to whole character cells (a few px), so only the origin must be exact.
func close(_ a: [Double], _ b: [Double]) -> Bool { abs(a[0] - b[0]) <= 2 && abs(a[1] - b[1]) <= 2 && abs((a[2] - a[0]) - (b[2] - b[0])) <= 24 && abs((a[3] - a[1]) - (b[3] - b[1])) <= 24 }

var out: [String: [Double]] = [:]
for w in list {
    var id: CGWindowID = 0
    guard _AXUIElementGetWindow(w, &id) == .success, let want = raw[String(id)], want.count == 4 else { continue }
    for _ in 0..<3 {
        if let have = rect(w), close(have, want) { break }
        put(w, want)
    }
    if let have = rect(w) { out[String(id)] = have }
}
if let d = try? JSONSerialization.data(withJSONObject: out), let s = String(data: d, encoding: .utf8) { print(s) }
