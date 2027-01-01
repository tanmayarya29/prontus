import AppKit
import CoreGraphics
import Foundation
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers

enum CaptureError: Error, CustomStringConvertible {
    case usage(String)
    case unsupported
    case notFound(String)
    case encodeFailed

    var description: String {
        switch self {
        case .usage(let msg): return msg
        case .unsupported: return "ScreenCaptureKit screenshot API requires macOS 14.0 or newer"
        case .notFound(let msg): return msg
        case .encodeFailed: return "Failed to encode captured image"
        }
    }
}

struct Options {
    var mode: String = ""
    var targetID: UInt32 = 0
    var outPath: String = ""
    var format: String = "png"
    var maxWidth: Int = 0
    var quality: Double = 0.78
}

func parseArgs(_ args: [String]) throws -> Options {
    var opts = Options()
    var i = 1
    while i < args.count {
        let arg = args[i]
        switch arg {
        case "--list":
            opts.mode = "list"
            i += 1
        case "--window", "--display":
            guard i + 1 < args.count, let id = UInt32(args[i + 1]) else {
                throw CaptureError.usage("Missing or invalid numeric id for \(arg)")
            }
            opts.mode = arg == "--window" ? "window" : "display"
            opts.targetID = id
            i += 2
        case "--out":
            guard i + 1 < args.count else {
                throw CaptureError.usage("Missing path for --out")
            }
            opts.outPath = args[i + 1]
            i += 2
        case "--format":
            guard i + 1 < args.count else {
                throw CaptureError.usage("Missing value for --format (png or jpeg)")
            }
            let fmt = args[i + 1].lowercased()
            opts.format = (fmt == "jpg") ? "jpeg" : fmt
            if opts.format != "png" && opts.format != "jpeg" {
                throw CaptureError.usage("Unsupported format: \(fmt)")
            }
            i += 2
        case "--max-width":
            guard i + 1 < args.count, let mw = Int(args[i + 1]), mw >= 0 else {
                throw CaptureError.usage("Invalid value for --max-width")
            }
            opts.maxWidth = mw
            i += 2
        case "--quality":
            guard i + 1 < args.count, let q = Double(args[i + 1]), q > 0, q <= 1 else {
                throw CaptureError.usage("Invalid value for --quality (0 < q <= 1)")
            }
            opts.quality = q
            i += 2
        case "--help", "-h":
            print("Usage: prontus-capture (--window <id> | --display <id>) --out <path> [--format png|jpeg] [--max-width <px>] [--quality <0..1>] | --list")
            exit(0)
        default:
            throw CaptureError.usage("Unknown argument: \(arg)")
        }
    }
    if opts.mode.isEmpty {
        throw CaptureError.usage("Specify --window <id>, --display <id>, or --list")
    }
    if opts.mode != "list" && opts.outPath.isEmpty {
        throw CaptureError.usage("Specify --out <path>")
    }
    return opts
}

func scaledSize(width: Double, height: Double, maxWidth: Int) -> (Int, Int) {
    let w = max(1.0, width)
    let h = max(1.0, height)
    if maxWidth <= 0 || w <= Double(maxWidth) {
        return (max(1, Int(w.rounded())), max(1, Int(h.rounded())))
    }
    let ratio = Double(maxWidth) / w
    return (maxWidth, max(1, Int((h * ratio).rounded())))
}

func writeImage(_ image: CGImage, to path: String, format: String, quality: Double) throws {
    let uti = (format == "jpeg") ? UTType.jpeg.identifier : UTType.png.identifier
    let url = URL(fileURLWithPath: path)
    guard let dest = CGImageDestinationCreateWithURL(url as CFURL, uti as CFString, 1, nil) else {
        throw CaptureError.encodeFailed
    }
    var props: [CFString: Any] = [:]
    if format == "jpeg" {
        props[kCGImageDestinationLossyCompressionQuality] = quality
    }
    CGImageDestinationAddImage(dest, image, props as CFDictionary)
    if !CGImageDestinationFinalize(dest) {
        throw CaptureError.encodeFailed
    }
}

@available(macOS 14.0, *)
func runCapture(_ opts: Options) async throws {
    let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
    if opts.mode == "list" {
        let windows = content.windows
            .filter { $0.windowLayer == 0 && $0.frame.width > 1 && $0.frame.height > 1 }
            .map { w -> [String: Any] in
                [
                    "id": w.windowID,
                    "pid": w.owningApplication?.processID ?? 0,
                    "layer": w.windowLayer,
                    "x": Int(w.frame.origin.x.rounded()),
                    "y": Int(w.frame.origin.y.rounded()),
                    "width": Int(w.frame.width.rounded()),
                    "height": Int(w.frame.height.rounded()),
                ]
            }
        let displays = content.displays.map { d -> [String: Any] in
            [
                "id": d.displayID,
                "x": Int(d.frame.origin.x.rounded()),
                "y": Int(d.frame.origin.y.rounded()),
                "width": d.width,
                "height": d.height,
            ]
        }
        let payload: [String: Any] = ["windows": windows, "displays": displays]
        let data = try JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data("\n".utf8))
        return
    }

    let filter: SCContentFilter
    let config = SCStreamConfiguration()
    config.showsCursor = false
    config.capturesAudio = false

    if opts.mode == "window" {
        guard let window = content.windows.first(where: { $0.windowID == opts.targetID }) else {
            throw CaptureError.notFound("Window \(opts.targetID) not found")
        }
        filter = SCContentFilter(desktopIndependentWindow: window)
        config.ignoreShadowsSingleWindow = true
        let (w, h) = scaledSize(width: window.frame.width, height: window.frame.height, maxWidth: opts.maxWidth)
        config.width = w
        config.height = h
    } else {
        guard let display = content.displays.first(where: { $0.displayID == opts.targetID }) else {
            throw CaptureError.notFound("Display \(opts.targetID) not found")
        }
        filter = SCContentFilter(display: display, excludingWindows: [])
        let (w, h) = scaledSize(width: Double(display.width), height: Double(display.height), maxWidth: opts.maxWidth)
        config.width = w
        config.height = h
    }

    let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
    try writeImage(image, to: opts.outPath, format: opts.format, quality: opts.quality)
}

final class ExitBox: @unchecked Sendable {
    var code: Int32 = 0
}

do {
    let opts = try parseArgs(CommandLine.arguments)
    guard #available(macOS 14.0, *) else {
        throw CaptureError.unsupported
    }
    let sem = DispatchSemaphore(value: 0)
    let box = ExitBox()
    Task {
        do {
            try await runCapture(opts)
        } catch {
            let msg = "prontus-capture: \(error)\n"
            FileHandle.standardError.write(Data(msg.utf8))
            box.code = 1
        }
        sem.signal()
    }
    sem.wait()
    exit(box.code)
} catch {
    let msg = "prontus-capture: \(error)\n"
    FileHandle.standardError.write(Data(msg.utf8))
    exit(2)
}
