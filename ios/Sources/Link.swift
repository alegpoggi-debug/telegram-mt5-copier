import CryptoKit
import Foundation
import Security

/// Quello che c'è nel QR: dove sta il Mac, la chiave e l'impronta del suo certificato.
struct Link: Codable, Equatable {
    var h: [String]
    var p: Int
    var t: String
    var f: String

    init?(url: URL) {
        guard url.scheme == "copier", url.host == "pair",
              let d = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first(where: { $0.name == "d" })?.value else { return nil }
        var b = d.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        b += String(repeating: "=", count: (4 - b.count % 4) % 4)
        guard let raw = Data(base64Encoded: b), let v = try? JSONDecoder().decode(Link.self, from: raw),
              !v.h.isEmpty, (1...65535).contains(v.p), v.t.count >= 32, v.f.count == 64 else { return nil }
        self = v
    }

    func url(_ host: String, _ path: String) -> URL? {
        var c = URLComponents()
        c.scheme = "https"
        c.host = host
        c.port = p
        c.path = path
        return c.url
    }

    /// Accetta solo il certificato di quel Mac.
    func check(_ c: URLAuthenticationChallenge) -> (URLSession.AuthChallengeDisposition, URLCredential?) {
        guard c.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust, let trust = c.protectionSpace.serverTrust,
              let leaf = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first else { return (.cancelAuthenticationChallenge, nil) }
        let print = SHA256.hash(data: SecCertificateCopyData(leaf) as Data).map { String(format: "%02x", $0) }.joined()
        return print == f.lowercased() ? (.useCredential, URLCredential(trust: trust)) : (.cancelAuthenticationChallenge, nil)
    }
}

/// Il collegamento sta nel portachiavi dell'iPhone, leggibile solo a telefono sbloccato.
enum Vault {
    private static let base: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "copier", kSecAttrAccount as String: "mac"]

    static func load() -> Link? {
        var q = base, out: CFTypeRef?
        q[kSecReturnData as String] = true
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let d = out as? Data else { return nil }
        return try? JSONDecoder().decode(Link.self, from: d)
    }

    static func save(_ link: Link?) {
        SecItemDelete(base as CFDictionary)
        guard let link = link, let d = try? JSONEncoder().encode(link) else { return }
        var q = base
        q[kSecValueData as String] = d
        q[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        SecItemAdd(q as CFDictionary, nil)
    }
}

/// Cerca il Mac a tutti i suoi indirizzi insieme (Wi-Fi di casa, rete privata) e tiene il primo che risponde.
final class Finder: NSObject, URLSessionDelegate {
    enum Result { case found(String, [String]), refused, nobody }
    private let link: Link
    init(_ link: Link) { self.link = link }

    func urlSession(_ s: URLSession, didReceive c: URLAuthenticationChallenge, completionHandler done: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let (how, cred) = link.check(c)
        done(how, cred)
    }

    func search() async -> Result {
        let conf = URLSessionConfiguration.ephemeral
        conf.timeoutIntervalForRequest = 5
        conf.waitsForConnectivity = false
        let session = URLSession(configuration: conf, delegate: self, delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        let link = self.link
        return await withTaskGroup(of: Result.self) { group in
            for host in link.h {
                group.addTask {
                    guard let url = link.url(host, "/ping") else { return .nobody }
                    var r = URLRequest(url: url)
                    r.setValue("Bearer " + link.t, forHTTPHeaderField: "Authorization")
                    guard let (data, resp) = try? await session.data(for: r), let code = (resp as? HTTPURLResponse)?.statusCode else { return .nobody }
                    if code == 401 { return .refused }
                    guard code == 200 else { return .nobody }
                    let j = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
                    return .found(host, j?["hosts"] as? [String] ?? [])
                }
            }
            var refused = false
            for await r in group {
                if case .found = r { group.cancelAll(); return r }
                if case .refused = r { refused = true }
            }
            return refused ? .refused : .nobody
        }
    }
}
