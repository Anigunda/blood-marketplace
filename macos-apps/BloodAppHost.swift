import Cocoa
import WebKit
import Security
import Darwin

final class AppDelegate: NSObject, NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate, WKDownloadDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var childProcess: Process?
    private var pendingDownloads: [ObjectIdentifier: URL] = [:]

    private let appKind: String = {
        let info = Bundle.main.infoDictionary
        return (info?["BloodAppKind"] as? String) ?? "bloodflow"
    }()

    private var appDisplayName: String {
        appKind == "bloodsheet" ? "BloodSheet" : "BloodFlow"
    }

    private var preferredPort: UInt16 {
        appKind == "bloodsheet" ? 5679 : 5678
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        setupMainMenu()
        setupWindow()
        launchBackendAndLoad()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let proc = childProcess, proc.isRunning {
            proc.terminate()
            let deadline = Date().addingTimeInterval(1.0)
            while proc.isRunning && Date() < deadline {
                usleep(20_000)
            }
            if proc.isRunning {
                kill(proc.processIdentifier, SIGKILL)
            }
        }
    }

    private func setupMainMenu() {
        let mainMenu = NSMenu()

        // App menu
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About \(appDisplayName)", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Quit \(appDisplayName)", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        mainMenu.addItem(appItem)

        // Edit menu (essential for Cmd+C / Cmd+V / Cmd+X / Cmd+A / Cmd+Z inside WKWebView)
        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu
        mainMenu.addItem(editItem)

        // View menu
        let viewItem = NSMenuItem()
        let viewMenu = NSMenu(title: "View")
        viewMenu.addItem(withTitle: "Reload", action: #selector(reloadWebView), keyEquivalent: "r")
        viewMenu.addItem(withTitle: "Open Data Folder", action: #selector(openDataFolder), keyEquivalent: "D")
        viewMenu.addItem(.separator())
        viewMenu.addItem(withTitle: "Toggle Full Screen", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
        viewItem.submenu = viewMenu
        mainMenu.addItem(viewItem)

        NSApp.mainMenu = mainMenu
    }

    private func setupWindow() {
        let frame = NSRect(x: 0, y: 0, width: 1380, height: 860)
        window = NSWindow(
            contentRect: frame,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = appDisplayName
        window.minSize = NSSize(width: 960, height: 620)
        window.backgroundColor = NSColor(calibratedRed: 0.05, green: 0.05, blue: 0.06, alpha: 1.0)
        window.center()

        let cfg = WKWebViewConfiguration()
        cfg.preferences.setValue(true, forKey: "developerExtrasEnabled")
        webView = WKWebView(frame: frame, configuration: cfg)
        webView.uiDelegate = self
        webView.navigationDelegate = self
        webView.autoresizingMask = [.width, .height]
        webView.setValue(false, forKey: "drawsBackground")

        window.contentView = webView
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func reloadWebView() {
        webView.reload()
    }

    @objc private func openDataFolder() {
        NSWorkspace.shared.open(dataDirectoryURL())
    }

    private func dataDirectoryURL() -> URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
        let dir = base.appendingPathComponent(appDisplayName, isDirectory: true)
        let dataDir = dir.appendingPathComponent("data", isDirectory: true)
        try? FileManager.default.createDirectory(at: dataDir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        return dataDir
    }

    private func randomHexToken(bytes count: Int = 16) -> String {
        var buf = [UInt8](repeating: 0, count: count)
        _ = SecRandomCopyBytes(kSecRandomDefault, count, &buf)
        return buf.map { String(format: "%02x", $0) }.joined()
    }

    private func findAvailablePort(preferred: UInt16) -> UInt16 {
        if canBind(port: preferred) { return preferred }
        for candidate in (preferred + 1)...(preferred + 40) {
            if canBind(port: candidate) { return candidate }
        }
        return 0
    }

    private func canBind(port: UInt16) -> Bool {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        if fd < 0 { return false }
        defer { close(fd) }
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = port.bigEndian
        addr.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))
        let res = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        return res == 0
    }

    private func launchBackendAndLoad() {
        guard let resDir = Bundle.main.resourceURL else {
            showError("Missing Resources directory in app bundle.")
            return
        }
        let binURL = resDir.appendingPathComponent(appKind)
        guard FileManager.default.isExecutableFile(atPath: binURL.path) else {
            showError("Bundled native binary not found: \(binURL.path)")
            return
        }

        let port = findAvailablePort(preferred: preferredPort)
        guard port > 0 else {
            showError("Could not find an available localhost port.")
            return
        }
        let token = randomHexToken(bytes: 16)
        let dataDir = dataDirectoryURL()
        let workDir = dataDir.deletingLastPathComponent()

        let proc = Process()
        proc.executableURL = binURL
        proc.currentDirectoryURL = workDir
        proc.arguments = ["serve", "\(port)"]

        var env = ProcessInfo.processInfo.environment
        if appKind == "bloodsheet" {
            env["BLOODSHEET_TOKEN"] = token
            env["BLOODSHEET_DATA_DIR"] = dataDir.path
        } else {
            env["BLOODFLOW_TOKEN"] = token
            env["BLOODFLOW_DATA_DIR"] = dataDir.path
            let bfBin = resDir.appendingPathComponent("bloodframe")
            if FileManager.default.isExecutableFile(atPath: bfBin.path) {
                env["BLOODFRAME_BIN"] = bfBin.path
            }
            let bsBin = resDir.appendingPathComponent("bloodsheet")
            if FileManager.default.isExecutableFile(atPath: bsBin.path) {
                env["BLOODSHEET_BIN"] = bsBin.path
            }
        }
        proc.environment = env
        proc.standardOutput = FileHandle.nullDevice
        proc.standardError = FileHandle.nullDevice

        do {
            try proc.run()
            self.childProcess = proc
        } catch {
            showError("Failed to start \(appDisplayName): \(error.localizedDescription)")
            return
        }

        let targetURL = URL(string: "http://127.0.0.1:\(port)/#token=\(token)")!
        let probeURL = URL(string: "http://127.0.0.1:\(port)/")!
        waitForServer(probeURL: probeURL, attemptsLeft: 40) { [weak self] ready in
            DispatchQueue.main.async {
                guard let self = self else { return }
                if ready {
                    self.webView.load(URLRequest(url: targetURL))
                } else {
                    self.showError("\(self.appDisplayName) backend did not respond on 127.0.0.1:\(port).")
                }
            }
        }
    }

    private func waitForServer(probeURL: URL, attemptsLeft: Int, completion: @escaping (Bool) -> Void) {
        if attemptsLeft <= 0 {
            completion(false)
            return
        }
        var req = URLRequest(url: probeURL)
        req.timeoutInterval = 0.25
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            if let http = resp as? HTTPURLResponse, http.statusCode >= 200 && http.statusCode < 500 {
                completion(true)
            } else {
                DispatchQueue.global().asyncAfter(deadline: .now() + 0.06) {
                    self.waitForServer(probeURL: probeURL, attemptsLeft: attemptsLeft - 1, completion: completion)
                }
            }
        }.resume()
    }

    private func showError(_ msg: String) {
        let alert = NSAlert()
        alert.messageText = "\(appDisplayName) Error"
        alert.informativeText = msg
        alert.alertStyle = .critical
        alert.runModal()
        NSApp.terminate(nil)
    }

    // MARK: - WKUIDelegate (Open File / Alert / Confirm / Prompt)

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { resp in
            completionHandler(resp == .OK ? panel.urls : nil)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = appDisplayName
        alert.informativeText = message
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = appDisplayName
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { resp in completionHandler(resp == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let alert = NSAlert()
        alert.messageText = appDisplayName
        alert.informativeText = prompt
        let tf = NSTextField(frame: NSRect(x: 0, y: 0, width: 280, height: 24))
        tf.stringValue = defaultText ?? ""
        alert.accessoryView = tf
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { resp in
            completionHandler(resp == .alertFirstButtonReturn ? tf.stringValue : nil)
        }
    }

    // MARK: - Downloads (Export XLSX / CSV / JSON)

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if !navigationResponse.canShowMIMEType {
            decisionHandler(.download)
            return
        }
        if let http = navigationResponse.response as? HTTPURLResponse,
           let disp = http.value(forHTTPHeaderField: "Content-Disposition"),
           disp.lowercased().contains("attachment") {
            decisionHandler(.download)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename.isEmpty ? "export" : suggestedFilename
        panel.beginSheetModal(for: window) { resp in
            completionHandler(resp == .OK ? panel.url : nil)
        }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
