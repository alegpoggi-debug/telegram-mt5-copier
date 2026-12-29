"""«Tecnica di Mo» (3.95): trova lo schema dai messaggi vecchi e dal grafico, rifà un trade tipico, lo salva come setup.
python -m tests.test_study
"""
import asyncio
import datetime as dt
import json
import os
import time
import types

from tests import test_fixes as F
from tests.test_buddy import ME, TOKEN, Fake
from tests.test_fixes import CID, PASSED, check

from app import rules as R
from app import study as T

OFF = 7200
VIP = -100777


def world(n=8, lose=1, odd=1, seed=3):
    """n trade di Mo: aggiunge, prende profitto, pareggio, chiude. «odd» non seguono lo schema, «lose» prendono lo SL."""
    import random
    r = random.Random(seed)
    t0 = (int(time.time()) - 86400 * 9) // 60 * 60
    msgs, bars, mid = [], {}, 10

    def say(t, text, reply=None, edit=None):
        nonlocal mid
        mid += 1
        when = dt.datetime.fromtimestamp(t, dt.timezone.utc)
        msgs.append(types.SimpleNamespace(id=mid, message=text, date=when, reply_to_msg_id=reply, edit_date=edit and dt.datetime.fromtimestamp(edit, dt.timezone.utc)))
        return mid
    for i in range(n):
        s = t0 + i * 86400 // 1 + 13 * 3600
        base, buy = 2600.0 + 10 * i, i % 3 != 2
        g = 1 if buy else -1
        bad, strange = i >= n - lose, n - lose - odd <= i < n - lose
        pts = [(-30, 2), (0, 0), (6, -3), (20, 5), (45, 9), (60, 11), (90, 16), (130, 19), (400, 14)] if not bad else \
            [(-30, 2), (0, 0), (10, -4), (30, -9), (400, -12)]
        path = []
        for (a, x), (b, y) in zip(pts, pts[1:]):
            path += [x + (y - x) * k / (b - a) for k in range(b - a)]
        o = base + g * path[0]
        for k, v in enumerate(path):
            c = base + g * v + r.uniform(-0.25, 0.25)
            bars[s + (k - 30) * 60] = (o, max(o, c) + 0.15, min(o, c) - 0.15, c)
            o = c
        P = lambda d: f"{base + g * d:g}"        # noqa: E731,B023
        say(s - 600, "Good morning traders, be ready")
        say(s + 5, f"Gold {'buy' if buy else 'sell'} now {P(0)} - {P(-3)}\n\nSL: {P(-7)}\n\nTP: {P(4)}\nTP: {P(8)}\nTP: {P(15)}\nTP: open")
        if strange:
            say(s + 50 * 60, "Closing all here guys, news coming")
            continue
        say(s + 7 * 60, f"Placed my last entries here at {P(-3)}")
        if bad:
            say(s + 40 * 60, "SL hit, we go again")
            continue
        say(s + 21 * 60, "TP1 hit 🔥🔥 +50 pips")
        say(s + 22 * 60, "Take some profits guys, close your highest entries" if buy else "Take some profits guys, close your lowest entries")
        say(s + 46 * 60, "Set breakeven now, risk free 🤑", edit=s + 47 * 60)
        say(s + 60 * 60, "Take some more profits, hold the rest")
        if i != 1:
            say(s + 130 * 60, "Closing all here, well done team")
    return msgs, bars


class TG:
    def __init__(self, msgs, other=()):
        self.msgs, self.other, self.asked = msgs, list(other), []

    def is_connected(self):
        return True

    async def iter_messages(self, cid, limit=None):
        self.asked.append(cid)
        for m in list(reversed(self.other if cid == VIP else self.msgs))[:limit]:
            yield m


def give_rates(ea, bars, m1=True):
    real, asked = ea.handle, []

    def handle(kv):
        if kv["action"] != "RATES":
            return real(kv)
        asked.append(kv)
        lo, hi, step = int(kv["from"]) - OFF, int(kv["to"]) - OFF, 60 if kv["tf"] == "M1" else 300
        rows = []
        if m1 or step == 300:
            for t in sorted(x for x in bars if lo <= x <= hi and x % step == 0):
                g = [bars[x] for x in range(t, t + step, 60) if x in bars]
                rows.append((t + OFF, g[0][0], max(x[1] for x in g), min(x[2] for x in g), g[-1][3]))
        if not rows:
            return {"ok": 0, "msg": "candele non ancora disponibili (0)"}
        f = f"data_{len(asked)}.txt"
        (ea.dir / f).write_text("\r\n".join("|".join(f"{x:.2f}" if i else str(x) for i, x in enumerate(b)) + "|20" for b in rows))
        return {"ok": 1, "msg": f, "price": int(time.time()) + OFF}
    ea.handle = handle
    return asked


