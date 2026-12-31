// Agent Hub island: a Dynamic Island–style strip around the MacBook notch
// (or the top centre of the menu bar) showing conversations that need you.
//
// agent_hub.py compiles and starts this with its port and PID; it reads the
// hub's /api/sessions every few seconds and quits when the hub does.
// Hover to see the list, click a row to jump into that conversation.
//
// `agent-hub-island --press-link <bundle id> <path[?query]> [--prompt]` instead presses the link to <path>
// in that app's window and exits: for apps like Antigravity, whose URL scheme can't open one
// conversation but whose sidebar links can. It needs Accessibility access; --prompt asks for it.
// Exit status: 0 pressed, 2 no Accessibility access, 3 link not found, 4 press failed.
//
// `agent-hub-island --read-photo <picture> <out.png>` decodes a picture for the cat dialog and exits: it
// writes the frames side by side and prints their count, speed and the cat's head as JSON.

import AppKit
import ApplicationServices
import ImageIO
import SwiftUI
import Vision

func axValue(_ element: AXUIElement, _ name: String) -> AnyObject? {
    var value: AnyObject?
    return AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success ? value : nil
}

/// A link matches when its path is the wanted one and it has every query item the wanted one names.
func linkMatches(_ url: URL?, _ wanted: URLComponents) -> Bool {
    guard let url = url, let have = URLComponents(url: url, resolvingAgainstBaseURL: true) else { return false }
    let path = have.path.isEmpty ? "/" : have.path
    guard path == (wanted.path.isEmpty ? "/" : wanted.path) else { return false }
    let items = have.queryItems ?? []
    return (wanted.queryItems ?? []).allSatisfy { items.contains($0) }
}

func findLink(to wanted: URLComponents, in element: AXUIElement, depth: Int, budget: inout Int) -> AXUIElement? {
    budget -= 1
    if depth > 80 || budget < 0 { return nil }
    if (axValue(element, kAXRoleAttribute) as? String) == "AXLink", let target = axValue(element, "AXURL") {
        if linkMatches((target as? URL) ?? URL(string: "\(target)"), wanted) { return element }
    }
    for child in (axValue(element, kAXChildrenAttribute) as? [AXUIElement]) ?? [] {
        if let hit = findLink(to: wanted, in: child, depth: depth + 1, budget: &budget) { return hit }
    }
    return nil
}

func pressLink(bundleID: String, path: String, prompt: Bool) -> Int32 {
    let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: prompt] as CFDictionary
    guard AXIsProcessTrustedWithOptions(options) else { return 2 }
    guard let wanted = URLComponents(string: path) else { return 3 }
    let deadline = Date().addingTimeInterval(5)  // the app may still be opening its window
    repeat {
        if let app = NSRunningApplication.runningApplications(withBundleIdentifier: bundleID).first {
            let root = AXUIElementCreateApplication(app.processIdentifier)
            // Chromium-based apps build their accessibility tree only once a client asks for it.
            AXUIElementSetAttributeValue(root, "AXManualAccessibility" as CFString, kCFBooleanTrue)
            let focused = axValue(root, kAXFocusedWindowAttribute).map { [$0 as! AXUIElement] } ?? []
            for window in focused + ((axValue(root, kAXWindowsAttribute) as? [AXUIElement]) ?? []) {
                var budget = 30000
                if let link = findLink(to: wanted, in: window, depth: 0, budget: &budget) {
                    return AXUIElementPerformAction(link, kAXPressAction as CFString) == .success ? 0 : 4
                }
            }
        }
        usleep(300_000)
    } while Date() < deadline
    return 3
}

// ---------------------------------------------------------------- pictures for the cat

/// Any picture macOS can open (HEIC, JPEG, PNG, GIF…), upright and at most `side` pixels, as up to 24 frames.
func loadFrames(_ path: String, side: Int) -> (frames: [CGImage], fps: Double) {
    guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil) else { return ([], 1) }
    let count = CGImageSourceGetCount(source)
    let type = CGImageSourceGetType(source) as String? ?? ""
    // Only these are animations; a HEIC or TIFF with several images is still one photo.
    let animated = count > 1 && ["com.compuserve.gif", "public.png", "org.webmproject.webp", "public.heics"].contains(type)
    let picks = animated ? Array(stride(from: 0, to: count, by: max(1, Int((Double(count) / 24).rounded(.up))))) : [CGImageSourceGetPrimaryImageIndex(source)]
    let options = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                   kCGImageSourceThumbnailMaxPixelSize: side] as [CFString: Any]
    let frames = picks.compactMap { CGImageSourceCreateThumbnailAtIndex(source, $0, options as CFDictionary) }
    var seconds = 0.0
    if animated {
        for i in 0..<count {
            let props = CGImageSourceCopyPropertiesAtIndex(source, i, nil) as? [String: Any] ?? [:]
            let delays = props.values.compactMap { ($0 as? [String: Any])?["DelayTime"] as? Double }
            seconds += max(delays.first ?? 0.1, 0.02)
        }
    }
    return (frames, seconds > 0 ? min(20, max(0.5, Double(frames.count) / seconds)) : 1)
}

