import LocalAuthentication
import SwiftUI

extension Color {
    static let paper = Color(red: 0.957, green: 0.941, blue: 0.910)
    static let ink = Color(red: 0.090, green: 0.078, blue: 0.059)
    static let soft = Color(red: 0.431, green: 0.392, blue: 0.333)
}

@MainActor
final class Model: ObservableObject {
    enum Step: Equatable { case pair, looking, ready(String), refused }
    @Published var link: Link? = Vault.load()
    @Published var step: Step = .pair
    @Published var tries = 0
    @Published var locked = true
    @Published var offer: Link?              // un QR nuovo quando c'è già un Mac collegato: prima si chiede
    private var job: Task<Void, Never>?
    private var asking = false
    private var left: Date?

    init() {
        #if DEBUG
        if let s = ProcessInfo.processInfo.environment["PAIR"], let u = URL(string: s), let l = Link(url: u) { link = l }
        #endif
        if link != nil { look() }
    }

    func open(_ url: URL) {
        guard let new = Link(url: url) else { return }
        if link == nil || link?.f == new.f && step == .refused { use(new) } else if new != link { offer = new }
    }

    func use(_ new: Link) {
        link = new
        offer = nil
        Vault.save(new)
        look()
    }

    func forget() {
        job?.cancel()
        link = nil
        Vault.save(nil)
        step = .pair
    }

    /// Cerca il Mac finché non lo trova.
    func look() {
        job?.cancel()
        guard let l = link else { step = .pair; return }
        step = .looking
        tries = 0
        job = Task {
            while !Task.isCancelled {
                let r = await Finder(l).search()
                if Task.isCancelled { return }
                switch r {
                case .found(let host, let hosts):
                    if !hosts.isEmpty {              // il Mac dice dove si trova adesso: domani lo cerco anche lì
                        var known = l
                        known.h = Array((hosts + l.h).reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }.prefix(12))
                        if known != l { link = known; Vault.save(known) }
                    }
                    step = .ready(host)
                    return
                case .refused:
                    step = .refused
                    return
                case .nobody:
                    tries += 1
                    try? await Task.sleep(nanoseconds: 2_000_000_000)
                }
            }
        }
    }

    func heard(_ m: String) {
        guard case .ready = step else { return }
        if m == "denied" { step = .refused } else { look() }
    }

    // Face ID (o il codice del telefono): all'apertura e dopo due minuti fuori dall'app
    func phase(_ p: ScenePhase) {
        if p == .background { left = Date() }
        if p == .active {
            if let l = left, Date().timeIntervalSince(l) > 120 { locked = true }
            left = nil
            if locked { unlock() }
        }
    }

    func unlock() {
        guard !asking else { return }
        #if DEBUG
        if ProcessInfo.processInfo.environment["PAIR"] != nil { locked = false; return }       // prove sull'iPhone simulato
        #endif
        let c = LAContext()
        guard c.canEvaluatePolicy(.deviceOwnerAuthentication, error: nil) else { locked = false; return }     // telefono senza codice
        asking = true
        c.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "Apri il tuo trading") { ok, _ in
            Task { @MainActor in self.asking = false; if ok { self.locked = false } }
        }
    }
}

@main
struct CopierApp: App {
    @StateObject private var model = Model()
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            Root(model: model)
                .onOpenURL { model.open($0) }
                .onChange(of: phase) { model.phase($0) }
                .onAppear { if phase == .active, model.locked { model.unlock() } }
        }
    }
}

struct Root: View {
    @ObservedObject var model: Model
    @Environment(\.scenePhase) private var phase

    var body: some View {
        ZStack {
            Color.paper.ignoresSafeArea()
            if model.locked {
                Note(icon: "lock.fill", title: "Copier", text: "Sblocca per vedere i tuoi trade.", button: "Sblocca") { model.unlock() }
            } else {
                content
            }
            if phase == .inactive && !model.locked { Color.paper.ignoresSafeArea() }     // nell'elenco delle app non si vede il conto
        }
        .foregroundColor(.ink)
        .alert("Collegare un altro codice?", isPresented: Binding(get: { model.offer != nil }, set: { if !$0 { model.offer = nil } })) {
            Button("Collega") { if let o = model.offer { model.use(o) } }
            Button("Annulla", role: .cancel) {}
        } message: { Text("L'app è già collegata a un Mac. Vai avanti solo se hai appena inquadrato il codice sul tuo.") }
    }

    @ViewBuilder private var content: some View {
        switch model.step {
        case .pair: Pair(model: model)
        case .looking:
            VStack(spacing: 16) {
                ProgressView()
                Text("Cerco il tuo Mac…").font(.headline)
                if model.tries > 1 {
                    Text("Controlla che il Mac sia acceso con il programma aperto, e che il telefono sia sullo stesso Wi-Fi (o con Tailscale acceso).\n\n"
                         + "Se è la prima volta, consenti all'app la «Rete locale» nelle Impostazioni dell'iPhone.")
                        .font(.subheadline).foregroundColor(.soft).multilineTextAlignment(.center)
                    Button("Collega di nuovo") { model.forget() }.padding(.top, 8)
                }
            }.padding(32).frame(maxWidth: 460)
        case .refused:
            Note(icon: "key.fill", title: "Codice non più valido", text: "Sul Mac apri Impostazioni → iPhone, premi «Mostra il codice» e inquadralo di nuovo con la Fotocamera.",
                 button: "Riprova") { model.look() }
        case .ready(let host):
            if let l = model.link { Screen(link: l, host: host) { model.heard($0) }.ignoresSafeArea().id(host + l.t) }
        }
    }
}

struct Note: View {
    let icon: String, title: String, text: String, button: String
    let act: () -> Void

    var body: some View {
        VStack(spacing: 14) {
            Image(systemName: icon).font(.system(size: 34))
            Text(title).font(.title2.bold())
            Text(text).foregroundColor(.soft).multilineTextAlignment(.center)
            Big(text: button, act: act).padding(.top, 8)
        }.padding(32).frame(maxWidth: 460)
    }
}

struct Big: View {
    let text: String
    let act: () -> Void
    var body: some View {
        Button(action: act) {
            Text(text).fontWeight(.semibold).frame(maxWidth: .infinity, minHeight: 50).background(Color.ink).foregroundColor(.paper).cornerRadius(14)
        }
    }
}

struct Pair: View {
    @ObservedObject var model: Model
    @State private var wrong = false

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Text("Collega il tuo Mac").font(.title.bold())
            row(1, "Sul Mac apri Telegram MT5 Copier")
            row(2, "Impostazioni → iPhone, accendi l'app e premi «Mostra il codice»")
            row(3, "Inquadra il codice con la Fotocamera dell'iPhone e tocca «Apri in Copier»")
            Big(text: "Ho copiato il link: incolla") {
                if let s = UIPasteboard.general.string, let u = URL(string: s.trimmingCharacters(in: .whitespacesAndNewlines)), let l = Link(url: u) { model.use(l) } else { wrong = true }
            }.padding(.top, 10)
            if wrong { Text("Negli appunti non c'è il link del Mac.").font(.subheadline).foregroundColor(.soft) }
        }.padding(28).frame(maxWidth: 460)
    }

    private func row(_ n: Int, _ t: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text("\(n)").font(.headline).foregroundColor(.soft)
            Text(t)
        }
    }
}
