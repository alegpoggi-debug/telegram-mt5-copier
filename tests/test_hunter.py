"""Test del cacciatore di canali (Telegram e Radar finti: non cerca niente di vero).
python -m tests.test_hunter
"""
import asyncio
import datetime as dt
import os
import sys
import tempfile
import time
import types
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import hunter as HU, radar as R  # noqa: E402
from app.settings import DEFAULTS, for_channel  # noqa: E402

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


def chan(cid, title, username=None, broadcast=True):
    return types.SimpleNamespace(id=cid, title=title, username=username, broadcast=broadcast, participants_count=1000)


def m(i, text, days_ago=1, fwd=None):
    return types.SimpleNamespace(id=i, message=text, fwd_from=fwd,
                                 date=dt.datetime.fromtimestamp(time.time() - days_ago * 86400, dt.timezone.utc))


GOOD = [m(i, f"XAUUSD BUY {2000 + i}\nSL {1990 + i}\nTP {2010 + i}", days_ago=i * 0.5) for i in range(1, 20)]
PROMO = [m(i, "JOIN OUR VIP https://t.me/xxx PROMO 50%", days_ago=i * 0.2) for i in range(1, 45)] + GOOD[:9]
# canale vero che firma ogni segnale con la pubblicità del VIP (prima veniva scartato per sbaglio)
SIGNED = [m(i, f"XAUUSD BUY {2000 + i}\nSL {1990 + i}\nTP {2010 + i}\n\nJoin our VIP 👉 t.me/goldvip", days_ago=i * 0.5)
          for i in range(1, 20)] + [m(40 + i, "Buongiorno! Entra nel VIP https://t.me/+abc", days_ago=i) for i in range(5)]
FEW = GOOD[:3]
OLD = [m(i, f"XAUUSD BUY {2000 + i} SL 1990 TP 2010", days_ago=10 + i) for i in range(1, 15)]


class FakeTG:
    def __init__(self):
        self.calls, self.joined = [], []
        self.recs = {-1: [chan(-101, "Simile Uno", "simile1"), chan(-102, "Gruppo chat", broadcast=False)],
                     -2: [chan(-103, "Simile Due")]}
        self.search = {}
        self.users = {"menzionato": chan(-104, "Menzionato", "menzionato")}
        self.msgs = {-1: [m(1, "Seguite anche @menzionato e t.me/tradingbot per i bot")],
                     -2: [m(1, "ciao", fwd=types.SimpleNamespace(from_id=types.SimpleNamespace(channel_id=105)))],
                     -101: GOOD, -103: PROMO, -104: FEW, -105: OLD, -106: SIGNED}
        for k, kw in enumerate(HU.KEYWORDS):
            self.search[kw] = [chan(-200 - k, f"Ricerca {k}")]
            self.msgs[-200 - k] = GOOD

    async def __call__(self, req):
        name = type(req).__name__
        self.calls.append(name)
        if name == "GetChannelRecommendationsRequest":
            return types.SimpleNamespace(chats=self.recs.get(req.channel, []))
        if name == "SearchRequest":
            return types.SimpleNamespace(chats=self.search.get(req.q, []))
        if name == "JoinChannelRequest":
            self.joined.append(req.channel)
            return None
        raise AssertionError(name)

    async def get_input_entity(self, cid):
        return cid

    async def get_entity(self, x):
        if isinstance(x, str):
            if x not in self.users:
                raise ValueError("nessuno")
            return self.users[x]
        return chan(-x.channel_id, "Inoltrato")

    def iter_messages(self, cid, limit=100):
        if cid == -107:
            raise RuntimeError("FloodWait finto")

        async def gen():
            for x in sorted(self.msgs.get(cid, []), key=lambda y: -y.date.timestamp())[:limit]:
                yield x
        return gen()


class FakeSettings:
    def __init__(self):
        self.d = dict(DEFAULTS, tg_channels=[{"id": -1, "name": "Mio Oro"}],
                      radar_channels=[{"id": -2, "name": "Osservato"}])

    def get(self):
        return dict(self.d)

    def update(self, ch):
        self.d.update(ch)

    def __getitem__(self, k):
        return self.d[k]