func hasTransparency(_ image: CGImage) -> Bool {
    guard ![.none, .noneSkipFirst, .noneSkipLast].contains(image.alphaInfo) else { return false }
    var pixels = [UInt8](repeating: 0, count: 32 * 32 * 4)
    let context = CGContext(data: &pixels, width: 32, height: 32, bitsPerComponent: 8, bytesPerRow: 128,
                            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
    context?.draw(image, in: CGRect(x: 0, y: 0, width: 32, height: 32))
    return stride(from: 3, to: pixels.count, by: 4).filter { pixels[$0] < 128 }.count > 20
}

/// The animal lifted off its background, or nil when macOS can't (before 14) or finds no subject.
func cutOut(_ image: CGImage, animal: CGRect?) -> CGImage? {
    guard #available(macOS 14.0, *) else { return nil }
    let request = VNGenerateForegroundInstanceMaskRequest()
    let handler = VNImageRequestHandler(cgImage: image)
    guard (try? handler.perform([request])) != nil, let found = request.results?.first else { return nil }
    var wanted = found.allInstances
    if let animal = animal, wanted.count > 1 {
        // Keep the subject that fills most of the animal's box, not the person or cushion next to it.
        let map = found.instanceMask
        CVPixelBufferLockBaseAddress(map, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(map, .readOnly) }
        if let base = CVPixelBufferGetBaseAddress(map) {
            let w = CVPixelBufferGetWidth(map), h = CVPixelBufferGetHeight(map), stride = CVPixelBufferGetBytesPerRow(map)
            var votes: [Int: Int] = [:]
            for i in 0..<24 {
                for j in 0..<24 {
                    let x = Int((animal.minX + animal.width * (CGFloat(i) + 0.5) / 24) * CGFloat(w))
                    let y = Int((1 - animal.minY - animal.height * (CGFloat(j) + 0.5) / 24) * CGFloat(h))
                    guard (0..<w).contains(x), (0..<h).contains(y) else { continue }
                    let label = Int(base.load(fromByteOffset: y * stride + x, as: UInt8.self))
                    if label > 0 { votes[label, default: 0] += 1 }
                }
            }
            if let best = votes.max(by: { $0.value < $1.value }) { wanted = IndexSet(integer: best.key) }
        }
    }
    guard let buffer = try? found.generateMaskedImage(ofInstances: wanted, from: handler, croppedToInstancesExtent: false) else { return nil }
    let ci = CIImage(cvPixelBuffer: buffer)
    return CIContext().createCGImage(ci, from: ci.extent)
}

/// The head, in 0…1 image widths/heights from the top left: a square around it, and where its ears, eyes and nose are.
func findHead(_ image: CGImage) -> (box: [Double], points: [String: [Double]])? {
    let w = Double(image.width), h = Double(image.height)
    guard #available(macOS 14.0, *) else { return nil }
    let request = VNDetectAnimalBodyPoseRequest()
    try? VNImageRequestHandler(cgImage: image).perform([request])
    guard let joints = try? request.results?.first?.recognizedPoints(.head).filter({ $0.value.confidence > 0.3 }),
          joints.count >= 3 else { return nil }
    let points = Array(joints.values)
    let names: [VNAnimalBodyPoseObservation.JointName: String] = [
        .leftEarTop: "earTopL", .leftEarBottom: "earBottomL", .rightEarTop: "earTopR", .rightEarBottom: "earBottomR",
        .leftEye: "eyeL", .rightEye: "eyeR", .nose: "nose"]
    var places: [String: [Double]] = [:]
    for (joint, point) in joints { if let name = names[joint] { places[name] = [Double(point.location.x), 1 - Double(point.location.y)] } }
    let xs = points.map { Double($0.location.x) * w }, ys = points.map { (1 - Double($0.location.y)) * h }
    let midX = (xs.min()! + xs.max()!) / 2, midY = (ys.min()! + ys.max()!) / 2
    let side = max(xs.max()! - xs.min()!, ys.max()! - ys.min()!) * 1.45
    return ([(midX - side / 2) / w, (midY - side * 0.46) / h, side / w, side / h], places)
}

/// The colour of the brightest things in the photo (but not its few glints), as a guess at what white looks like in this light.
func sceneLight(_ image: CGImage) -> [Int]? {
    let n = 64
    var pixels = [UInt8](repeating: 0, count: n * n * 4)
    guard let context = CGContext(data: &pixels, width: n, height: n, bitsPerComponent: 8, bytesPerRow: n * 4,
                                  space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
    context.draw(image, in: CGRect(x: 0, y: 0, width: n, height: n))
    let sorted = stride(from: 0, to: pixels.count, by: 4).map { (Int(pixels[$0]), Int(pixels[$0 + 1]), Int(pixels[$0 + 2])) }
        .sorted { $0.0 * 3 + $0.1 * 6 + $0.2 < $1.0 * 3 + $1.1 * 6 + $1.2 }
    let bright = sorted[(sorted.count * 93 / 100)..<(sorted.count * 99 / 100)]
    return [bright.reduce(0) { $0 + $1.0 }, bright.reduce(0) { $0 + $1.1 }, bright.reduce(0) { $0 + $1.2 }].map { $0 / bright.count }
}

func readPhoto(_ path: String, to out: String) -> Int32 {
    var (frames, fps) = loadFrames(path, side: 640)
    if frames.count > 1 { (frames, _) = loadFrames(path, side: 192) }
    guard let first = frames.first else { return 1 }
    var cut = hasTransparency(first)
    var head: (box: [Double], points: [String: [Double]])?
    let light = cut || frames.count > 1 ? nil : sceneLight(first)
    if frames.count == 1 {
        let request = VNRecognizeAnimalsRequest()
        try? VNImageRequestHandler(cgImage: first).perform([request])
        let animal = request.results?.max { $0.boundingBox.width * $0.boundingBox.height < $1.boundingBox.width * $1.boundingBox.height }?.boundingBox
        head = findHead(first)
        if !cut, let lifted = cutOut(first, animal: animal) { frames = [lifted]; cut = true }
    }
    let w = first.width, h = first.height
    guard let context = CGContext(data: nil, width: w * frames.count, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return 1 }
    for (i, frame) in frames.enumerated() { context.draw(frame, in: CGRect(x: i * w, y: 0, width: w, height: h)) }
    guard let sheet = context.makeImage(),
          let file = CGImageDestinationCreateWithURL(URL(fileURLWithPath: out) as CFURL, "public.png" as CFString, 1, nil) else { return 1 }
    CGImageDestinationAddImage(file, sheet, nil)
    guard CGImageDestinationFinalize(file) else { return 1 }
    var info: [String: Any] = ["frames": frames.count, "fps": fps, "cut": cut]
    if let head = head { info["head"] = head.box; info["points"] = head.points }
    if let light = light { info["light"] = light }
    guard let json = try? JSONSerialization.data(withJSONObject: info) else { return 1 }
    FileHandle.standardOutput.write(json)
    return 0
}

let args = CommandLine.arguments
if args.count >= 4, args[1] == "--read-photo" {
    exit(readPhoto(args[2], to: args[3]))
}
if args.count >= 4, args[1] == "--press-link" {
    exit(pressLink(bundleID: args[2], path: args[3], prompt: args.contains("--prompt")))
}
let port = args.count > 1 ? args[1] : "47321"
let hubPID = args.count > 2 ? Int32(args[2]) ?? 0 : 0
let base = "http://127.0.0.1:\(port)"
let zh = (Locale.preferredLanguages.first ?? "").hasPrefix("zh")
func L(_ zhText: String, _ en: String) -> String { zh ? zhText : en }

let ear: CGFloat = 6        // the little outward flare where the island meets the screen edge
let wing: CGFloat = 44      // width added on each side of the notch when compact
let catWing: CGFloat = 56   // the same, with room for a cat next to the count
let rowH: CGFloat = 40
let maxRows = 6
let noticeH: CGFloat = 56
let pinPaneW: CGFloat = 190   // the current-projects pane on the left of the open island
let listPaneW: CGFloat = 400
let spring = Animation.spring(response: 0.38, dampingFraction: 0.78)

let waitColor = Color(hex: "#e8a43a"), unseenColor = Color(hex: "#4cc184"), runColor = Color(hex: "#5b9cf0")

struct Session: Decodable, Equatable {
    let app: String
    let id: String
    let title: String
    let status: String
    let preview: String?
    let projectName: String?
    let projectKey: String?
    let updatedAt: Double
    var key: String { app + ":" + id }
}

/// A "current project" pinned on the board: a folder and the app that opens it.
struct Pin: Decodable, Equatable {
    let folder: String
    let name: String
    let app: String
    var projectKey: String { "folder:" + folder }
}

/// The cat that acts out each status; its pictures are strips of square frames served at /pet/<status>.png.
struct Pet: Decodable, Equatable {
    struct Strip: Decodable, Equatable { let frames: Int; let fps: Double }
    let mode: String
    let rev: Double
    let meows: Int?    // how many calls there are at /pet/meow-<n>.m4a; 0 when the cat is to stay quiet
    let states: [String: Strip]
}

/// The last click macOS refused to finish, because Agent Hub has no Accessibility access.
struct Denied: Decodable, Equatable { let app: String; let at: Double }

struct CatFrames { let images: [CGImage]; let fps: Double }

struct AppMeta: Decodable { let name: String; let letter: String; let color: String }
struct Payload: Decodable { let sessions: [Session]; let apps: [String: AppMeta]; let pinned: [Pin]?; let pet: Pet?; let accessDenied: Denied? }

struct Geo: Equatable {
    var notchW: CGFloat = 0
    var notchH: CGFloat = 32
    var hasNotch = false
}

enum Mode { case hidden, compact, expanded }

final class Hub: ObservableObject {
    @Published var waiting: [Session] = []
    @Published var unseen: [Session] = []
    @Published var running: [Session] = []
    @Published var apps: [String: AppMeta] = [:]
    @Published var icons: [String: NSImage] = [:]
    @Published var banner: Session?
    @Published var denied: Denied?     // set while Accessibility access is missing
    @Published var noticing = false    // the island has popped open to say so
    @Published var hovering = false {
        didSet { if !hovering { focus = nil } }
    }
    @Published var opening: String?    // what was just clicked: a session's key or a project's folder
    var dismissed = false              // folded after a click; stays so until the pointer leaves
    @Published var geo = Geo()
    @Published var pins: [Pin] = []
    @Published var focus: String?      // projectKey of the pinned project hovered on the left; nil = all

    @Published var cats: [String: CatFrames] = [:]   // by status; empty when the cat is off

    private var pet: Pet?
    private var meows: [NSSound] = []
    private var lastMeow = Date.distantPast
    private var known: Set<String>?   // waiting/unseen keys from the last poll; nil until the first one
    private var iconTried: Set<String> = []
    private var misses = 0
    private var polling = false
    private var bannerTimer: Timer?
    private var noticeTimer: Timer?

    var active: [Session] { waiting + unseen + running }
    var shown: [Session] { focus.map { key in active.filter { $0.projectKey == key } } ?? active }
    var listed: [Session] { Array(shown.prefix(maxRows)) }
    var total: Int { active.count }
    func count(_ pin: Pin) -> Int { active.filter { $0.projectKey == pin.projectKey }.count }
    func waits(_ pin: Pin) -> Bool { waiting.contains { $0.projectKey == pin.projectKey } }

    var mode: Mode {
        // With pinned projects the island stays reachable even when nothing is running.
        if total == 0 && pins.isEmpty && !noticing { return .hidden }
        return hovering || noticing || banner != nil ? .expanded : .compact
    }

    var size: CGSize {
        let compactW = geo.notchW + 2 * (cats.isEmpty ? wing : catWing) + 2 * ear
        switch mode {
        case .hidden: return CGSize(width: geo.notchW + 2 * ear, height: geo.notchH)
        case .compact: return CGSize(width: compactW, height: geo.notchH)
        case .expanded:
            guard hovering else { return CGSize(width: max(compactW, 400), height: geo.notchH + 56 + 12) }
            let listRows = max(listed.count, 1)
            let pinRows = pins.isEmpty ? 0 : min(pins.count + 1, maxRows) // + "All"
            let content = CGFloat(max(listRows, pinRows)) * (rowH + 2) + 30 + 12 + (denied == nil ? 0 : noticeH + 2)
            let width = pins.isEmpty ? max(compactW, listPaneW) : max(compactW, pinPaneW + listPaneW + 2 * ear + 16)
            return CGSize(width: width, height: geo.notchH + content)
        }
    }

    func start() {
        poll()
        Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { [weak self] _ in self?.poll() }
    }

    func poll() {
        if hubPID > 0 && kill(hubPID, 0) != 0 { NSApp.terminate(nil) }
        guard !polling else { return }  // a busy hub answers slowly; don't pile more requests on it
        polling = true
        let url = URL(string: "\(base)/api/sessions?lang=\(zh ? "zh" : "en")")!
        URLSession.shared.dataTask(with: url) { data, _, _ in
            DispatchQueue.main.async { self.polling = false; self.update(data) }
        }.resume()
    }

    private func update(_ data: Data?) {
        guard let data = data, let p = try? JSONDecoder().decode(Payload.self, from: data) else {
            misses += 1
            // With a hub PID, poll() notices when the hub quits, so failed requests only mean it's busy.
            if hubPID <= 0 && misses >= 10 { NSApp.terminate(nil) }
            return
        }
        misses = 0
        let recent = p.sessions.sorted { $0.updatedAt > $1.updatedAt }
        let w = recent.filter { $0.status == "waiting" }
        let u = recent.filter { $0.status == "unseen" }
        let r = recent.filter { $0.status == "running" }
        apps = p.apps
        for app in p.apps.keys where !iconTried.contains(app) { loadIcon(app) }
        if p.pet != pet { loadCats(p.pet) }
        let newPins = p.pinned ?? []
        if newPins != pins { withAnimation(spring) { pins = newPins } }
        if let f = focus, !pins.contains(where: { $0.projectKey == f }) { focus = nil }

        // Pop the island open for anything that newly needs you.
        let now = Set((w + u).map { $0.key + ":" + $0.status })
        if let known = known, let fresh = (w + u).first(where: { !known.contains($0.key + ":" + $0.status) }) {
            showBanner(fresh)
        }
        // This process is the same binary the hub presses links with, so it can tell when access comes back.
        let refused = p.accessDenied.flatMap { AXIsProcessTrusted() ? nil : $0 }
        if refused != denied {
            let fresh = known != nil && refused != nil
            withAnimation(spring) { denied = refused; noticing = fresh }
            noticeTimer?.invalidate()
            if fresh {
                noticeTimer = Timer.scheduledTimer(withTimeInterval: 12, repeats: false) { [weak self] _ in
                    withAnimation(spring) { self?.noticing = false }
                }
            }
        }
        known = now
        if let b = banner, !(w + u).contains(where: { $0.key == b.key }) { banner = nil }
        withAnimation(spring) { waiting = w; unseen = u; running = r }
    }

    private func showBanner(_ s: Session) {
        withAnimation(spring) { banner = s }
        if s.status == "waiting" { meow() }
        bannerTimer?.invalidate()
        bannerTimer = Timer.scheduledTimer(withTimeInterval: 6, repeats: false) { [weak self] _ in
            withAnimation(spring) { self?.banner = nil }
        }
    }

    private func loadIcon(_ app: String) {
        iconTried.insert(app)
        URLSession.shared.dataTask(with: URL(string: "\(base)/icon/\(app).png")!) { data, resp, _ in
            guard (resp as? HTTPURLResponse)?.statusCode == 200, let data = data, let img = NSImage(data: data) else { return }
            DispatchQueue.main.async { self.icons[app] = img }
        }.resume()
    }

    /// One of the cat's calls, picked at random. An agent that keeps asking doesn't get to set it off each time.
    private func meow() {
        guard let call = meows.randomElement(), Date().timeIntervalSince(lastMeow) > 8 else { return }
        lastMeow = Date()
        call.play()
    }

    private func loadMeows(_ count: Int) {
        meows = []
        for n in 0..<max(count, 0) {
            URLSession.shared.dataTask(with: URL(string: "\(base)/pet/meow-\(n + 1).m4a")!) { data, resp, _ in
                guard (resp as? HTTPURLResponse)?.statusCode == 200, let data = data, let call = NSSound(data: data) else { return }
                DispatchQueue.main.async { if self.pet?.meows == count { self.meows.append(call) } }
            }.resume()
        }
    }

    /// Swap cats only once every strip has arrived, so a change never shows half of each.
    private func loadCats(_ wanted: Pet?) {
        pet = wanted
        loadMeows(wanted?.meows ?? 0)
        guard let wanted = wanted, wanted.mode != "off" else {
            withAnimation(spring) { cats = [:] }
            return
        }
        var loaded: [String: CatFrames] = [:]
        let group = DispatchGroup()
        for (status, strip) in wanted.states {
            group.enter()
            URLSession.shared.dataTask(with: URL(string: "\(base)/pet/\(status).png")!) { data, _, _ in
                DispatchQueue.main.async {
                    defer { group.leave() }
                    guard strip.frames > 0, let data = data, let source = CGImageSourceCreateWithData(data as CFData, nil),
                          let sheet = CGImageSourceCreateImageAtIndex(source, 0, nil), sheet.width == sheet.height * strip.frames else { return }
                    let side = sheet.height
                    let images = (0..<strip.frames).compactMap { sheet.cropping(to: CGRect(x: $0 * side, y: 0, width: side, height: side)) }
                    loaded[status] = CatFrames(images: images, fps: strip.fps)
                }
            }.resume()
        }
        group.notify(queue: .main) {
            guard self.pet == wanted else { return }
            if loaded.count == wanted.states.count { withAnimation(spring) { self.cats = loaded } }
            else { self.pet = nil }  // try again on the next poll
        }
    }

    func open(_ s: Session) {
        send("/api/open", ["app": s.app, "id": s.id], clicked: s.key)
    }

    func enter(_ pin: Pin) {
        send("/api/enter", ["folder": pin.folder], clicked: pin.folder)
    }

    /// Ask the hub to open something. The clicked row shows a spinner until the hub answers, then the island
    /// folds: the app itself can take seconds to switch, and an island that just sat there looked stuck.
    private func send(_ path: String, _ body: [String: String], clicked: String) {
        guard opening == nil else { return }
        opening = clicked
        var req = URLRequest(url: URL(string: base + path)!, timeoutInterval: 10)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            DispatchQueue.main.async {
                self.opening = nil
                if (resp as? HTTPURLResponse)?.statusCode == 200 {
                    self.dismissed = true
                    withAnimation(spring) { self.banner = nil; self.hovering = false }
                } else {
                    NSSound.beep()
                }
                self.poll()
                // A refused press is known only a moment after the hub has answered.
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self.poll() }
            }
        }.resume()
    }

    func openAccessSettings() {
        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!)
        dismissed = true
        withAnimation(spring) { noticing = false; hovering = false }
    }

    func openBoard() {
        if args.count > 3 {
            NSWorkspace.shared.open(URL(fileURLWithPath: args[3]))
        } else {
            NSWorkspace.shared.open(URL(string: base + "/")!)
        }
    }
}

