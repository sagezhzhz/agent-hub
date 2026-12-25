import AppKit

// The status cat sitting, and its head alone for the sizes where the whole cat would blur.
// Both are drawn by agent_hub_pet.py, in its white coat.
let cat = [
    "......##...##..",
    ".....#xb###bx#.",
    ".....#x1bbb1x#.",
    ".....#b1b1b2b#.",
    ".....#bbobobb#.",
    ".....#bbobobb#.",
    ".....#b1www1b#.",
    "......#DDDDD#..",
    ".....#b1www1b#.",
    ".#...#b1www12b#",
    "#1#.#b1bwwwb22#",
    "#b###bbbwwwbbb#",
    ".#b1bbxxxDxxxb#",
    "..############."]
let face = [
    ".##...##.",
    "#xb###bx#",
    "#x1bbb1x#",
    "#b1b1b2b#",
    "#bbobobb#",
    "#bbobobb#",
    "#b1www1b#",
    ".#######."]
let coat: [Character: Int] = ["#": 0x231d28, "1": 0xfbf9f5, "2": 0xfbf9f5, "D": 0x79757a, "b": 0xfbf9f5, "o": 0x3f78b5, "w": 0xffffff, "x": 0xfbf9f5]

let destination = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: destination, withIntermediateDirectories: true)
for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = size * scale
        let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
            bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        let context = NSGraphicsContext(bitmapImageRep: bitmap)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        context.cgContext.scaleBy(x: CGFloat(pixels) / 1024, y: CGFloat(pixels) / 1024)
        let tile = NSBezierPath(roundedRect: NSRect(x: 52, y: 52, width: 920, height: 920), xRadius: 210, yRadius: 210)
        NSColor(red: 0.61, green: 0.78, blue: 0.93, alpha: 1).setFill(); tile.fill()
        // Every cell is a whole number of pixels, so the drawing stays sharp.
        let art = size <= 32 ? face : cat
        let cell = max(1, pixels * (size <= 32 ? 80 : 52) / 1024), unit = 1024 / CGFloat(pixels)
        let left = (pixels - art[0].count * cell) / 2, top = (pixels + art.count * cell) / 2
        for (row, line) in art.enumerated() {
            for (column, letter) in line.enumerated() {
                guard let hex = coat[letter] else { continue }
                NSColor(red: CGFloat(hex >> 16) / 255, green: CGFloat(hex >> 8 & 255) / 255, blue: CGFloat(hex & 255) / 255, alpha: 1).setFill()
                NSRect(x: CGFloat(left + column * cell) * unit, y: CGFloat(top - (row + 1) * cell) * unit,
                       width: CGFloat(cell) * unit, height: CGFloat(cell) * unit).fill()
            }
        }
        NSGraphicsContext.restoreGraphicsState()
        let suffix = scale == 2 ? "@2x" : ""
        try bitmap.representation(using: .png, properties: [:])!
            .write(to: destination.appendingPathComponent("icon_\(size)x\(size)\(suffix).png"))
    }
}
