import AppKit
import WebKit

// The page gets no base URL, cookies, native message handlers, network, or access to the test's JS world.
@main
@MainActor
final class WebCheck: NSObject, WKNavigationDelegate {
    private var view: WKWebView!
    private var actions: [[String: String]] = []
    private var finished = false

    static func main() {
        let application = NSApplication.shared
        application.setActivationPolicy(.prohibited)
        let runner = WebCheck()
        runner.start()
        withExtendedLifetime(runner) { application.run() }
    }

    func start() {
        let input = FileHandle.standardInput.readDataToEndOfFile()
        guard let payload = try? JSONSerialization.jsonObject(with: input) as? [String: Any],
              let html = payload["html"] as? String,
              let steps = payload["steps"] as? [[String: String]], (2...6).contains(steps.count)
        else { exit(2) }
        actions = steps
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        if #available(macOS 14, *) {
            config.preferences.inactiveSchedulingPolicy = .none
        }
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        config.defaultWebpagePreferences.allowsContentJavaScript = true
        view = WKWebView(frame: CGRect(x: 0, y: 0, width: 1100, height: 720), configuration: config)
        view.navigationDelegate = self
        let security = """
        <!doctype html><meta charset="utf-8">
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'; frame-src 'none'; connect-src 'none'">
        """
        view.loadHTMLString(security + html, baseURL: nil)
        DispatchQueue.main.asyncAfter(deadline: .now() + 36) { exit(3) }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = action.request.url
        let allowed = (action.targetFrame?.isMainFrame ?? false) && url?.absoluteString.split(separator: "#").first == "about:blank"
        if !allowed && !finished { exit(7) }
        decisionHandler(allowed ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { exit(8) }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { exit(9) }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { exit(10) }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard !finished else { return }
        finished = true
        let script = """
        const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
        const find = selector => document.querySelector(selector)
        const visible = n => {
          if (!n || !n.getClientRects().length) return false
          for (let p = n; p; p = p.parentElement) {
            const s = getComputedStyle(p)
            if (s.visibility !== 'visible' || s.display === 'none' || s.opacity === '0') return false
          }
          const r = n.getBoundingClientRect()
          return r.width > 0 && r.height > 0 && r.right > 0 && r.left < innerWidth && r.top < innerHeight && r.bottom > 0
        }
        for (let i = 0; i < 20; i++) {
          const step = steps[i % steps.length]
          const button = find(step.click)
          if (!visible(button) || button.disabled) return {passed:false, count:i, reason:'找不到可点击的切换控件'}
          button.click()
          await delay(70)
          let ok = false
          for (let t = 0; t < 8; t++) {
            const target = find(step.target)
            if (visible(target) && target.innerText.includes(step.text)) { ok = true; break }
            await delay(70)
          }
          if (!ok) return {passed:false, count:i, reason:'切换后未显示预期文字'}
        }
        return {passed:true, count:20, reason:''}
        """
        webView.callAsyncJavaScript(script, arguments: ["steps": actions], in: nil, in: .defaultClient) { [weak self] result in
            guard case let .success(answer) = result, var row = answer as? [String: Any],
                  let self else { exit(4) }
            self.view.takeSnapshot(with: nil) { picture, _ in
                guard let tiff = picture?.tiffRepresentation, let bitmap = NSBitmapImageRep(data: tiff),
                      let image = bitmap.representation(using: .png, properties: [:]) else { exit(5) }
                row["png"] = image.base64EncodedString()
                guard let data = try? JSONSerialization.data(withJSONObject: row) else { exit(6) }
                FileHandle.standardOutput.write(data)
                exit(0)
            }
        }
    }
}