// ---------------------------------------------------------------- views

extension Color {
    init(hex: String) {
        let v = UInt32(hex.dropFirst(), radix: 16) ?? 0
        self.init(red: Double(v >> 16 & 0xff) / 255, green: Double(v >> 8 & 0xff) / 255, blue: Double(v & 0xff) / 255)
    }
}

/// Flat top that flares into the screen edge, rounded bottom corners.
struct IslandShape: Shape {
    var radius: CGFloat
    var animatableData: CGFloat {
        get { radius }
        set { radius = newValue }
    }

    func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.minX, y: r.minY))
        p.addQuadCurve(to: CGPoint(x: r.minX + ear, y: r.minY + ear), control: CGPoint(x: r.minX + ear, y: r.minY))
        p.addLine(to: CGPoint(x: r.minX + ear, y: r.maxY - radius))
        p.addQuadCurve(to: CGPoint(x: r.minX + ear + radius, y: r.maxY), control: CGPoint(x: r.minX + ear, y: r.maxY))
        p.addLine(to: CGPoint(x: r.maxX - ear - radius, y: r.maxY))
        p.addQuadCurve(to: CGPoint(x: r.maxX - ear, y: r.maxY - radius), control: CGPoint(x: r.maxX - ear, y: r.maxY))
        p.addLine(to: CGPoint(x: r.maxX - ear, y: r.minY + ear))
        p.addQuadCurve(to: CGPoint(x: r.maxX, y: r.minY), control: CGPoint(x: r.maxX - ear, y: r.minY))
        p.closeSubpath()
        return p
    }
}

