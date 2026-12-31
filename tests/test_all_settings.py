"""Prova generale: ogni impostazione, con i suoi valori (minimo, tipico, massimo, ogni scelta), su tanti tipi di
messaggio, nella copia vera (piano degli ordini) e nel Radar (simulazione). Cerca errori e incoerenze.
python -m tests.test_all_settings
"""
import math
import os
import random
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.engine import Engine  # noqa: E402
from app.parser import describe, parse_message  # noqa: E402
from app.settings import CHANNEL_KEYS, DEFAULTS, SCHEMA, SettingsStore, for_channel  # noqa: E402

PASSED = []
PROBLEMS = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


class UI:
    def on_log(self, *a, **k):
        pass

    def on_status(self, *a, **k):
        pass


MESSAGES = [
    "BUY GOLD 2000 SL 1990 TP 2010 TP 2020 TP 2030",
    "SELL XAUUSD 2005 SL 2015 TP 1995",
    "XAUUSD BUY LIMIT 1995 SL 1985 TP 2005 TP 2015",
    "XAUUSD SELL STOP 1990 SL 2000 TP 1980",
    "GOLD BUY NOW\nSL 1990\nTP 2010",
    "BUY GOLD 2000 TP 2010",                   # senza SL
    "SELL GOLD 2004 SL 2014",                  # senza TP
    "BUY GOLD 2000-1996 SL 1990 TP1 2008 TP2 2016",
    "XAUUSD (GOLD)\n📈 BUY\nEntry Point: 2001-1997\nStop Loss (SL): 1990\nTake Profit 1 (TP1): 2008\nTake Profit 2 (TP2): 2015",
    "SL A PAREGGIO",
    "chiudete metà",
    "TP1 HIT ✅",
    "nuovo SL a 1995",
    "CLOSE ALL",
    "cancellate l'ordine",
    "Buongiorno a tutti!",
    "BUY EURUSD 1.0850 SL 1.0800 TP 1.0900",
    "BUY 2000 SL 1990 TP 2010",                # senza simbolo
    "",
]


