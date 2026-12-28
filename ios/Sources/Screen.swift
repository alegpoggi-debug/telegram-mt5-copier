import SwiftUI
import UIKit
import WebKit

/// Le schermate arrivano dal Mac: quando il programma si aggiorna, si aggiorna anche l'app.
struct Screen: UIViewRepresentable {
    let link: Link
    let host: String
    let tell: (String) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> WKWebView {
        let conf = WKWebViewConfiguration()
        conf.websiteDataStore = .nonPersistent()          // niente resta nel telefono, a parte la chiave nel portachiavi
        conf.userContentController.add(Weak(context.coordinator), name: "app")
        let v = WKWebView(frame: .zero, configuration: conf)
        v.navigationDelegate = context.coordinator
        v.isOpaque = false
        v.backgroundColor = .clear
        v.scrollView.backgroundColor = .clear
        v.scrollView.isScrollEnabled = false
        v.scrollView.contentInsetAdjustmentBehavior = .never
        v.allowsLinkPreview = false
        context.coordinator.open(v)
        return v
    }

    func updateUIView(_ v: WKWebView, context: Context) {}

    static func dismantleUIView(_ v: WKWebView, coordinator: Coordinator) {
        v.configuration.userContentController.removeScriptMessageHandler(forName: "app")
        coordinator.quiet()
        v.stopLoading()
    }

    final class Weak: NSObject, WKScriptMessageHandler {
        weak var to: Coordinator?
        init(_ to: Coordinator) { self.to = to }
        func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) { to?.message(m.body as? String ?? "") }
    }

    final class Coordinator: NSObject, WKNavigationDelegate {
        let me: Screen
        private var alarm: DispatchWorkItem?
        init(_ me: Screen) { self.me = me }

        func open(_ v: WKWebView) {
            guard let url = me.link.url(me.host, "/") else { return }
            var r = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
            r.setValue("Bearer " + me.link.t, forHTTPHeaderField: "Authorization")
            v.load(r)
            alarm?.cancel()                               // se la pagina non parte non si resta davanti a uno schermo vuoto
            let a = DispatchWorkItem { [weak self] in self?.me.tell("offline") }
            alarm = a
            DispatchQueue.main.asyncAfter(deadline: .now() + 30, execute: a)
        }

        func quiet() { alarm?.cancel() }

        func message(_ m: String) {
            switch m {
            case "ready": alarm?.cancel()
            case "tap": UIImpactFeedbackGenerator(style: .light).impactOccurred()
            case "msg": UINotificationFeedbackGenerator().notificationOccurred(.success)
            case "offline", "denied": me.tell(m)
            default: break
            }
        }

        func webView(_ v: WKWebView, didReceive c: URLAuthenticationChallenge, completionHandler done: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
            let (how, cred) = me.link.check(c)
            done(how, cred)
        }

        func webView(_ v: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler done: @escaping (WKNavigationActionPolicy) -> Void) {
            let u = a.request.url
            if u?.host?.lowercased() == me.host.lowercased() && u?.port == me.link.p { done(.allow); return }     // iOS mette il nome in minuscolo
            done(.cancel)                                 // il logo di TradingView e simili si aprono in Safari
            if let u = u, u.scheme == "https", a.navigationType == .linkActivated { UIApplication.shared.open(u) }
        }

        func webView(_ v: WKWebView, decidePolicyFor r: WKNavigationResponse, decisionHandler done: @escaping (WKNavigationResponsePolicy) -> Void) {
            let code = (r.response as? HTTPURLResponse)?.statusCode ?? 200
            done(code == 200 ? .allow : .cancel)
            if code == 401 { me.tell("denied") }
        }

        func webView(_ v: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { me.tell("offline") }
        func webView(_ v: WKWebView, didFinish n: WKNavigation!) { quiet() }      // arrivata: da qui in poi se il Mac sparisce lo dice la pagina
        func webView(_ v: WKWebView, didFail n: WKNavigation!, withError e: Error) { me.tell("offline") }
        func webViewWebContentProcessDidTerminate(_ v: WKWebView) { open(v) }
    }
}