struct AppIcon: View {
    let app: String
    @ObservedObject var hub: Hub
    var size: CGFloat

    var body: some View {
        if let img = hub.icons[app] {
            Image(nsImage: img).resizable().interpolation(.high).frame(width: size, height: size)
        } else {
            let meta = hub.apps[app]
            RoundedRectangle(cornerRadius: size * 0.25)
                .fill(Color(hex: meta?.color ?? "#555555"))
                .overlay(Text(meta?.letter ?? "?").font(.system(size: size * 0.5, weight: .bold)).foregroundColor(.white))
                .frame(width: size, height: size)
        }
    }
}

/// A dot that breathes, for "this one is waiting on you".
struct Pulse: View {
    var color: Color
    var body: some View {
        TimelineView(.animation) { t in
            let phase = (sin(t.date.timeIntervalSinceReferenceDate * 3.2) + 1) / 2
            ZStack {
                Circle().fill(color.opacity(0.35 * (1 - phase))).frame(width: 7 + 7 * phase, height: 7 + 7 * phase)
                Circle().fill(color).frame(width: 7, height: 7)
            }
            .frame(width: 14, height: 14)
        }
    }
}

struct Spinner: View {
    var body: some View {
        TimelineView(.animation) { t in
            Circle()
                .trim(from: 0, to: 0.7)
                .stroke(runColor, style: StrokeStyle(lineWidth: 2, lineCap: .round))
                .frame(width: 11, height: 11)
                .rotationEffect(.degrees(t.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1) * 360))
        }
        .frame(width: 14, height: 14)
    }
}

