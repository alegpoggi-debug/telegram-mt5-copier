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

from app import radar  # noqa: E402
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
    n_plans = n_sims = 0
    store = SettingsStore(TMP / "data" / "prova.json")
    for var in variants:
        s = dict(DEFAULTS, days=list(range(7)))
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
            sig, rm, st, _eq = radar.analyze(msgs, dict(s), lambda raw: "XAUUSD" if "XAU" in raw or "GOLD" in raw else None,
                                             lambda sym: b, spreads={"XAUUSD": 0.2}, points={"XAUUSD": 0.01})
            n_sims += 1
            for x in sig:
                if not (x.status in ("vinto", "perso", "pareggio", "aperto", "scaduto", "senza prezzi",
                                     "ordine mai eseguito") or x.status.startswith("ignorato")):
                    PROBLEMS.append(("esito strano", x.status, var))
                if not math.isfinite(x.points):
                    PROBLEMS.append(("punti non validi", x.points, var))
                if x.status in ("vinto", "perso", "pareggio", "aperto"):
                    if s["direction_filter"] in ("buy", "sell") and x.side != s["direction_filter"]:
                        PROBLEMS.append(("Radar: filtro direzione", var))
                    if x.entry_t is None or (x.exit_t is not None and x.exit_t < x.entry_t):
                        PROBLEMS.append(("Radar: tempi incoerenti", x.msg_id, var))
            done = [x for x in sig if x.status in ("vinto", "perso", "pareggio", "aperto")]
            free = dict(s, max_open_trades=99, max_trades_per_symbol=99, max_total_lots=1000)
            sig2, *_x = radar.analyze(msgs, dict(free), lambda raw: "XAUUSD" if "XAU" in raw or "GOLD" in raw else None,
                                      lambda sym: b, spreads={"XAUUSD": 0.2}, points={"XAUUSD": 0.01})
            for x in [y for y in sig2 if y.status in ("vinto", "perso", "pareggio", "aperto")]:
                # stesso numero di posizioni della copia vera (senza i limiti di posizioni aperte)
                r = parse_message(x.text, s, None)
                if r["kind"] == "signal" and r["symbol"] and not s["reverse"] and x.otype == "market":
                    orders, why = eng.plan_signal(r, dict(s, max_open_trades=99, max_trades_per_symbol=99,
                                                          max_total_lots=1000))
                    # le posizioni con il TP già superato all'entrata MetaTrader le rifiuta: la copia vera non le
                    # manda (Engine.open_signal) e il Radar non le apre
                    bid_e = x.entry_p - 0.2 if x.side == "buy" else x.entry_p
                    ask_e = x.entry_p if x.side == "buy" else x.entry_p + 0.2
                    adj = s["tp_adjust_points"] * 0.01          # il TP come lo manda l'EA
                    orders = [o for o in orders if not o.get("tp") or
                              (o["tp"] - adj > bid_e if o["side"] == "BUY" else o["tp"] + adj < ask_e)]
                    if not why and len(orders) != getattr(x, "n_pos", 1):
                        PROBLEMS.append(("Radar e copia: posizioni diverse", len(orders), x.n_pos, var))
            for x in done:     # posizioni aperte insieme entro il limite
                live = sum(getattr(y, "n_pos", 1) for y in done
                           if y.entry_t <= x.entry_t and (y.exit_t is None or y.exit_t > x.entry_t))
                if live > s["max_open_trades"]:
                    PROBLEMS.append(("Radar: oltre il massimo di posizioni", live, s["max_open_trades"], var))
                    break
            radar.settings_sig(s)
            store.update({k: v for k, v in var.items() if k in DEFAULTS})
        except Exception as e:      # noqa: BLE001
            import traceback
            errors.append((var, repr(e), traceback.format_exc().splitlines()[-3:]))
    print(f"   ({len(variants)} varianti di impostazioni, {n_plans} piani di ordini, {n_sims} simulazioni del Radar)")
    check(not errors, "nessun errore con nessuna impostazione", errors[:3])
    uniq = []
    for p in PROBLEMS:
        if p[0] not in [u[0] for u in uniq]:
            uniq.append(p)
    check(not PROBLEMS, "copia vera e Radar coerenti con le impostazioni", uniq[:6])
    # impostazioni del canale: sovrascrivono le generali solo per quel canale
    g = dict(DEFAULTS, channel_overrides={"-5": {"fixed_lot": 0.3, "multi_tp_mode": "last", "trailing_points": 800}})
    eff, other = for_channel(g, -5), for_channel(g, -6)
    check(eff["fixed_lot"] == 0.3 and eff["trailing_points"] == 800 and other["fixed_lot"] == DEFAULTS["fixed_lot"],
          "impostazioni del canale solo per quel canale")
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
    # 3.62: la nuova impostazione «Usa solo i primi TP» arriva su «tutti» e non cambia niente di quello che c'era
    old = {"fixed_lot": 0.07, "multi_tp_mode": "last", "tp_index": 2, "lot_split": "50,30,20",
           "channel_overrides": {"-5": {"fixed_lot": 0.2, "multi_tp_mode": "first"}},
           "tg_channels": [{"id": -5, "name": "Canale"}]}
    f.write_text(json.dumps(old))
    st = SettingsStore(f).get()
    saved = json.loads(f.read_text())
    check(st["max_tps"] == 0 and st["tp_pick"] == [] and all(st[k] == v and saved[k] == v for k, v in old.items()),
          "3.62: «Usa solo i primi TP» spento (tutti i TP) e le impostazioni di prima restano identiche",
          {k: st[k] for k in list(old) + ["max_tps"]})
    check(for_channel(dict(DEFAULTS, channel_overrides={"-5": {"max_tps": 3}}), -5)["max_tps"] == 3
          and for_channel(dict(DEFAULTS, channel_overrides={"-5": {"max_tps": 3}}), -6)["max_tps"] == 0,
          "«Usa solo i primi TP» si può scegliere anche per un solo canale")
    check(for_channel(dict(DEFAULTS, channel_overrides={"-5": {"tp_pick": [2]}}), -5)["tp_pick"] == [2],
          "«TP da copiare» si può scegliere anche per un solo canale")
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