def values_for(key, kind, opts):
    if kind == "bool":
        return [True, False]
    if kind == "choice":
        return [v for v, _l in opts]
    if key == "max_tps":
        return [0, 1, 2, 3, 10]
    if key == "tp_pick":
        return [[], [1], [2], [1, 2, 3], [2, 3], [3, 5], [1, 2, 3, 4, 5], [7]]
    if kind in ("int", "float"):
        lo, hi = opts[0], opts[1]
        d = DEFAULTS[key]
        out = {lo, d, hi, (lo + hi) / 2 if kind == "float" else (lo + hi) // 2}
        return sorted(v for v in out if lo <= v <= hi)
    if kind == "time":
        return ["00:00", "08:00", "23:59"]
    if kind == "days":
        return [[], [0], list(range(7))]
    if key == "lot_split":
        return ["", "50,30,20", "100", "0,0,0", "abc", "70"]
    if key in ("allowed_symbols", "blocked_symbols"):
        return ["", "XAUUSD", "EURUSD, BTCUSD"]
    if key == "default_symbol":
        return ["", "XAUUSD"]
    if key == "symbol_aliases":
        return ["", DEFAULTS["symbol_aliases"], "GOLD=XAUUSD.m\n=\nrotto"]
    if key.startswith("kw_"):
        return [DEFAULTS[key], "", "X, ,Y"]
    return [DEFAULTS[key]]


def bars():
    t0 = 1764000000 // 86400 * 86400
    out = []
    for i in range(3 * 1440):
        t = t0 + i * 60
        o = 2000 + 12 * math.sin(i / 90) + 4 * math.sin(i / 13)
        c = 2000 + 12 * math.sin((i + 1) / 90) + 4 * math.sin((i + 1) / 13)
        out.append((t, round(o, 2), round(max(o, c) + 0.6, 2), round(min(o, c) - 0.6, 2), round(c, 2), 20))
    return t0, out


def plan_invariants(o_list, s, r):
    if not o_list:
        return
    n_tps = max(1, len(r["tps"]))
    if len(o_list) > n_tps:
        PROBLEMS.append(("più ordini dei TP", s.get("multi_tp_mode"), len(o_list), n_tps))
    if r["tps"] and not s["reverse"]:
        from app.settings import picked_tps
        allowed = {r["tps"][i - 1] for i in picked_tps(s, len(r["tps"]))}
        if len(o_list) > len(allowed):
            PROBLEMS.append(("più ordini dei TP scelti", s.get("tp_pick"), s.get("max_tps"), len(o_list)))
        for o in o_list:
            if o.get("tp") and o["tp"] not in allowed:
                PROBLEMS.append(("TP non scelto", s.get("tp_pick"), s.get("max_tps"), o["tp"], r["tps"]))
    for o in o_list:
        if s["lot_mode"] == "fixed" and o["volume"] > s["max_lot_per_trade"] + 1e-9:
            PROBLEMS.append(("lotto oltre il massimo", o["volume"], s["max_lot_per_trade"]))
        if s["lot_mode"] == "fixed" and not o["volume"] > 0:
            PROBLEMS.append(("ordine da 0 lotti", s.get("lot_split"), o["volume"]))
        if s["lot_mode"] != "fixed" and not o["risk_money"] > 0:
            PROBLEMS.append(("rischio zero", s["lot_mode"], o["risk_money"]))
        if not o["sl"] and not o["sl_points"] and s["no_sl_mode"] != "none" and not s["reverse"]:
            PROBLEMS.append(("ordine senza SL", s["no_sl_mode"], r))
        want = r["side"] if not s["reverse"] else ("sell" if r["side"] == "buy" else "buy")
        if o["side"].lower() != want:
            PROBLEMS.append(("direzione sbagliata", o["side"], want))
        if s["direction_filter"] in ("buy", "sell") and o["side"].lower() != s["direction_filter"]:
            PROBLEMS.append(("filtro direzione ignorato", s["direction_filter"], o["side"]))


def main():
    eng = Engine(UI())
    eng.state = {"account": {"balance": 5000.0, "equity": 5000.0, "currency": "EUR", "trade_mode": 0},
                 "positions": [], "orders": []}
    t0, b = bars()
    msgs = []
    for i, text in enumerate(MESSAGES * 3):
        t = t0 + 3600 + i * 2400
        msgs.append({"id": i + 1, "t": t, "utc": t - 7200, "text": text, "reply_to": None, "edited": False})
    items = [(k, kind, opts) for sec in SCHEMA.values() for k, _lab, kind, opts, _h in sec]
    keys_seen = {k for k, _k, _o in items}
    check(set(CHANNEL_KEYS) - {"lot_mode", "fixed_lot", "risk_percent", "risk_money"} <= keys_seen | set(DEFAULTS),
          "ogni impostazione del canale esiste")
    variants = []
    for k, kind, opts in items:
        for v in values_for(k, kind, opts):
            variants.append({k: v})
    rnd = random.Random(11)
    for _ in range(250):                      # combinazioni a caso di più impostazioni insieme
        v = {}
        for k, kind, opts in rnd.sample(items, 6):
            v[k] = rnd.choice(values_for(k, kind, opts))
        variants.append(v)
    errors = []
    n_plans = 0
    store = SettingsStore(TMP / "data" / "prova.json")
    for var in variants:
        s = dict(DEFAULTS)
        s.update(var)
        try:
            for text in MESSAGES:
                r = parse_message(text, s, None)
                describe(r)
                if r["kind"] == "signal" and r["symbol"]:
                    orders, why = eng.plan_signal(r, s)
                    n_plans += 1
                    plan_invariants(orders, s, r)
                    eng.test_message(text, s)
            store.update({k: v for k, v in var.items() if k in DEFAULTS})
        except Exception as e:      # noqa: BLE001
            import traceback
            errors.append((var, repr(e), traceback.format_exc().splitlines()[-3:]))
    print(f"   ({len(variants)} varianti di impostazioni, {n_plans} piani di ordini)")
    check(not errors, "nessun errore con nessuna impostazione", errors[:3])
    uniq = []
    for p in PROBLEMS:
        if p[0] not in [u[0] for u in uniq]:
            uniq.append(p)
    check(not PROBLEMS, "piani degli ordini coerenti con le impostazioni", uniq[:6])
    # 4.02: le vecchie personalizzazioni (prima della 3.68) restano ferme; valgono quelle della cartella del canale
    from app.settings import CHANNEL_OWN, own_sets
    f = dict(DEFAULTS, channel_sets={"-5": {"fixed_lot": 0.3, "follow_breakeven": True, "dry_run": False, "max_open_trades": 99, "boh": 1}})
    a, b = for_channel(f, -5), for_channel(f, -6)
    check(a["fixed_lot"] == 0.3 and a["follow_breakeven"] and not a["be_on_tp1"] and a["dry_run"] and a["max_open_trades"] == 6 and "boh" not in a
          and {k: v for k, v in b.items() if k != "channel_paused"} == f, "cartella: cambia solo quel canale, e mai prova o limiti del conto")
    check(not CHANNEL_OWN & {"dry_run", "allow_real", "max_open_trades", "claude_mode", "paused", "reverse"} and CHANNEL_OWN <= set(DEFAULTS), "chiavi della cartella")
    o = own_sets(DEFAULTS, {}, {"be_on_tp1": False, "follow_breakeven": True})
    check(set(o) == {"be_on_tp1", "be_tp_n", "be_after_points", "follow_breakeven"} and for_channel(dict(DEFAULTS, be_on_tp1=False, be_after_points=500,
          channel_sets={"-5": o}), -5)["be_after_points"] == 0, "il pareggio del canale resta intero anche se cambi quello della Base", o)
    check(own_sets(DEFAULTS, {"take_percent": 50}, {"take_percent": 30}) == {} and own_sets(DEFAULTS, {}, {"take_percent": 30}, keep={"take_percent"}) == {"take_percent": 30},
          "rimesso come la Base: la segue di nuovo; incollato apposta: resta fissato")
    g = dict(DEFAULTS, channel_overrides={"-5": {"fixed_lot": 0.3}}, paused_channels={"-5": {}})
    check(for_channel(g, -5)["fixed_lot"] == DEFAULTS["fixed_lot"] and for_channel(g, -5)["channel_paused"] is True
          and for_channel(g, -6)["channel_paused"] is False, "impostazioni generali per tutti, pausa per canale")
    reloaded = SettingsStore(TMP / "data" / "prova.json").get()
    check(set(DEFAULTS) <= set(reloaded), "impostazioni salvate e rilette senza perdere niente")
    # aggiornamento: chi ha le parole chiave di base vecchie riceve quelle nuove, chi le ha cambiate le tiene
    import json
    from app.settings import OLD_DEFAULTS
    f = TMP / "data" / "vecchie.json"
    f.write_text(json.dumps({"kw_move_sl": OLD_DEFAULTS["kw_move_sl"], "kw_buy": "COMPRA ORA", "fixed_lot": 0.07}))
    st = SettingsStore(f).get()
    check(st["kw_move_sl"] == DEFAULTS["kw_move_sl"] and "STOP LEVEL UPDATED TO" in st["kw_move_sl"]
          and st["kw_buy"] == "COMPRA ORA" and st["fixed_lot"] == 0.07 and st["follow_add_entry"] is False,
          "aggiornamento: parole chiave nuove senza perdere le personalizzazioni", st["kw_move_sl"][:60])
    f.write_text(json.dumps({"kw_move_sl": "SPOSTA SOLO QUESTO"}))
    check(SettingsStore(f).get()["kw_move_sl"] == "SPOSTA SOLO QUESTO", "parole chiave cambiate da te: restano")
    # 3.68: le impostazioni del canale copiato diventano le generali, una volta sola e senza perdere niente
    old = {"fixed_lot": 0.07, "multi_tp_mode": "last", "tp_index": 2, "lot_split": "50,30,20",
           "channel_overrides": {"-5": {"fixed_lot": 0.2, "tp_pick": [1, 2], "be_channel_price": "fill"},
                                 "-9": {"fixed_lot": 0.9}},
           "tg_channels": [{"id": -5, "name": "GTMoFx"}], "radar_channels": [{"id": -9, "name": "Altro"}],
           "ai_key": "chiave"}
    f.write_text(json.dumps(old))
    store = SettingsStore(f)
    st, saved = store.get(), json.loads(f.read_text())
    check(store.merged_from == "GTMoFx" and st["fixed_lot"] == 0.2 and st["tp_pick"] == [1, 2]
          and st["multi_tp_mode"] == "last" and st["lot_split"] == "50,30,20",
          "3.68: le impostazioni di GTMoFx diventano le generali, le altre restano", (store.merged_from, st["fixed_lot"]))
    check(all(saved[k] == old[k] for k in ("channel_overrides", "radar_channels", "ai_key", "tg_channels"))
          and saved["general_before_merge"] == {"fixed_lot": 0.07, "tp_pick": []}, "nessun dato perso", saved["general_before_merge"])
    store.update({"fixed_lot": 0.01})
    again = SettingsStore(f)
    check(again["fixed_lot"] == 0.01 and again.merged_from is None, "una volta sola: poi valgono le tue modifiche")
    two = dict(old, tg_channels=[{"id": -5, "name": "goldtradermo"}, {"id": -9, "name": "Altro"}])
    f.write_text(json.dumps(two))
    check(SettingsStore(f)["fixed_lot"] == 0.2, "più canali personalizzati: vale quello di GTMoFx")
    f.write_text(json.dumps(dict(two, tg_channels=[{"id": -5, "name": "Uno"}, {"id": -9, "name": "Altro"}])))
    check(SettingsStore(f)["fixed_lot"] == 0.07, "più canali e nessuno è GTMoFx: le generali non cambiano")
    check([DEFAULTS[k] for k in ("scale_in", "close_top_mode", "follow_close_worst")] == [False, "off", False],
          "gestione del rischio: spenta finché non la accendi tu")
    # file delle impostazioni rovinato: si riprende l'ultima copia buona (canali e accesso non si perdono)
    import json
    d = Path(tempfile.mkdtemp())
    p = d / "settings.json"
    SettingsStore(p).update({"tg_api_id": "123", "tg_channels": [{"id": 1, "name": "A"}]})
    SettingsStore(p)
    p.write_text('{"tg_api_id": "12')
    st = SettingsStore(p)
    check(st["tg_api_id"] == "123" and st["tg_channels"][0]["name"] == "A" and
          (d / "settings.rovinato.json").exists() and json.loads(p.read_text())["tg_api_id"] == "123",
          "impostazioni rovinate: recuperate dalla copia buona")
    print(f"TUTTI I {len(PASSED)} TEST GENERALI DELLE IMPOSTAZIONI SUPERATI")


if __name__ == "__main__":
    main()
    os._exit(0)