struct Cat: View {
    let frames: CatFrames
    var size: CGFloat = 24   // the drawings are 24 pixels, so multiples of 12 stay sharp

    var body: some View {
        let still = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion || frames.images.count < 2
        TimelineView(.animation(minimumInterval: 1 / frames.fps, paused: still)) { t in
            let i = still ? 0 : Int(t.date.timeIntervalSinceReferenceDate * frames.fps) % frames.images.count
            Image(decorative: frames.images[i], scale: 1).resizable()
                .interpolation(frames.images[i].width <= 32 ? .none : .high)
        }
        .frame(width: size, height: size)
    }
}

func statusText(_ s: String) -> String {
    switch s {
    case "waiting": return L("需要你处理", "Needs you")
    case "unseen": return L("刚完成", "Just finished")
    default: return L("运行中", "Running")
    }
}

func statusColor(_ s: String) -> Color {
    s == "waiting" ? waitColor : s == "unseen" ? unseenColor : runColor
}

/// A whole row as a button. Unlike a tap gesture, it still counts when the pointer slides a little during the click.
struct RowButton: ButtonStyle {
    var fill: Double
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .background(RoundedRectangle(cornerRadius: 10).fill(Color.white.opacity(configuration.isPressed ? 0.24 : fill)))
            .contentShape(Rectangle())
    }
}

