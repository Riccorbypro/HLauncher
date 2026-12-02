// SPDX-License-Identifier: GPL-3.0-only
import UIKit
import WebKit

/// Displays a CarPlay receiver's web output. The receiver owns the CarPlay session.
final class CarPlayViewer: NSObject, WKNavigationDelegate {
    private weak var phone: UIView?
    private weak var hdmi: UIView?
    private var url: URL?
    private var log: (String) -> Void = { _ in }
    private var web: WKWebView?
    private let panel = UIView()
    private let status = UILabel()

    override init() {
        super.init()
        panel.backgroundColor = .black
        panel.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        status.textColor = .white
        status.textAlignment = .center
        status.numberOfLines = 0
        status.translatesAutoresizingMaskIntoConstraints = false
    }

    var isPlaying: Bool { web != nil }

    static func viewerURL(_ input: String) -> URL? {
        guard let components = URLComponents(string: input.trimmingCharacters(in: .whitespacesAndNewlines)),
              let scheme = components.scheme?.lowercased(),
              let host = components.host?.lowercased(), !host.isEmpty,
              components.user == nil, components.password == nil,
              let url = components.url else { return nil }

        if scheme == "https" { return url }
        // Loopback also gives WebCodecs a secure context on compatible WebKit.
        if scheme == "http" && ["localhost", "127.0.0.1", "[::1]", "::1"].contains(host) {
            return url
        }
        return nil
    }

    func setPhone(_ view: UIView) {
        phone = view
        updateOutput()
    }

    func setHDMI(_ view: UIView?) {
        hdmi = view
        updateOutput()
    }

    func start(url: URL, log: @escaping (String) -> Void) {
        stop()
        self.url = url
        self.log = log
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.allowsInlineMediaPlayback = true
        config.mediaTypesRequiringUserActionForPlayback = []
        let view = WKWebView(frame: panel.bounds, configuration: config)
        view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.navigationDelegate = self
        view.isOpaque = true
        view.backgroundColor = .black
        view.scrollView.bounces = false
        web = view
        panel.addSubview(view)
        panel.addSubview(status)
        NSLayoutConstraint.activate([
            status.centerYAnchor.constraint(equalTo: panel.centerYAnchor),
            status.leadingAnchor.constraint(equalTo: panel.leadingAnchor, constant: 20),
            status.trailingAnchor.constraint(equalTo: panel.trailingAnchor, constant: -20),
        ])
        status.text = "Connecting to CarPlay viewer…"
        status.isHidden = false
        updateOutput()
        log("CarPlay viewer requested")
        view.load(URLRequest(url: url, timeoutInterval: 15))
    }

    func stop() {
        if let web {
            web.navigationDelegate = nil
            web.stopLoading()
            web.removeFromSuperview()
            log("CarPlay viewer stopped")
        }
        web = nil
        status.removeFromSuperview()
        panel.removeFromSuperview()
        url = nil
        log = { _ in }
    }

    private func updateOutput() {
        guard web != nil, let output = hdmi ?? phone, panel.superview !== output else { return }
        panel.removeFromSuperview()
        panel.frame = output.bounds
        panel.isUserInteractionEnabled = output !== hdmi
        output.addSubview(panel)
    }

    private func originPort(_ url: URL) -> Int {
        url.port ?? (url.scheme?.lowercased() == "https" ? 443 : 80)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url, let target = navigationAction.request.url,
              navigationAction.targetFrame?.isMainFrame == true,
              url.scheme?.lowercased() == target.scheme?.lowercased(),
              url.host?.lowercased() == target.host?.lowercased(),
              originPort(url) == originPort(target), target.user == nil, target.password == nil else {
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        status.isHidden = true
        log("CarPlay viewer page loaded; waiting for its video")
        webView.evaluateJavaScript("({secure: isSecureContext, decoder: typeof VideoDecoder === 'function'})") {
            [weak self, weak webView] result, _ in
            guard let self, let webView, webView === self.web,
                  let result = result as? [String: Bool] else { return }
            self.log("CarPlay viewer secure context \(result["secure"] == true), WebCodecs \(result["decoder"] == true)")
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) {
        showFailure(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        showFailure(error)
    }

    private func showFailure(_ error: Error) {
        let code = (error as NSError).code
        guard code != NSURLErrorCancelled else { return }
        let message = code == NSURLErrorServerCertificateUntrusted || code == NSURLErrorSecureConnectionFailed
            ? "Viewer certificate could not be verified on this iPhone."
            : "Could not load the viewer (\(code)). Check the address and Wi-Fi."
        status.text = message
        status.isHidden = false
        log("CarPlay viewer failed (\(code))")
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        status.text = "Viewer closed. Reopen the link from CarPlay."
        status.isHidden = false
        log("CarPlay viewer process closed")
    }
}