KINDS = [("placed my last", ["add"]), ("closing all", ["close"]), ("set breakeven", ["breakeven"]), ("some more profits", ["take", "hold"]), ("take some profits", ["take", "close_worst"])]


class Mind(Fake):
    """Claude finto: legge i messaggi con le parole sopra."""
    prompts: list = []
    tell: dict = {}

    def __init__(self, exe, model, system):
        super().__init__(exe, model, system)
        self.system = system

    def ask(self, text, timeout):
        Mind.prompts.append((self.system, text))
        if self.system == T.TELL:
            return "```json\n" + json.dumps(Mind.tell) + "\n```"
        if self.system != T.READ:
            return super().ask(text, timeout)
        out: dict = {}
        for ln in text.splitlines():
            if ln.startswith("T"):
                cur = out.setdefault(ln.split(":")[0], [])
            elif ln.strip():
                n, low = int(ln.split(".")[0]), ln.lower()
                cur += [[n, k] for w, ks in KINDS if w in low for k in ks]
        out["T1"] = out.get("T1", []) + [[99, "take"], ["x"], [1, "boh"], "?"]          # roba storta: si ignora
        return json.dumps(out)


async def wait(cond, t=40.0):
    end = time.time() + t
    while time.time() < end and not cond():
        await asyncio.sleep(0.05)
    return cond()


def bar_trade(points, **kw):
    """Un trade BUY fatto a mano: una candela al minuto che va da un punto all'altro."""
    bars, o = [], points[0]
    for i, c in enumerate(points):
        bars.append((60000 + i * 60, o, max(o, c), min(o, c), c))
        o = c
    return dict({"t": 60000, "id": 1, "side": "buy", "entry": points[0], "entry2": None, "sl": points[0] - 10, "tps": [points[0] + 5, points[0] + 20], "type": "market",
                 "text": "x", "fill": points[0], "start": 60000, "bars": bars, "step": 60, "msgs": []}, **kw)


def simulator():
    from app.settings import DEFAULTS
    s = dict(DEFAULTS, fixed_lot=0.01, follow_partial=True, follow_breakeven=True, follow_add_entry=True, follow_close=True, be_on_tp1=False, take_levels=1, take_percent=50,
             zone_add_lot_pct=100, take_again_min=0)

    def do(minute, *kinds, price=None):
        return {"t": 60000 + minute * 60 + 5, "text": "m", "do": list(kinds), "price": price}
    up = [100, 97, 96, 100, 103, 104, 104, 104, 104, 90]
    res = T.Sim(bar_trade(up, msgs=[do(2, "add"), do(4, "take"), do(5, "take"), do(6, "breakeven"), do(7, "take")]), s, []).run()
    mine = [x["mine"] for x in res["steps"]]
    check("Aggiungo" in mine[1] and "livello di entrata più alto: 0,02" in mine[2], "più livelli: chiude quello più alto", mine)
    check("una posizione sola da 0,01" in mine[3], "ne resta una da 0,01: lo dice", mine)
    # aperte 2 a 100 (0,01 l'una) + 1 a 96; chiuse 2 a 103 = +6; pareggio della terza a 96: il prezzo ci passa, 0
    check(res["won"] == 6.0 and res["steps"][-1]["left"] == 0, "i conti tornano", (res["won"], mine))
    res = T.Sim(bar_trade([100, 103, 104, 104], msgs=[do(1, "take")]), dict(s, fixed_lot=0.04), []).run()
    check("0,04 lotti su 0,08" in res["steps"][1]["mine"], "un livello solo: divide per due", [x["mine"] for x in res["steps"]])
    res = T.Sim(bar_trade([100, 104, 105, 80]), s, []).run()
    check(res["won"] == 5 - 10, "TP1 preso, il resto allo SL", res)
    res = T.Sim(bar_trade([100, 104, 105, 80]), dict(s, be_on_tp1=True, be_tp_n=1), []).run()
    check(res["won"] == 5.0, "pareggio da solo al TP1", res)
    rule = [dict(R.make({"on": "signal", "do": "skip", "if": {"side": "buy"}})[0], id=1, active=True)]
    res = T.Sim(bar_trade([100, 104]), s, rule).run()
    check(res["skipped"] and not res["steps"], "una regola che non fa aprire")
    res = T.Sim(bar_trade([100, 104, 106, 107], msgs=[do(1, "close")]), dict(s, follow_close=False), []).run()
    check("spento" in res["steps"][1]["mine"] and res["steps"][-1]["left"] == 0, "alla fine conta quello ancora aperto")
    res = T.Sim(bar_trade([100, 98, 93, 100, 106]), dict(s, scale_in=True, scale_in_count=1, scale_in_sl_points=400, scale_in_lot_pct=100, close_top_mode="back"), []).run()
    check(any("Presa un'entrata in più" in x["mine"] for x in res["steps"]) and any("più alte" in x["mine"] for x in res["steps"]), "entrate in più e chiusura delle più alte",
          [x["mine"] for x in res["steps"]])