struct Row: View {
    let s: Session
    @ObservedObject var hub: Hub
    var big = false
    @State private var hover = false

    /// The icon already says which app it is, so only the project is spelled out.
    var subtitle: String {
        if big, s.status == "waiting", let pv = s.preview, !pv.isEmpty { return pv }
        return s.projectName ?? ""
    }

    var body: some View {
        Button { hub.open(s) } label: { label }
            .buttonStyle(RowButton(fill: hover ? 0.12 : 0))
            .onHover { hover = $0 }
    }

    var label: some View {
        HStack(spacing: 10) {
            AppIcon(app: s.app, hub: hub, size: big ? 30 : 22)
            VStack(alignment: .leading, spacing: 2) {
                Text(s.title.isEmpty ? L("（无标题）", "(untitled)") : s.title)
                    .font(.system(size: 13, weight: .semibold)).foregroundColor(.white).lineLimit(1)
                if !subtitle.isEmpty {
                    Text(subtitle.replacingOccurrences(of: "\n", with: " "))
                        .font(.system(size: 11)).foregroundColor(.white.opacity(0.55)).lineLimit(1)
                }
            }
            Spacer(minLength: 6)
            if let cat = hub.cats[s.status] { Cat(frames: cat, size: big ? 36 : 24) }
            if hub.opening == s.key { Spinner() }
            else { Text(statusText(s.status)).font(.system(size: 11, weight: .medium)).foregroundColor(statusColor(s.status)) }
        }
        .padding(.horizontal, 10)
        .frame(height: big ? 56 : rowH)
    }
}

struct PinRow: View {
    let pin: Pin?          // nil = the "All" row
    @ObservedObject var hub: Hub
    @State private var hover = false

