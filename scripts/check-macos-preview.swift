// Run with swift scripts/check-macos-preview.swift "build/Personal OS Preview.app".
// Verifies the signed preview's native bootstrap with a disposable, empty database.
import AppKit
import Foundation

struct CheckError: LocalizedError {
    let errorDescription: String?
    init(_ description: String) { errorDescription = description }
}

func wait(_ seconds: TimeInterval, until test: () -> Bool) -> Bool {
    let limit = Date().addingTimeInterval(seconds)
    while !test() && Date() < limit { RunLoop.current.run(until: Date().addingTimeInterval(0.1)) }
    return test()
}

func check(_ bundle: URL, _ directory: URL) throws {
    let fm = FileManager.default
    let config = NSWorkspace.OpenConfiguration()
    config.createsNewApplicationInstance = true
    config.activates = false
    config.environment = ["PERSONAL_OS_DATA_DIR": directory.path, "PERSONAL_OS_DISABLE_AUTOMATION": "1"]
    let log = directory.appendingPathComponent("desktop.log")
    let skip = (try? Data(contentsOf: log).count) ?? 0
    var launched: NSRunningApplication?
    var failure: Error?
    NSWorkspace.shared.openApplication(at: bundle, configuration: config) { app, error in
        launched = app
        failure = error
    }
    guard wait(15, until: { launched != nil || failure != nil }), let app = launched,
          app.bundleIdentifier == "app.personal-os.desktop.preview",
          app.bundleURL?.resolvingSymlinksInPath().path == bundle.path else {
        throw CheckError(failure?.localizedDescription ?? "未启动指定的独立预览")
    }
    defer { if !app.isTerminated { _ = app.terminate() } }
    func content() -> String {
        guard let bytes = try? Data(contentsOf: log) else { return "" }
        return String(decoding: bytes.dropFirst(skip), as: UTF8.self)
    }
    guard wait(32, until: { content().contains("GET /api/partners/qing HTTP/1.1\" 200") || app.isTerminated }),
          content().contains("GET /api/state HTTP/1.1\" 200"),
          !content().contains("\" 500 "), !app.isTerminated,
          fm.fileExists(atPath: directory.appendingPathComponent("personal-os.sqlite3").path) else {
        throw CheckError("WebKit 未载入工作台\n" + String(content().suffix(1000)))
    }
    let files = try fm.contentsOfDirectory(atPath: directory.path).filter { $0.hasPrefix("ready-") }
    guard files.count == 1 else { throw CheckError("就绪回执数量异常") }
    let path = directory.appendingPathComponent(files[0])
    let port = try String(contentsOf: path, encoding: .ascii)
    guard let number = Int(port), (1...65535).contains(number),
          let url = URL(string: "http://127.0.0.1:\(number)/api/state") else { throw CheckError("就绪回执无效") }
    let http = URLSession(configuration: .ephemeral)
    var denied = false
    http.dataTask(with: url) { _, response, _ in
        let status = (response as? HTTPURLResponse)?.statusCode
        DispatchQueue.main.async { denied = status == 403 }
    }.resume()
    guard wait(4, until: { denied }) else { throw CheckError("外部浏览器未被拒绝") }
    http.invalidateAndCancel()
    guard app.terminate(), wait(12, until: { app.isTerminated && !fm.fileExists(atPath: path.path) }) else {
        throw CheckError("预览应用或本地服务未按时退出")
    }
    print("PASS · WKWebView 内部访问 200 · 外部访问 403 · 临时工作区 · 正常退出")
}

func main() throws {
    guard CommandLine.arguments.count == 2 else { throw CheckError("请指定预览包") }
    let bundle = URL(fileURLWithPath: CommandLine.arguments[1]).resolvingSymlinksInPath()
    guard let info = Bundle(url: bundle)?.infoDictionary,
          info["CFBundleIdentifier"] as? String == "app.personal-os.desktop.preview",
          info["PersonalOSPreview"] as? Bool == true, info["PersonalOSLegacyDataPath"] == nil else {
        throw CheckError("只可检查独立预览包")
    }
    let folder = URL(fileURLWithPath: "/private/tmp").appendingPathComponent("pos-check-" + UUID().uuidString)
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false,
                                            attributes: [.posixPermissions: 0o700])
    defer { try? FileManager.default.removeItem(at: folder) }
    try check(bundle, folder)
    try check(bundle, folder)
}

do { try main() } catch {
    FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
    exit(1)
}