async def main():
    simulator()
    L = await F.Lab().start()
    e, st = L.eng, L.eng.study
    b = e.buddy
    b.make = Mind
    e.notifier.post = lambda *a, **k: {"ok": True, "result": {"message_id": 1}}
    e.claude.pause_until = time.time() + 1e6
    e.claude.find = lambda: "/finto/claude"
    await L.reset(2600.0, claude_mode="on", notify_enabled=True, notify_bot_token=TOKEN, notify_chat_id=str(ME), follow_partial=False, follow_breakeven=False, be_on_tp1=True, follow_add_entry=False)
    e.tg_authorized = False
    check("Telegram" in st.start(4), "senza Telegram lo dice")
    msgs, bars = world()
    e.channels = {CID: "GTMoFx", VIP: "AC Hustle VIP"}
    e.tg, e.tg_authorized = TG(msgs), True
    e.diary.entries.append({"id": 1, "t": time.time(), "cid": CID, "mid": next(m.id for m in msgs if m.edit_date), "text": "Breakeven soon"})
    asked = give_rates(L.ea, bars)
    Mind.tell = {"how": "Di solito aggiunge un'entrata, poi prende profitto e mette il pareggio.", "steps": {"take": "Prende profitto dopo il TP1.", "add": "Aggiunge dopo 777 minuti."},
                 "odd": ["Una volta ha chiuso tutto subito."]}
    before, pos = e.settings.get(), len(L.ea.received) if hasattr(L.ea, "received") else 0
    check(st.start(4) == "" and st.start(4) == "Sto già studiando.", "parte una volta sola")
    check(await wait(lambda: not st.running), "finisce", st.stage)
    check(not st.error, "senza errori", st.error)
    d = st.data
    sc = d["scheme"]
    check(e.tg.asked == [CID], "legge solo Mo, non achustle")
    check(sc["trades"] == 8 and sc["good"] == 7, "otto trade, sette al TP1", sc)
    use = {x["kind"]: x for x in sc["usual"]}
    check([x["kind"] for x in sc["usual"]][:2] == ["add", "take"] and {"breakeven", "close"} <= set(use), "i passi in ordine", list(use))
    check(use["take"]["n"] == 6 and use["take"]["of"] == 7 and use["take"]["tp"] == 1 and 20 <= use["take"]["min"] <= 23, "quante volte e quando", use["take"])
    check(use["close"]["n"] == 6 and sc["clear"] and sc["follow"] == 5, "quanti seguono tutto lo schema (contati dal programma)", sc)
    check(d["words"]["how"] and "take" in d["words"]["steps"] and "add" not in d["words"]["steps"], "una frase con un numero inventato non passa", d["words"])
    said = "\n".join(x for _s, x in Mind.prompts)
    check("Breakeven soon" in said and str(L.ea.login) not in said and "GTMoFx" not in said, "vede le versioni di prima, mai il conto")
    check(all(kv["symbol"] == "XAUUSD.m" for kv in asked) and sum(kv["to"] != "0" and int(kv["to"]) < time.time() - 3600 for kv in asked) == 8 and len(asked) <= 12, "una richiesta di candele per trade", len(asked))
    check(e.settings.get() == before and not L.pos() and not e.rules.rows, "studiare non cambia e non apre niente")
    check(json.loads(T.FILE.read_text())["scheme"] == sc and T.Study(e).data["scheme"] == sc, "salvato: si ritrova riaprendo")

    # --- la bozza e l'esempio
    ds = d["draft"]["sets"]
    check(ds["follow_partial"] and ds["follow_breakeven"] and ds["follow_add_entry"] and not ds["be_on_tp1"], "la bozza segue il suo schema, con un pareggio solo", ds)
    check(ds["fixed_lot"] == before["fixed_lot"] and ds["tp_pick"] == before["tp_pick"], "lotto e TP restano i tuoi")
    res = st.sim()
    check(d["example"]["typical"] and len(res["steps"]) >= 5 and res["won"] > 0, "il trade tipico rifatto", res)
    was = next(x["mine"] for x in res["steps"] if x["kind"] == "take")
    base = d["draft"]
    Fake.say = {"items": [{"set": "take_levels", "value": 1}, {"set": "take_percent", "value": 50}, {"set": "follow_partial", "value": False}, {"set": "follow_close_worst", "value": False}]}
    p = await e.rules.plan("qui non chiudere niente", base, "MOMENT HE MEANS: when Mo says to take some profits.\n")
    check("data" in p and "MOMENT HE MEANS" in Mind.prompts[-1][1], "la correzione dice di quale momento parla", p)
    st.change(p["data"])
    now = next(x["mine"] for x in st.sim()["steps"] if x["kind"] == "take")
    check(now != was and "spento" in now and e.settings.get() == before, "l'esempio si rifà, le impostazioni in uso no", (was, now))

    # --- le pagine sul Mac
    from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
    from app import gui, gui_setup
    app = QApplication.instance() or QApplication([])
    dlg = gui.SettingsDialog(None, e, "Tecnica di Mo")
    pg, sp = dlg.study_page, dlg.setup_page
    app.processEvents()
    check(pg.found.isVisibleTo(dlg) and pg.rows.count() == len(st.sim()["steps"]) and pg.strip.bars, "la pagina fa vedere schema e trade")
    pg.name.setText("Tecnica Mo")
    pg.keep(False)
    ss = e.setups
    check(ss.find("Tecnica Mo") and ss.main == 1 and e.settings.get() == before, "salvata come setup, non ancora in uso")
    pg.keep(False)
    check(len(ss.rows) == 2 and "già" in pg.saved.text(), "due volte lo stesso nome: no", pg.saved.text())
    gui_setup.choose = lambda _p, _e, i, who="mo": bool(ss.use(i, who))
    pg.name.setText("Tecnica Mo 2")
    pg.keep(True)
    sp.draw()
    check(ss.now()["name"] == "Tecnica Mo 2" and e.settings["follow_breakeven"] and dlg.s["follow_breakeven"], "salvata e in uso: anche la pagina Trading lo sa")
    check(not dlg.has_unsaved(), "nessuna modifica finta da salvare")
    QInputDialog.getText = staticmethod(lambda *a, **k: ("Prudente", True))
    sp.new()
    i = ss.find("Prudente")["id"] if isinstance(ss.find("Prudente"), dict) else ss.find("Prudente")
    check(sp.editing == i and not sp.edit_card.isHidden(), "nuovo setup: si scrive subito cosa cambiare", (sp.editing, i))
    sp.words.changed({"sets": {"fixed_lot": 0.05}, "rules": [], "remove": []})
    check(ss.sets(i)["fixed_lot"] == 0.05 and e.settings["fixed_lot"] == before["fixed_lot"], "modificato senza usarlo", ss.sets(i)["fixed_lot"])
    ss.use(i)                                    # come dal telefono
    sp.draw()
    check(sp.editing is None and dlg.s["fixed_lot"] == 0.05, "cambiato da fuori: la finestra si aggiorna")
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    dlg.close()

    # --- quando non va
    e.tg = TG([])
    await L.refresh()
    check(st.start(1) == "", "riparte")
    await wait(lambda: not st.running)
    check("non ho trovato segnali" in st.error and st.data["scheme"] == sc, "niente segnali: lo dice, e lo studio di prima resta", st.error)
    e.tg = TG(msgs)
    Mind.ask, ask = (lambda self, t, w: (_ for _ in ()).throw(RuntimeError("usage limit reached"))), Mind.ask
    await L.refresh()
    check(st.start(4) == "", "riparte")
    await wait(lambda: not st.running)
    check(st.error and st.data["scheme"] == sc and st.session is None, "Claude finito: lo dice e non rompe niente", st.error)
    Mind.ask = ask
    few, bars2 = world(3, 0, 0)
    e.tg = TG(few)
    L.ea.handle = type(L.ea).handle.__get__(L.ea)
    asked = give_rates(L.ea, bars2, m1=False)
    await L.refresh()
    check(st.start(4) == "", "riparte")
    await wait(lambda: not st.running)
    check(not st.error and st.data["scheme"]["good"] == 3 and not st.data["scheme"]["clear"] and st.data["example"]["step"] == 300, "pochi trade: non lo chiama schema; candele da 5 minuti",
          (st.error, st.data["scheme"]))
    print(f"TUTTI OK ({len(PASSED)} controlli)", flush=True)
    os._exit(0)


if __name__ == "__main__":
    asyncio.run(main())