    var selected: Bool { hub.focus == pin?.projectKey }

    var body: some View {
        Button { if let pin = pin { hub.enter(pin) } } label: { label }
            .buttonStyle(RowButton(fill: selected ? 0.14 : hover ? 0.08 : 0))
            .onHover { inside in
                hover = inside
                if inside { withAnimation(.easeOut(duration: 0.15)) { hub.focus = pin?.projectKey } }
            }
            .help(pin.map { L("进入 \($0.name)", "Open \($0.name)") } ?? "")
    }

    var label: some View {
        let n = pin.map { hub.count($0) } ?? hub.total
        return HStack(spacing: 8) {
            if let pin = pin {
                AppIcon(app: pin.app, hub: hub, size: 18)
                Text(pin.name).font(.system(size: 13, weight: .semibold)).foregroundColor(.white).lineLimit(1)
            } else {
                Image(systemName: "square.stack").font(.system(size: 13)).foregroundColor(.white.opacity(0.7)).frame(width: 18)
                Text(L("全部", "All")).font(.system(size: 13, weight: .semibold)).foregroundColor(.white.opacity(0.85))
            }
            Spacer(minLength: 4)
            if let pin = pin, hub.opening == pin.folder {
                Spinner()
            } else if n > 0 {
                HStack(spacing: 4) {
                    if let pin = pin, hub.waits(pin) { Circle().fill(waitColor).frame(width: 6, height: 6) }
                    Text("\(n)").font(.system(size: 11, weight: .semibold).monospacedDigit()).foregroundColor(.white.opacity(0.6))
                }
            }
        }
        .padding(.horizontal, 10)
        .frame(height: rowH)
    }
}

/// Why a click only brought the app forward, and the way to fix it.
struct AccessNotice: View {
    @ObservedObject var hub: Hub

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 17)).foregroundColor(waitColor).frame(width: 22)
            VStack(alignment: .leading, spacing: 2) {
                Text(L("需要辅助功能权限才能跳转", "Needs Accessibility access"))
                    .font(.system(size: 13, weight: .semibold)).foregroundColor(.white).lineLimit(1)
                Text(L("如果已经开启，请删掉 Agent Hub 再重新添加", "Already on? Remove it and add it again"))
                    .font(.system(size: 11)).foregroundColor(.white.opacity(0.55)).lineLimit(1)
            }
            Spacer(minLength: 6)
            Button { hub.openAccessSettings() } label: {
                Text(L("打开设置", "Settings")).font(.system(size: 11, weight: .semibold)).foregroundColor(.white)
                    .padding(.horizontal, 10).frame(height: 26)
            }
            .buttonStyle(RowButton(fill: 0.16))
            .fixedSize()
        }
        .padding(.horizontal, 10)
        .frame(height: noticeH)
    }
}

struct IslandView: View {
    @ObservedObject var hub: Hub

    var lead: Session? { (hub.waiting + hub.unseen + hub.running).first }

    var leftWing: some View {
        Group {
            if let s = lead { AppIcon(app: s.app, hub: hub, size: 18) }
        }
        .frame(width: 22, alignment: .leading)
    }

    var rightWing: some View {
        HStack(spacing: 3) {
            if let cat = hub.cats[lead?.status ?? "idle"] {
                Cat(frames: cat)
                if !hub.waiting.isEmpty { Text("\(hub.waiting.count)").foregroundColor(waitColor) }
                else if !hub.unseen.isEmpty { Text("\(hub.unseen.count)").foregroundColor(unseenColor) }
            } else if hub.total == 0 {
                // Only pinned projects: a quiet marker that the island opens to them.
                Image(systemName: "folder").font(.system(size: 12)).foregroundColor(.white.opacity(0.45))
            } else if !hub.waiting.isEmpty {
                Pulse(color: waitColor)
                Text("\(hub.waiting.count)").foregroundColor(waitColor)
            } else if !hub.unseen.isEmpty {
                Circle().fill(unseenColor).frame(width: 7, height: 7).frame(width: 14)
                Text("\(hub.unseen.count)").foregroundColor(unseenColor)
            } else {
                Spinner()
            }
        }
        .font(.system(size: 13, weight: .semibold).monospacedDigit())
        .frame(width: hub.cats.isEmpty ? 30 : 46, alignment: .trailing)
    }