class FakeEngine:
    def __init__(self):
        self.settings = FakeSettings()
        self.channels = {-1: "Mio Oro"}
        self.tg = FakeTG()
        self.tg_authorized = True
        self.bridge = object()
        self.logs, self.sent = [], []
        eng = self

        class UI:
            def on_log(self, t, lvl="info"):
                eng.logs.append((t, lvl))

        class N:
            async def send(self, text, s=None, buttons=None):
                eng.sent.append((text, buttons))
                return True
        self.ui, self.notifier = UI(), N()

    def mt5_connected(self):
        return True

    def resolve_symbol(self, raw):
        return "XAUUSD" if raw and raw.upper().startswith(("XAU", "GOLD")) else None

    def settings_for(self, cid):
        return for_channel(self.settings.get(), cid)


def rep_for(cid, good=True, honest=True):
    st = {"executed": 20, "wins": 14 if good else 6, "losses": 6 if good else 14, "winrate": 70.0 if good else 30.0,
          "money": 250.0 if good else -120.0, "points": 900 if good else -500, "max_drawdown": 80.0, "worst_streak": 3,
          "honesty": {"score": 95 if honest else 30}}
    return R.Report(cid, "x", 30, "oggi", [], [], st, [], currency="EUR")


async def run():
    eng = FakeEngine()
    h = HU.Hunter(eng, TMP / "cacciatore.json")
    h._peer_id = lambda chat: chat.id
    eng.hunter = h

    # ---- fonti
    cands, src = await h.candidates()
    ids = {c["id"] for c in cands}
    check({-101, -103}.issubset(ids), "canali simili a quelli che segui", ids)
    check(-102 not in ids, "solo canali, non gruppi")
    check(-104 in ids and -105 in ids, "nominati (@nome) e inoltrati dai tuoi canali", ids)
    check(-1 not in ids and -2 not in ids, "i canali che segui già sono esclusi")
    check(src["simili"] == 2 and src["ricerca"] == 4 and len(src["parole"]) == 4, "4 parole di ricerca", src)
    words1 = src["parole"]
    src2 = (await h.candidates())[1]
    check(not set(words1) & set(src2["parole"]), "la volta dopo cerca con parole diverse", (words1, src2["parole"]))

    # ---- controllo veloce
    check((await h.quick_check({"id": -101}))[0] > 0, "canale con segnali veri: passa")
    sc, why = await h.quick_check({"id": -103})
    check(sc == 0 and "pubblicità" in why, "quasi solo pubblicità: scartato", why)
    sc, why = await h.quick_check({"id": -104})
    check(sc == 0 and "pochi segnali" in why, "pochi segnali: scartato", why)
    sc, why = await h.quick_check({"id": -105})
    check(sc == 0 and "fermo" in why, "canale fermo: scartato", why)
    sc, why = await h.quick_check({"id": -106})
    check(sc > 0, "segnali firmati «Join our VIP t.me/…»: non è pubblicità", why)
    sc, why = await h.quick_check({"id": -107})
    check(sc < 0, "errore passeggero di Telegram: non è un difetto del canale", why)
    h.mark(-107, "skipped", why=why)
    check(not h.is_new(-107), "non letto: non riprovato subito")
    h.state["seen"]["-107"]["t"] = time.time() - 8 * 86400
    check(h.is_new(-107), "riprovato dopo una settimana")
    # canali scartati per sbaglio dalla versione di prima: tornano tra i nuovi
    import json
    old_state = {"seen": {"-501": {"status": "rejected", "why": "quasi solo pubblicità", "t": time.time()},
                          "-502": {"status": "rejected", "why": "avrebbe perso", "t": time.time()},
                          "-503": {"status": "rejected", "why": "non ti interessa", "t": time.time()}}}
    (TMP / "vecchio.json").write_text(json.dumps(old_state))
    hv = HU.Hunter(eng, TMP / "vecchio.json")
    check(hv.is_new(-501) and not hv.is_new(-502) and not hv.is_new(-503),
          "scartati per la «pubblicità» sbagliata: si riprovano; gli altri no")
    # parole dai nomi dei tuoi canali
    eng.settings.update({"tg_channels": [{"id": -1, "name": "Mio Oro"}, {"id": -9, "name": "Gold Pips Academy VIP"}]})
    check("gold pips" in h.own_words(), "ricerca anche con le parole dei tuoi canali", h.own_words())
    eng.settings.update({"tg_channels": [{"id": -1, "name": "Mio Oro"}]})

    # ---- giro completo (Radar finto: i canali della ricerca 0 e 2 sono buoni, gli altri no)
    scanned = []

    async def fake_scan(engine, cid, name, days, progress=lambda t: None):
        scanned.append(cid)
        if cid == -203:                              # quasi buono: guadagna ma vince poco
            r = rep_for(cid)
            r.stats.update(winrate=45.0)
            return r
        return rep_for(cid, good=cid in (-101, -200, -202))
    R.scan = fake_scan
    h.state["kw"] = 0
    res = await h.run(max_tests=3)
    found = [c["id"] for c, _r in res["found"]]
    check(res["tested"] == 3 and len(scanned) == 3, "Radar solo sui migliori 3", scanned)
    check(found and set(found) <= {-101, -200, -202}, "propone solo quelli che avrebbero guadagnato", found)
    check(h.state["seen"]["-103"]["status"] == "rejected", "quelli scartati sono ricordati")
    seen_after = set(h.state["seen"])
    res2 = await h.run(max_tests=3)
    again = [c["id"] for c, _r in res2["found"]] + scanned[3:]
    check(not (set(again) & {int(x) for x in seen_after}), "la seconda volta non ripropone né riprova gli stessi",
          (again, seen_after))
    # i canali scartati tornano dopo 90 giorni
    h.state["seen"]["-103"]["t"] = time.time() - 91 * 86400
    check(h.is_new(-103), "scartato 3 mesi fa: si può riprovare")
    check(not h.is_new(-101) and not h.is_new(-1), "proposto o già seguito: no")

    # canale disonesto: scartato anche se guadagna
    ok, why = HU.Hunter.good(rep_for(1, honest=False))
    check(not ok and "onesto" in why, "guadagna ma poco onesto: scartato", why)
    ok, why = HU.Hunter.good(rep_for(1, good=False))
    check(not ok and "perso" in why, "avrebbe perso: scartato", why)
    # quasi buono: guadagna ma vince poco → mostrato a parte, decidi tu
    r = rep_for(1)
    r.stats.update(winrate=45.0)
    ok, why = HU.Hunter.good(r)
    check(not ok and HU.Hunter.near(r), "guadagna ma con un difetto: «quasi buono»", why)
    check(not HU.Hunter.near(rep_for(1, good=False)) and not HU.Hunter.near(rep_for(1, honest=False)),
          "chi perde o non è onesto non è «quasi buono»")
    ft = HU.found_text({"id": 1, "name": "Q", "source": "ricerca"}, r, why)
    check("🤏" in ft and "quasi buono" in ft, "testo del quasi buono", ft)
    st = HU.summary_text({"candidates": 9, "sources": {}, "checked": 9, "tested": 2, "found": [],
                          "almost": [({"id": 1}, r, why)], "reasons": {"quasi solo pubblicità": 3, "fermo": 1}})
    check("Scartati: 3 quasi solo pubblicità · 1 fermo" in st and "Quasi buoni: 1" in st
          and "Nessuno avrebbe" not in st, "riassunto con motivi e quasi buoni", st)

    # ---- canali che non vanno con le TUE impostazioni: prova «Migliora impostazioni»
    radar_before = list(eng.settings.get().get("radar_channels") or [])
    h3 = HU.Hunter(eng, TMP / "c3.json")
    h3._peer_id = lambda chat: chat.id
    h3.state["kw"] = 0
    tried = []

    async def fake_tailor(c, rep):
        tried.append(c["id"])
        if len(tried) == 1:
            return {"ok": True, "why": "", "cfg": {"multi_tp_mode": "first", "sl_adjust_points": 300}, "money": 310.0,
                    "dd": 60.0, "n": 30, "winrate": 63.0, "currency": "EUR",
                    "changes": [("Segnali con più TP", "una posizione per TP", "solo il primo TP")]}
        return {"ok": False, "why": "nessuna impostazione lo fa guadagnare in modo costante"}
    h3.tailor = fake_tailor
    res3 = await h3.run(max_tests=3)
    good3 = [c for c, _r in res3["found"] if c.get("tailored")]
    check(tried and set(tried).isdisjoint({-101, -200, -202}), "«Migliora» solo su chi non va con le tue impostazioni",
          tried)
    check(len(good3) == 1 and good3[0]["id"] == tried[0], "buono con impostazioni su misura: proposto", res3["found"])
    check(h3.state["seen"][str(tried[0])].get("cfg", {}).get("multi_tp_mode") == "first", "impostazioni ricordate")
    check(all(h3.state["seen"][str(x)]["status"] == "rejected" for x in tried[1:]),
          "nemmeno su misura: scartato", [h3.state["seen"][str(x)] for x in tried[1:]])
    st3 = HU.summary_text(res3)
    check("Migliora impostazioni" in st3 and "1 buoni con impostazioni su misura" in st3, "riassunto", st3)
    ft = HU.found_text(good3[0], next(r for c, r in res3["found"] if c is good3[0]))
    check("su misura" in ft and "+310.00 EUR" in ft and "Con le tue impostazioni" in ft and "solo il primo TP" in ft,
          "messaggio: risultato con le tue impostazioni e con quelle su misura", ft)
    await h3.add_to_radar(tried[0])
    ov = (eng.settings.get().get("channel_overrides") or {}).get(str(tried[0])) or {}
    check(ov.get("multi_tp_mode") == "first" and ov.get("sl_adjust_points") == 300,
          "nel Radar con le impostazioni su misura (solo quel canale)", ov)
    check(HU.Hunter.can_tailor(rep_for(1, good=False)) and not HU.Hunter.can_tailor(rep_for(1, honest=False)),
          "su misura solo se onesto")

    # ---- «Migliora impostazioni» vero, su dati di prova (6+ settimane di prezzi e segnali)
    import tests.test_optimizer as TO
    eng.settings.update({"min_sl_distance_pips": 95, "days": list(range(7)), "multi_tp_mode": "split",
                         "zone_wait": False})                      # impostazioni scarse per questo canale
    TO.make_report(TO.make_bars(), R.effective_settings(eng.settings.get(), TO.CID))
    t0 = time.time()
    tl = await h.tailor({"id": TO.CID, "name": "Prova"}, R.load_report(TO.CID))
    check(tl and tl["cfg"] and tl["money"] > 0 and tl["changes"], "trova impostazioni su misura che guadagnano", tl)
    check((R.RADAR_DIR / f"migliora_{TO.CID}.json").exists(), "risultato salvato (si ritrova in «Migliora impostazioni»)")
    print(f"   («Migliora impostazioni» completo in {time.time() - t0:.0f}s)")
    eng.settings.update({"min_sl_distance_pips": DEFAULTS["min_sl_distance_pips"],
                         "multi_tp_mode": DEFAULTS["multi_tp_mode"], "zone_wait": DEFAULTS["zone_wait"],
                         "days": DEFAULTS["days"], "channel_overrides": {}, "radar_channels": radar_before})
    eng.tg.joined.clear()

    # ---- messaggi su Telegram (metodo del motore)
    from app.engine import Engine
    eng.sent.clear()

    async def fake_run(progress=lambda t: None):
        return {"candidates": 7, "sources": {"simili": 3, "menzionati": 1, "ricerca": 3, "parole": ["gold vip"]},
                "checked": 7, "tested": 2, "found": [({"id": -300, "name": "Oro <Top>", "source": "simile a un tuo "
                                                       "canale", "username": "orotop"}, rep_for(-300))], "waiting": 1}
    h.run = fake_run
    await Engine.hunt(eng)
    check(len(eng.sent) == 2 and "Cacciatore di canali" in eng.sent[0][0] and "gold vip" in eng.sent[0][0],
          "riassunto della caccia", eng.sent)
    t, kb = eng.sent[1]
    check("Oro &lt;Top&gt;" in t and "@orotop" in t and "70%" in t and kb[0][0]["callback_data"] == "u:a:-300",
          "canale trovato con il pulsante per metterlo nel Radar", (t, kb))
    # «📡 Mettilo nel Radar» e «Non mi interessa»
    h.mark(-300, "proposed", name="Oro Top")
    name = await h.add_to_radar(-300)
    check(name == "Oro Top" and any(c["id"] == -300 for c in eng.settings["radar_channels"]) and
          eng.tg.joined == [-300], "messo nel Radar (con iscrizione al canale)", eng.settings["radar_channels"])
    check(not h.is_new(-300), "non torna più tra i nuovi")
    h.mark(-301, "proposed", name="Altro")
    check(h.reject(-301) == "Altro" and h.state["seen"]["-301"]["status"] == "rejected", "«Non mi interessa»")

    # ---- senza MetaTrader: lo dice
    h2 = HU.Hunter(eng, TMP / "c2.json")
    eng.mt5_connected = lambda: False
    res = await h2.run()
    check("MetaTrader" in res.get("error", ""), "senza MetaTrader: errore chiaro", res)
    check("⚠️" in HU.summary_text(res), "messaggio di errore")


def main():
    asyncio.run(run())
    print(f"TUTTI I {len(PASSED)} TEST DEL CACCIATORE SUPERATI")


if __name__ == "__main__":
    main()
