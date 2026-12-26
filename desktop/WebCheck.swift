import AppKit
import WebKit

// The page gets no base URL, cookies, native message handlers, network, or access to the test's JS world.
@main
@MainActor
final class WebCheck: NSObject, WKNavigationDelegate {
    private var view: WKWebView!
    private var actions: [[String: String]] = []
    private var finished = false
    private var sampleAt = 1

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
        if let step = payload["sampleAt"] as? Int, (1...20).contains(step) { sampleAt = step }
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
        inspect(from: 0, until: sampleAt, sample: nil)
    }

    // Capture the original failure and the repaired page at the same point in the click sequence.
    private func inspect(from: Int, until: Int, sample: String?) {
        let script = """
        const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
        const find = selector => document.querySelector(selector)
        function exposed(node, rect) {
          const l = Math.max(rect.left, 0), r = Math.min(rect.right, innerWidth)
          const t = Math.max(rect.top, 0), b = Math.min(rect.bottom, innerHeight)
          if (r - l < 1 || b - t < 1) return false
          const hit = document.elementFromPoint((l + r) / 2, (t + b) / 2)
          return !!hit && node.contains(hit)
        }
        function visible(node) {
          if (!node || !node.getClientRects().length) return false
          let opacity = 1
          for (let p = node; p; p = p.parentElement) {
            const s = getComputedStyle(p)
            opacity *= Number(s.opacity)
            if (s.visibility !== 'visible' || s.display === 'none' || opacity < 0.05) return false
          }
          return true
        }
        function matches(step) {
          const target = find(step.target)
          if (!visible(target) || !target.innerText?.includes(step.text)) return false
          const walker = document.createTreeWalker(target, NodeFilter.SHOW_TEXT)
          let text = ''
          while (walker.nextNode()) {
            const n = walker.currentNode, el = n.parentElement
            if (!n.data.trim() || !visible(el)) continue
            const style = getComputedStyle(el)
            const fill = style.webkitTextFillColor || style.color
            if (parseFloat(style.fontSize) < 1 || fill === 'transparent' ||
                (fill.startsWith('rgba(') && fill.endsWith(', 0)')) || fill.endsWith('/ 0)')) continue
            const range = document.createRange()
            range.selectNodeContents(n)
            if ([...range.getClientRects()].some(rect => exposed(el, rect))) text += n.data
            if (text.includes(step.text)) return true
          }
          return false
        }
        for (let i = first; i < end; i++) {
          const step = steps[i % steps.length]
          const button = find(step.click)
          if (!visible(button) || button.matches(':disabled, [aria-disabled=true]') ||
              !exposed(button, button.getBoundingClientRect())) {
            return {passed:false, count:i, reason:'切换控件不可见、被遮挡或无法点击'}
          }
          if (i && step.text !== steps[(i - 1) % steps.length].text && matches(step)) {
            return {passed:false, count:i, reason:'切换前已存在预期文字，无法证明切页生效'}
          }
          button.click()
          await delay(70)
          let ok = false
          for (let t = 0; t < 8; t++) {
            if (matches(step)) { ok = true; break }
            await delay(70)
          }
          if (!ok) return {passed:false, count:i, reason:'切换后未显示预期文字'}
        }
        return {passed:true, count:end, reason:''}
        """
        let input: [String: Any] = ["steps": actions, "first": from, "end": until]
        view.callAsyncJavaScript(script, arguments: input, in: nil, in: .defaultClient) { [weak self] result in
            guard case let .success(answer) = result, let row = answer as? [String: Any],
                  let passed = row["passed"] as? Bool, let count = row["count"] as? Int, let self else { exit(4) }
            if passed, let sample { self.finish(row, sample, self.sampleAt) }
            self.view.takeSnapshot(with: nil) { picture, _ in
                guard let tiff = picture?.tiffRepresentation, let bitmap = NSBitmapImageRep(data: tiff),
                      let image = bitmap.representation(using: .png, properties: [:]) else { exit(5) }
                let png = image.base64EncodedString()
                if !passed { self.finish(row, png, count + 1) }
                if until == 20 { self.finish(row, png, until) }
                self.inspect(from: until, until: 20, sample: png)
            }
        }
    }

    private func finish(_ result: [String: Any], _ image: String, _ step: Int) -> Never {
        var row = result
        row["png"] = image
        row["sampleAt"] = step
        guard let data = try? JSONSerialization.data(withJSONObject: row) else { exit(6) }
        FileHandle.standardOutput.write(data)
        exit(0)
    }
}