    var footer: some View {
        let more = hub.shown.count - hub.listed.count
        let counts = [
            hub.waiting.isEmpty ? nil : "\(hub.waiting.count) \(L("需要你", "need you"))",
            hub.unseen.isEmpty ? nil : "\(hub.unseen.count) \(L("刚完成", "finished"))",
            hub.running.isEmpty ? nil : "\(hub.running.count) \(L("运行中", "running"))",
        ].compactMap { $0 }.joined(separator: " · ")
        return HStack {
            Text(more > 0 ? counts + L("（另有 \(more) 个）", " (+\(more) more)") : counts)
                .font(.system(size: 11)).foregroundColor(.white.opacity(0.45)).lineLimit(1)
            Spacer()
            Button { hub.openBoard() } label: {
                Text(L("打开 Agent Hub", "Open Agent Hub"))
                    .font(.system(size: 11, weight: .medium)).foregroundColor(.white.opacity(0.8))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 10)
        .frame(height: 30)
    }

    var body: some View {
        let g = hub.geo, mode = hub.mode, size = hub.size
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                if mode != .hidden { leftWing.transition(.opacity) }
                Spacer(minLength: g.notchW)
                if mode != .hidden { rightWing.transition(.opacity) }
            }
            .padding(.horizontal, ear + 10)
            .frame(height: g.notchH)

            if mode == .expanded {
                VStack(spacing: 2) {
                    if hub.denied != nil, hub.hovering || hub.noticing { AccessNotice(hub: hub) }
                    if hub.hovering {
                        HStack(alignment: .top, spacing: 8) {
                            if !hub.pins.isEmpty {
                                VStack(spacing: 2) {
                                    PinRow(pin: nil, hub: hub)
                                    ForEach(hub.pins.prefix(maxRows - 1), id: \.folder) { PinRow(pin: $0, hub: hub) }
                                }
                                .frame(width: pinPaneW)
                                Rectangle().fill(Color.white.opacity(0.1)).frame(width: 1).padding(.vertical, 4)
                            }
                            VStack(spacing: 2) {
                                if hub.listed.isEmpty {
                                    Text(hub.focus == nil ? L("没有进行中的对话", "Nothing running")
                                                          : L("这个项目没有进行中的对话，点左边进入", "Nothing running here. Click it to open"))
                                        .font(.system(size: 12)).foregroundColor(.white.opacity(0.5))
                                        .frame(maxWidth: .infinity, minHeight: rowH)
                                }
                                ForEach(hub.listed, id: \.key) { Row(s: $0, hub: hub) }
                            }
                            .frame(maxWidth: .infinity)
                        }
                        footer
                    } else if !hub.noticing, let b = hub.banner {
                        Row(s: b, hub: hub, big: true)
                    }
                }
                .padding(.horizontal, ear + 8)
                .padding(.top, 4)
                .padding(.bottom, 8)
                .transition(.opacity.combined(with: .scale(scale: 0.96, anchor: .top)))
            }
            Spacer(minLength: 0)
        }
        .frame(width: size.width, height: size.height)
        .background(Color.black)
        .clipShape(IslandShape(radius: mode == .expanded ? 20 : 10))
        .opacity(mode == .hidden ? 0 : 1)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .environment(\.colorScheme, .dark)
    }
}

// ---------------------------------------------------------------- window

final class Panel: NSPanel {
    override var canBecomeKey: Bool { false }
    // Borderless windows are normally pushed below the menu bar; the island lives in it.
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect { frameRect }
}

final class ClickThroughHost<V: View>: NSHostingView<V> {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    let hub = Hub()
    var panel: Panel!
    var top: CGFloat = 0
    var centerX: CGFloat = 0

    func applicationDidFinishLaunching(_ note: Notification) {
        panel = Panel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.level = NSWindow.Level(rawValue: NSWindow.Level.mainMenu.rawValue + 3)
        panel.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
        panel.ignoresMouseEvents = true
        panel.contentView = ClickThroughHost(rootView: IslandView(hub: hub))
        place()
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
            self?.place()
        }
        panel.orderFrontRegardless()
        // The window is larger than the island, so let clicks through except over the island itself.
        Timer.scheduledTimer(withTimeInterval: 1.0 / 30, repeats: true) { [weak self] _ in self?.track() }
        hub.start()
    }

    /// Sit on the notched screen if there is one, otherwise the menu-bar screen.
    func place() {
        guard let screen = NSScreen.screens.first(where: { $0.safeAreaInsets.top > 0 }) ?? NSScreen.screens.first else { return }
        let f = screen.frame
        var geo = Geo(notchW: 0, notchH: max(f.maxY - screen.visibleFrame.maxY, NSStatusBar.system.thickness), hasNotch: false)
        centerX = f.midX
        if screen.safeAreaInsets.top > 0, let l = screen.auxiliaryTopLeftArea, let r = screen.auxiliaryTopRightArea {
            geo = Geo(notchW: f.width - l.width - r.width, notchH: screen.safeAreaInsets.top, hasNotch: true)
            centerX = f.minX + l.width + geo.notchW / 2
        }
        hub.geo = geo
        top = f.maxY
        let w: CGFloat = pinPaneW + listPaneW + 80, h = geo.notchH + CGFloat(maxRows) * (rowH + 2) + 60 + noticeH + 2
        panel.setFrame(NSRect(x: centerX - w / 2, y: f.maxY - h, width: w, height: h), display: true)
    }

    func track() {
        let s = hub.size
        let rect = NSRect(x: centerX - s.width / 2, y: top - s.height, width: s.width, height: s.height + 1)
        let inside = hub.mode != .hidden && rect.contains(NSEvent.mouseLocation)
        if !inside { hub.dismissed = false }
        if panel.ignoresMouseEvents == inside { panel.ignoresMouseEvents = !inside }
        let open = inside && !hub.dismissed
        if open != hub.hovering {
            withAnimation(spring) { hub.hovering = open }
        }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
