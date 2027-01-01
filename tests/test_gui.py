"""Test dell'interfaccia (senza schermo, Telegram simulato).   QT_QPA_PLATFORM=offscreen python -m tests.test_gui"""
import asyncio
import json
import os
import sys
import tempfile
import time
import types
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
os.environ["HOME"] = str(TMP / "home")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import telethon  # noqa: E402

CHATS = [(-1001234567890123, "Segnali VIP & Gold"), (-1009876543210, "Forex Pro"), (-4123456789, "Gruppo Amici")]
# ultimi messaggi di ogni chat: «Forex Pro» non manda segnali
CHAT_TEXTS = {CHATS[0][0]: ["Buongiorno a tutti", "XAUUSD BUY 2350 SL 2340 TP 2360"],
              CHATS[1][0]: ["Ciao", "Oggi mercato lento", "Analisi della settimana"],
              CHATS[2][0]: ["SELL EURUSD 1.0850 SL 1.0880 TP 1.0800"]}


class FakeClient:
    def __init__(self, *a, **k):
        self.connected, self.auth, self.handlers = False, False, []

    async def connect(self):
        self.connected = True

    def is_connected(self):
        return self.connected

    async def is_user_authorized(self):
        return self.auth

    async def send_code_request(self, phone):
        self.phone = phone

    async def sign_in(self, phone=None, code=None, password=None):
        self.auth = True

    async def get_me(self):
        return types.SimpleNamespace(first_name="Ale", username="ale")

    def add_event_handler(self, cb, ev):
        self.handlers.append(cb)

    async def iter_dialogs(self):
        for cid, name in CHATS:
            yield types.SimpleNamespace(id=cid, name=name, is_channel=True, is_group=False, entity=None)

    async def iter_messages(self, cid, limit=None, **k):
        for i, t in enumerate(CHAT_TEXTS.get(cid, [])[:limit]):
            yield types.SimpleNamespace(id=i + 1, message=t)

    async def disconnect(self):
        self.connected = False

    async def log_out(self):
        self.auth = False


telethon.TelegramClient = FakeClient

from PySide6.QtCore import QPoint, Qt, QTime  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox  # noqa: E402

from app import gui  # noqa: E402
from app.engine import Engine  # noqa: E402
from app.settings import DEFAULTS as gui_defaults  # noqa: E402

MSGS = []
QMessageBox.information = staticmethod(lambda *a, **k: MSGS.append(("info", a[2] if len(a) > 2 else "")))
QMessageBox.warning = staticmethod(lambda *a, **k: MSGS.append(("warn", a[2] if len(a) > 2 else "")))
QMessageBox.critical = staticmethod(lambda *a, **k: MSGS.append(("crit", a[2] if len(a) > 2 else "")))
ANSWER = {"q": QMessageBox.Yes}
QMessageBox.question = staticmethod(lambda *a, **k: ANSWER["q"])
INPUTS = []
QInputDialog.getText = staticmethod(lambda *a, **k: (INPUTS.pop(0), True))

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


def main():
    app = QApplication([])
    ui = gui.UiBridge()
    eng = Engine(ui)
    win = gui.MainWindow(ui, eng)
    win.show()
    eng.start()
    QTest.qWait(1500)

    # ---------------------------------------------------- 1) apri e salva senza toccare niente: tutto identico
    custom = {"lot_mode": "risk_money", "fixed_lot": 0.03, "risk_percent": 1.5, "risk_money": 25.0,
              "multi_tp_mode": "index", "tp_index": 2, "no_sl_mode": "default", "default_sl_points": 450,
              "tp_hit_action": "partial_be",
              "dry_run": False, "allow_real": True, "max_lot_per_trade": 0.2, "max_open_trades": 4,
              "be_on_tp1": False, "lot_split": "50,30,20",
              "kw_buy": "BUY, COMPRA", "trailing_points": 120, "symbol_aliases": "GOLD=XAUUSD"}
    eng.settings.update(custom)
    before = eng.settings.get()
    d = gui.SettingsDialog(win, eng, "Trading")
    d.show()
    QTest.qWait(100)
    d.save()
    after = eng.settings.get()
    diff = {k: (before[k], after[k]) for k in before if before[k] != after[k]}
    check(not diff, "aprire e salvare non cambia nessun valore", diff)

    # ---------------------------------------------------- 2) ogni comando della pagina Trading salva la chiave giusta
    d = gui.SettingsDialog(win, eng, "Trading")
    d.cb_lot_mode.setCurrentIndex(d.cb_lot_mode.findData("fixed"))
    check(abs(d.sp_lot.value() - 0.03) < 1e-9, "lotto fisso mostrato correttamente", d.sp_lot.value())
    d.sp_lot.setValue(0.07)
    d.cb_lot_mode.setCurrentIndex(d.cb_lot_mode.findData("risk_percent"))
    check(abs(d.sp_lot.value() - 1.5) < 1e-9 and d.sp_lot.suffix() == " %", "cambio modalità mostra il rischio %")
    d.sp_lot.setValue(2.0)
    d.cb_lot_mode.setCurrentIndex(d.cb_lot_mode.findData("fixed"))
    d.sw_dry.setChecked(True)
    d.sw_real.setChecked(False)
    d.sp_maxlot.setValue(0.5)
    d.sp_maxpos.setValue(8)
    d.cb_tp.setCurrentIndex(d.cb_tp.findData("first"))
    check(d.tp_pick.value() == [] and d.tp_pick.text() == "Tutti i TP", "«TP da copiare»: di base tutti",
          d.tp_pick.text())
    d.tp_pick.acts[3].trigger()                  # tolgo TP4 e TP5 dal menu: restano TP1, TP2, TP3
    d.tp_pick.acts[4].trigger()
    check(d.tp_pick.value() == [1, 2, 3] and d.tp_pick.text() == "TP 1, 2, 3", "menu: spunte dei TP", d.tp_pick.text())
    d.cb_nosl.setCurrentIndex(d.cb_nosl.findData("ignore"))
    d.cb_be.setCurrentIndex(d.cb_be.findData("tp1"))
    d.cb_tphit.setCurrentIndex(d.cb_tphit.findData("breakeven"))
    check(not hasattr(d, "sw_hours"), "orario tolto dalle impostazioni")
    check(d.zone_wrap.isHidden(), "opzioni della fascia nascoste se spenta")
    d.sw_zone.setChecked(True)
    check(not d.zone_wrap.isHidden(), "opzioni della fascia visibili se accesa")
    d.sp_zone_sec.setValue(20)
    d.sp_zone_margin.setValue(15)
    d.sp_spread.setValue(40)
    check(not d.dup_wrap.isHidden(), "protezione doppi accesa di base")
    d.sp_dup.setValue(5)
    check(d.cb_be_price.currentData() == "channel" and d.sw_late.isChecked(),
          "di base: pareggio all'entrata del canale e niente entrate oltre il primo TP")
    d.cb_be_price.setCurrentIndex(d.cb_be_price.findData("program"))
    d.sw_late.setChecked(False)
    d.save()
    check(eng.settings["ignore_duplicates"] is True and eng.settings["duplicate_window_min"] == 5, "impostazione doppi salvata")
    check(eng.settings["be_price"] == "program" and eng.settings["skip_past_tp1"] is False,
          "«Pareggio: dove va lo SL» e «Non entrare oltre il primo TP» salvati")
    check(eng.settings["tp_pick"] == [1, 2, 3] and eng.settings["max_tps"] == 0, "«TP da copiare» salvato",
          eng.settings["tp_pick"])
    eng.settings.update({"be_price": "channel", "skip_past_tp1": True, "tp_pick": [], "max_tps": 3})
    d2 = gui.SettingsDialog(win, eng, "Trading")
    check(d2.tp_pick.value() == [1, 2, 3], "la scelta di prima («primi 3 TP» della 3.62) si vede nel menu",
          d2.tp_pick.text())
    eng.settings.update({"max_tps": 0})
    d = gui.SettingsDialog(win, eng, "Trading")
    check(d.cb_be.currentData() == "tp1" and d.be_pts_wrap.isHidden() and not eng.settings["follow_breakeven"] and d.sp_be_off.value() == eng.settings["be_offset_points"],
          "pareggio del copiatore: valori attuali mostrati")
    d.cb_tphit.setCurrentIndex(d.cb_tphit.findData("nothing"))
    check(d.tphit_wrap.isHidden(), "percentuale al «TP raggiunto» nascosta se non si chiude una parte")
    d.cb_tphit.setCurrentIndex(d.cb_tphit.findData("partial_be"))
    check(not d.tphit_wrap.isHidden() and d.sp_tphit_pct.value() == eng.settings["tp_hit_partial_percent"],
          "percentuale visibile con «Chiudi una parte»")
    d.sp_tphit_pct.setValue(70)
    check((d.sp_sl_adj.value(), d.sp_tp_adj.value(), d.cb_dir.currentData(), d.sp_trail.value()) ==
          (eng.settings["sl_adjust_points"], eng.settings["tp_adjust_points"], eng.settings["direction_filter"],
           eng.settings["trailing_points"]), "SL più largo, TP anticipato, direzione e trailing: valori attuali mostrati")
    extras_before = {k: eng.settings[k] for k in ("sl_adjust_points", "tp_adjust_points", "direction_filter",
                                                   "trailing_points")}
    d.sp_sl_adj.setValue(300)
    d.sp_tp_adj.setValue(50)
    d.cb_dir.setCurrentIndex(d.cb_dir.findData("buy"))
    d.sp_trail.setValue(800)
    d.cb_be.setCurrentIndex(d.cb_be.findData("points"))
    check(not d.be_pts_wrap.isHidden(), "«dopo X punti»: si vede quanti")
    d.sp_be_after.setValue(200)
    d.sp_be_off.setValue(15)
    d.save()
    check((eng.settings["follow_breakeven"], eng.settings["be_after_points"], eng.settings["be_offset_points"]) == (False, 200, 15)
          and not eng.settings["be_on_tp1"],
          "pareggio del copiatore salvato")
    check((eng.settings["sl_adjust_points"], eng.settings["tp_adjust_points"], eng.settings["direction_filter"],
           eng.settings["trailing_points"]) == (300, 50, "buy", 800), "SL più largo, TP anticipato, direzione e trailing salvati",
          {k: eng.settings[k] for k in ("sl_adjust_points", "tp_adjust_points", "direction_filter", "trailing_points")})
    eng.settings.update(extras_before)
    d2 = gui.SettingsDialog(win, eng, "Trading")
    check(d2.sw_move_sl.isChecked() and d2.sw_move_tp.isChecked() and not d2.sw_add_entry.isChecked()
          and d2.sw_protect.isChecked() and d2.add_wrap.isHidden(), "messaggi del canale: valori di base mostrati")
    d2.sw_add_entry.setChecked(True)
    check(not d2.add_wrap.isHidden(), "lotto e TP dell'entrata visibili solo se accesa")
    d2.sw_move_tp.setChecked(False)
    d2.save()
    check((eng.settings["follow_add_entry"], eng.settings["follow_move_tp"],
           eng.settings["protect_chatter"]) == (True, False, True), "messaggi del canale salvati")
    eng.settings.update({"follow_add_entry": False, "add_entry_max": 1, "follow_move_tp": True})
    check(eng.settings["tp_hit_action"] == "partial_be" and eng.settings["tp_hit_partial_percent"] == 70,
          "percentuale al «TP raggiunto» salvata", (eng.settings["tp_hit_action"], eng.settings["tp_hit_partial_percent"]))
    eng.settings.update({"tp_hit_action": "breakeven"})
    s2 = eng.settings.get()
    check((s2["zone_wait"], s2["zone_wait_seconds"], s2["zone_margin_points"], s2["max_spread_points"],
           s2["slippage_points"]) == (True, 20, 15, 40, 30), "impostazioni ENTRATA salvate")
    check(not hasattr(d, "sp_slip"), "slippage tolto dalle impostazioni")
    d = gui.SettingsDialog(win, eng, "Trading")
    s = eng.settings.get()
    exp = {"lot_mode": "fixed", "fixed_lot": 0.07, "risk_percent": 2.0, "risk_money": 25.0, "dry_run": True,
           "allow_real": False, "max_lot_per_trade": 0.5, "max_open_trades": 8, "multi_tp_mode": "first",
           "no_sl_mode": "ignore", "be_on_tp1": False, "tp_hit_action": "breakeven"}
    bad = {k: (v, s[k]) for k, v in exp.items() if s[k] != v}
    check(not bad, "ogni impostazione Trading viene salvata", bad)
    check(not {"max_total_lots", "max_trades_per_symbol", "daily_loss_limit", "daily_profit_target", "hours_enabled",
               "days"} & set(s), "limiti nascosti, di giornata e orario: non ci sono più")
    check(s["lot_split"] == "50,30,20" and s["trailing_points"] == 120 and s["kw_buy"] == "BUY, COMPRA",
          "impostazioni nascoste conservate")

    # ---------------------------------------------------- 3) Telegram: accesso e scelta canali con un clic
    d = gui.SettingsDialog(win, eng, "Telegram")
    d.show()
    check(not d.login_box.isHidden(), "senza accesso si vedono i campi dei codici")
    d.ed_api_id.setText("1234567")
    d.ed_api_hash.setText("0123456789abcdef0123456789abcdef")
    INPUTS[:] = ["+39 333 1234567", "12345"]
    d.tg_login()
    QTest.qWait(200)
    check(eng.tg_authorized and d.login_box.isHidden() and "Ale" in d.lbl_tg_user.text(), "accesso a Telegram")
    check([r.name for r in d.rows] == [n for _, n in CHATS], "elenco canali caricato (anche nomi con &)",
          [r.name for r in d.rows])
    row = d.rows[0]
    QTest.mouseClick(row.lbl, Qt.LeftButton)          # clic sul NOME
    QTest.qWait(200)
    check(eng.settings["tg_channels"] == [{"id": CHATS[0][0], "name": CHATS[0][1]}], "clic sul nome attiva il canale",
          eng.settings["tg_channels"])
    check(CHATS[0][0] in eng.channels, "il programma ascolta subito il canale (id lungo)")
    QTest.mouseClick(d.rows[2].switch, Qt.LeftButton)  # clic sull'interruttore
    QTest.qWait(200)
    check([c["id"] for c in eng.settings["tg_channels"]] == [CHATS[0][0], CHATS[2][0]],
          "clic sull'interruttore attiva il canale una sola volta")
    QTest.mouseClick(row, Qt.LeftButton, pos=QPoint(5, 5))  # clic sul bordo della riga: disattiva
    QTest.qWait(200)
    check([c["id"] for c in eng.settings["tg_channels"]] == [CHATS[2][0]], "clic sulla riga disattiva il canale")
    st = eng.status_snapshot()
    check(st["telegram"] and st["channels"] == ["Gruppo Amici"], "pallino Telegram verde con canale scelto", st["channels"])
    d.ed_filter.setText("forex")
    check([r.isVisible() for r in d.rows] == [False, True, False], "ricerca canali")
    d.reject()

    # riapro: il canale scelto risulta attivo, senza doppioni
    d = gui.SettingsDialog(win, eng, "Telegram")
    d.show()
    QTest.qWait(200)
    check(len(d.rows) == 3 and [r.isChecked() for r in d.rows if r.cid == CHATS[2][0]] == [True],
          "riaprendo le impostazioni il canale è ancora attivo")

    # messaggio dal canale scelto arriva e viene letto
    n0 = len(win.log.toPlainText())
    msg = types.SimpleNamespace(id=7, message="BUY GOLD 2000 SL 1990 TP 2010", reply_to_msg_id=None)
    eng.call(eng.tg.handlers[0](types.SimpleNamespace(chat_id=CHATS[2][0], message=msg)))
    QTest.qWait(300)
    logtxt = win.log.toPlainText()[n0:]
    check("Gruppo Amici" in logtxt and "SEGNALE BUY" in logtxt and "PROVA" in logtxt, "messaggio ricevuto e letto", logtxt)

    # salvare senza canali avvisa
    for r in d.rows:
        if r.isChecked():
            r.switch.setChecked(False)
    ANSWER["q"] = QMessageBox.No
    d.save()
    check(d.isVisible() and d.PAGES[d.nav.currentRow()] == "Telegram", "avviso se nessun canale è attivo")
    ANSWER["q"] = QMessageBox.Yes
    d.rows[2].switch.setChecked(True)
    d.save()

    # 3.68: niente Radar, niente Lettore AI, niente ⚙ per canale
    check(gui.SettingsDialog.PAGES == ["Il mio piano", "Trading", "Telegram", "MetaTrader", "Claude", "Prova un messaggio", "Notifiche", "iPhone"]
          and not hasattr(gui, "ChannelSettingsDialog"), "solo le pagine che servono")
    # 4.07: il mio piano, tutto in una pagina
    d.nav.setCurrentRow(0)
    check(not d.plan_bar.isHidden() and d.bottom.isHidden() and d.nav.item(1).text() == "Altre impostazioni" and not d.nav.item(1).isHidden(), "il piano è la prima pagina")
    ch = next(iter(d._channels()))
    check(list(d.plan_btns) == [None, *d._channels()] and d.plan_btns[None].isChecked(), "tutti i canali e ognuno, in alto")

    def pick(step, fid, v):
        if d.plan_fid != fid:
            d.plan_btns[fid].click()
        d.plan_rows[step]["seg"].btns[v].click()

    def shown(step, fid):
        if d.plan_fid != fid:
            d.plan_btns[fid].click()
        row = d.plan_rows[step]
        on = [v for v, b in row["seg"].btns.items() if b.isChecked()]
        check(len(on) == 1, "una scelta accesa per volta", (step, on))
        return on[0], not row["own"].isHidden()
    here = lambda box, i: d.stack.widget(i).isAncestorOf(box.parentWidget())      # noqa: E731
    check(here(d.plan_rules_box, 0) and here(d.taught_box, d.PAGES.index("Claude")) and d.plan_rules_box is not d.taught_box, "ogni elenco nella sua pagina")
    had = eng.settings["follow_close"]
    pick("close", None, "no" if had else "yes")
    check(eng.settings["follow_close"] is not had and "Salvato" in d.plan_msg.text() and shown("close", ch) == ("no" if had else "yes", False), "una scelta vale subito, e il canale la segue")
    d._plan_undo()
    check(eng.settings["follow_close"] is had and not d.has_unsaved(), "annulla")
    pick("add", ch, "add3")
    check(shown("add", ch) == ("add3", True) and "Apro altre 3" in d.plan_rows["add"]["what"].text() and eng.rules.rows[0]["cid"] == int(ch)
          and d.rule_for.currentData() == ch and not d.has_unsaved(), "solo per un canale", d.plan_rows["add"]["what"].text())
    d.plan_btns[None].click()
    other = d.plan_rows["add"]["others"]
    check(not other.isHidden() and "Ne apro 3" in other.text(), "in «Tutti i canali» si vede chi fa diverso", other.text())
    other.click()
    check(d.plan_fid == ch, "e con un clic ci vai")
    d.plan_rows["add"]["own"].click()
    check(shown("add", ch) == ("no", False) and not eng.settings["channel_sets"] and not d.has_unsaved(), "e torna come tutti", eng.settings["channel_sets"])
    d.plan_lot.setValue(0.09)
    d.plan_lot.editingFinished.emit()
    check(eng.settings_for(int(ch))["fixed_lot"] == 0.09 and eng.settings["fixed_lot"] != 0.09 and not d.lot_own.isHidden(), "lotto di un canale", eng.settings["channel_sets"])
    d._plan_undo()
    check(not eng.settings["channel_sets"] and abs(d.plan_lot.value() - eng.settings["fixed_lot"]) < 1e-9 and d.lot_own.isHidden(), "annullato anche quello")
    # «close worst» e «take profits» stanno qui
    d.plan_btns[None].click()
    eng.settings.update({"follow_partial": True, "follow_close_worst": False, "take_again_min": 10})
    d._rules_draw()
    pick("worst", None, "yes")
    check(eng.settings["follow_close_worst"] is True and "Chiudo" in d.plan_rows["worst"]["what"].text(), "«close worst entries» con un clic", d.plan_rows["worst"]["what"].text())
    half = d.plan_rows["half"]
    check(not half["more"].isHidden() and half["again"].btns[10].isChecked(), "«take profits»: quanto e ogni quanto")
    half["again"].btns[0].click()
    check(eng.settings["take_again_min"] == 0 and half["again"].btns[0].isChecked(), "lo rifà ogni volta")
    half["pct"].setValue(55)
    half["pct"].editingFinished.emit()
    check(eng.settings["take_percent"] == 55 and not d.has_unsaved(), "quanto chiudere")
    pick("half", None, "no")
    check(half["more"].isHidden() and not eng.settings["follow_partial"], "«Niente»: il resto sparisce")
    pick("half", None, "pct")
    eng.settings.update({"follow_close_worst": False, "take_again_min": 10})
    eng.settings.update({"take_percent": 41})
    d._rules_draw()
    check("41" in half["seg"].btns["pct"].text(), "cambiato da un'altra parte: la pagina si aggiorna da sola")
    eng.settings.update({"take_percent": 30})
    eng.rules.rows = []
    eng.rules.save()
    # 3.92: pagina Regole, le impostazioni scritte a parole
    eng.settings.update({"lot_mode": "fixed", "fixed_lot": 0.02, "trailing_points": 0, "be_on_tp1": False, "follow_breakeven": True,
                         "be_after_points": 0})
    eng.buddy.on, eng.buddy._exe = (lambda: True), ("/finto", 0)
    REPLY = {}

    class Fake:
        def __init__(self, *a):
            pass

        def ask(self, text, _t):
            time.sleep(0.1)
            return json.dumps(REPLY)

        def close(self):
            pass
    eng.buddy.make = Fake
    d = gui.SettingsDialog(win, eng, "Il mio piano")
    d.show()

    def say(text, reply):
        REPLY.clear()
        REPLY.update(reply)
        d.rule_in.setPlainText(text)
        d.btn_rule.click()
        for _ in range(100):
            QTest.qWait(30)
            if not d._rule_busy:
                return
        raise AssertionError("Claude finto non risponde")
    check(not d.bottom.isVisible() and not d.rule_card.isVisible(), "Regole: si conferma con «Sì, va bene», non con Salva")
    say("abbassa il lotto", {"items": [], "say": "Capo, a quanto vuoi portarlo?"})
    check(d.lbl_rule.text() == "A quanto vuoi portarlo?" and not d.rule_card.isVisible(), "se manca qualcosa fa una domanda, senza «capo»", d.lbl_rule.text())
    d.sp_trail.setValue(250)                     # una modifica non ancora salvata nella pagina Trading
    say("usa 0,05 lotti e pareggio al tp2", {"items": [{"set": "fixed_lot", "value": 0.05}, {"set": "be_on_tp1", "value": True},
                                                        {"set": "be_tp_n", "value": 2}]})
    check(d.rule_card.isVisible() and "0,05" in d.lbl_plan.text() and eng.settings["fixed_lot"] == 0.02, "prima fa vedere cosa ha capito", d.lbl_plan.text())
    d.rule_cancel()
    check(eng.settings["fixed_lot"] == 0.02 and not d.rule_card.isVisible(), "Annulla: niente cambia")
    d.btn_rule.click()
    while d._rule_busy:
        QTest.qWait(30)
    d.rule_yes()
    QTest.qWait(50)
    check(eng.settings["fixed_lot"] == 0.05 and eng.settings["be_on_tp1"] and eng.settings["be_tp_n"] == 2 and not eng.settings["follow_breakeven"]
          and eng.settings["trailing_points"] == 0, "col sì cambia, e solo quello")
    check(abs(d.sp_lot.value() - 0.05) < 1e-9 and d.cb_be.currentData() == "tp2" and d.sp_trail.value() == 250,
          "la pagina Trading si aggiorna e tiene le modifiche in corso", (d.sp_lot.value(), d.cb_be.currentData(), d.sp_trail.value()))
    check({k for k, v in d.trading_values().items() if v != d.s.get(k)} <= {"trailing_points", "max_tps"}, "da salvare resta solo la tua modifica")
    say("no high risk", {"items": [{"on": "signal", "if": {"says": {"meaning": "dice che il trade è <rischioso>", "words": ["high risk", "risky"]}}, "do": "skip"}]})
    d.rule_yes()
    QTest.qWait(50)
    check(len(eng.rules.rows) == 3, "lotto e pareggio stanno nell'elenco, ognuno con il suo interruttore", eng.rules.rows)
    check(eng.rules.view()[0]["text"] == "Pareggio da solo al TP2" and "Pareggio" in eng.rules.view()[0]["base"], "il pareggio in una frase", eng.rules.view()[0])
    d._rule_do(lambda: eng.rules.switch(eng.rules.view()[1]["id"], False))
    check(eng.settings["fixed_lot"] == 0.02 and abs(d.sp_lot.value() - 0.02) < 1e-9 and d.sp_trail.value() == 250, "spenta: torna il lotto di base, anche in Trading",
          (eng.settings["fixed_lot"], d.sp_lot.value(), d.sp_trail.value(), eng.rules.view()))
    ANSWER["q"] = QMessageBox.Yes
    for x in eng.rules.view()[:2]:
        d.rule_remove(x)
    QTest.qWait(50)
    sw = d.rule_sw[eng.rules.rows[0]["id"]]
    check(len(eng.rules.rows) == 1 and sw.isChecked(), "una regola nuova compare nell'elenco")
    sw.click()
    check(not eng.rules.active("signal"), "si spegne con l'interruttore")
    ANSWER["q"] = QMessageBox.No
    d.rule_remove(eng.rules.view()[0])
    check(len(eng.rules.rows) == 1, "Togli chiede conferma")
    ANSWER["q"] = QMessageBox.Yes
    d.rule_remove(eng.rules.view()[0])
    check(not eng.rules.rows, "e poi la toglie")
    d.rule_in.setPlainText("una frase a metà")
    d.nav.setCurrentRow(d.PAGES.index("Claude"))
    check(d.bottom.isVisible(), "nelle altre pagine Salva c'è")
    ANSWER["q"] = QMessageBox.No
    d.save()
    check(d.isVisible() and d.PAGES[d.nav.currentRow()] == "Il mio piano" and eng.settings["trailing_points"] == 0, "frase non confermata: avvisa prima di uscire")
    ANSWER["q"] = QMessageBox.Yes
    eng.rules.confirm({"sets": {"fixed_lot": 0.05, "be_tp_n": 2}, "was": {}})        # intanto cambiato dal bot
    d.save()
    check(eng.settings["trailing_points"] == 250 and eng.settings["fixed_lot"] == 0.05 and eng.settings["be_tp_n"] == 2, "Salva non rimette i valori vecchi")
    del eng.buddy.on

    # pagina Claude: di base sempre, si può spegnere; senza Claude Code lo dice
    d = gui.SettingsDialog(win, eng, "Claude")
    d.show()
    QTest.qWait(50)
    check(d.cb_claude.currentData() == "on" and "non trovato" in d.lbl_claude_state.text(), "Claude: stato chiaro",
          d.lbl_claude_state.text())
    d.claude_probe()
    for _ in range(100):
        QTest.qWait(50)
        if d.btn_claude_probe.isEnabled():
            break
    check("non trovato" in d.lbl_claude_probe.text(), "«Prova adesso» senza Claude: spiega", d.lbl_claude_probe.text())
    # diario: voto «Sbagliato» con la correzione → regola; si toglie dalla lista; copia
    e = eng.diary.add(text="Keep taking <b>profits</b>", kind="partial", read="chiusura parziale", why="3 s", did=["chiuso 0.01"],
                      trades=["BUY 0.02 da 2000 (+1.10)"], key=1, edited=False)
    d._diary_tick()
    check(len(d.diary_rows) == len(eng.diary.of_day(eng.diary.days()[0])) and d.diary_rows[0].e["id"] == e["id"],
          "diario: il messaggio nuovo compare da solo")
    row = d.diary_rows[0]
    check(row.note_box.isHidden(), "diario: la correzione appare solo con «Sbagliato»")
    row.b_no.click()
    row.note.setText("non chiudere sotto 2 $")
    eng.diary.add(text="altro", kind="none", read="Nessuna azione")
    d._diary_tick()
    check(d.diary_rows[0] is row and row.note.text() == "non chiudere sotto 2 $", "mentre scrivi il diario non si aggiorna")
    row._vote(False)
    check([r["text"] for r in eng.diary.rules] == ["non chiudere sotto 2 $"] and d.taught_box.count() == 1, "regola creata")
    d._diary_tick()
    check(d.diary_rows[0].e["text"] == "altro", "poi si aggiorna")
    d.sw_diary.setChecked(True)
    check(all(r.e["kind"] not in ("none", "ignore") for r in d.diary_rows), "commenti nascosti")
    d.diary_copy()
    check("SBAGLIATO → non chiudere sotto 2 $" in gui.QApplication.clipboard().text(), "copia per Claude")
    check(not d.has_unsaved(), "il diario si salva da solo")
    d._rule_changed(0, "")
    QTest.qWait(30)
    check(not eng.diary.rules and d.taught_box.count() == 0, "regola tolta dalla lista")
    # messaggi di prima, riletti per prova
    rp = eng.replay
    started = []
    real_start, rp.start = rp.start, lambda n: started.append(n) or "Prima collega Telegram"
    d.cb_past.setCurrentIndex(d.cb_past.findData(50))
    d.btn_past.click()
    check(started == [50] and "collega Telegram" in d.lbl_past.text() and not d.lbl_past.isHidden(), "non può: dice perché")

    def go(n):
        rp.running, rp.done, rp.total, rp.error = True, 0, n, ""
        return ""
    rp.start = go
    d.sw_diary.setChecked(False)
    d.btn_past.click()
    d._diary_tick()
    check(d.btn_past.text() == "Ferma" and d.cb_day.currentText() == "Messaggi di prima" and "0 di 50" in d.lbl_past.text(),
          "mentre rilegge: avanzamento e «Ferma»", (d.btn_past.text(), d.lbl_past.text()))
    e = eng.diary.past_add(t=time.time() - 90000, text="TP1 checkk take profitsss", kind="partial", read="chiusura parziale",
                           why="3 s", did=["Avrebbe fatto: chiusa una parte"], trades=["BUY da 2000, SL 1994"])
    rp.done = 1
    d._diary_tick()
    check([r.e["id"] for r in d.diary_rows] == [e["id"]], "i messaggi riletti compaiono man mano")
    rp.running = False
    d._diary_tick()
    check("Riletti 1" in d.lbl_past.text() and d.btn_past.text() == "Rivedi", "finito: lo dice", d.lbl_past.text())
    d.diary_rows[0].b_no.click()
    d.diary_rows[0].note.setText("se festeggia non chiudere")
    d.diary_rows[0]._vote(False)
    check([r["text"] for r in eng.diary.rules] == ["se festeggia non chiudere"], "si insegna anche da qui")
    d.diary_copy()
    check("niente è stato eseguito" in gui.QApplication.clipboard().text(), "copia: dice che è una prova")
    d.cb_day.setCurrentIndex(0)
    check(all(not r.e.get("past") for r in d.diary_rows), "i messaggi veri restano separati")
    d._rule_changed(0, "")
    QTest.qWait(30)
    rp.start = real_start
    d.cb_claude.setCurrentIndex(d.cb_claude.findData("off"))
    d.sp_claude.setValue(9)
    ANSWER["q"] = QMessageBox.Yes
    d.save()
    check((eng.settings["claude_mode"], eng.settings["claude_timeout"]) == ("off", 9), "Claude: scelte salvate")
    win.update_status(eng.status_snapshot())
    check("Claude" in win.lbl_claude.text() and "Spento" in win.lbl_claude.toolTip(), "Claude in alto nella finestra")
    eng.settings.update({"claude_mode": "on", "claude_timeout": 15})
    # gestione del rischio: spenta di base, si salva quello che scegli
    d = gui.SettingsDialog(win, eng, "Trading")
    check(not d.sw_scale.isChecked() and d.scale_wrap.isHidden() and d.cb_top.currentData() == "off"
          and not d.sw_close_worst.isChecked(), "gestione del rischio spenta di base")
    check(all(f["wrap"].isHidden() for f in d.folds.values()), "i gruppi sono chiusi")
    d.folds["parts"]["head"].click()
    check([k for k, f in d.folds.items() if not f["wrap"].isHidden()] == ["parts"], "con un clic se ne apre uno")
    d._rebuild()
    check([k for k, f in d.folds.items() if not f["wrap"].isHidden()] == ["parts"], "e resta aperto")
    check(not d.sw_add_entry.isChecked() and d.add_wrap.isHidden(), "entrata chiesta dal canale: spenta di base")
    d.sw_add_entry.setChecked(True)
    check(not d.add_wrap.isHidden(), "accesa: si vedono lotto e TP")
    d.sw_add_entry.setChecked(False)
    d.sw_scale.setChecked(True)
    check(not d.scale_wrap.isHidden(), "accesa: si vedono quante, dove e che lotto")
    d.sp_scale_n.setValue(3)
    d.sp_scale_pts.setValue(250)
    d.sp_scale_lot.setValue(50)
    d.cb_top.setCurrentIndex(d.cb_top.findData("back"))
    d.sw_close_worst.setChecked(True)
    check([d.sp_take_lv.value(), d.sp_take_pct.value(), d.cb_take_tp.currentData(), d.sp_take_min.value()] == [1, 30, "far", 10],
          "«prendete profitto»: valori iniziali")
    d.sp_take_lv.setValue(2)
    d.sp_take_pct.setValue(45)
    d.sp_take_min.setValue(0)
    d.cb_take_tp.setCurrentIndex(d.cb_take_tp.findData("near"))
    d.sw_partial.setChecked(False)
    check(d.take_wrap.isHidden(), "«prendete profitto» spento: le sue scelte spariscono")
    d.sw_partial.setChecked(True)
    check(not d.take_wrap.isHidden(), "… acceso: tornano")
    ANSWER["q"] = QMessageBox.Yes
    d.save()
    keys = ("scale_in", "scale_in_count", "scale_in_sl_points", "scale_in_lot_pct", "close_top_mode", "follow_close_worst")
    check([eng.settings[k] for k in keys] == [True, 3, 250, 50, "back", True], "gestione del rischio salvata")
    tk = ("take_levels", "take_percent", "take_tp_first", "take_again_min")
    check([eng.settings[k] for k in tk] == [2, 45, "near", 0], "«prendete profitto»: scelte salvate")
    d = gui.SettingsDialog(win, eng, "Trading")
    check([d.sp_take_lv.value(), d.sp_take_pct.value(), d.cb_take_tp.currentData(), d.sp_take_min.value()] == [2, 45, "near", 0],
          "… e riaprendo si rivedono")
    check(d.sw_scale.isChecked() and d.sp_scale_n.value() == 3 and d.cb_top.currentData() == "back", "riaprendo si rivede")
    d.sw_add_entry.setChecked(True)
    d.sp_zadd_lot.setValue(40)
    check("hustle_min_rr" not in d.trading_values(), "achustle: il rapporto sta solo nelle Regole")
    d.cb_zadd_tp.setCurrentIndex(d.cb_zadd_tp.findData(2))
    d.cb_be.setCurrentIndex(d.cb_be.findData("tp2"))
    d.save()
    check(eng.settings["hustle_min_rr"] == 0, "e parte spento")
    zk = ("follow_add_entry", "zone_add_lot_pct", "zone_add_tp", "be_tp_n", "be_on_tp1", "follow_breakeven", "be_after_points")
    check([eng.settings[k] for k in zk] == [True, 40, 2, 2, True, False, 0], "entrata del canale e pareggio al TP2: salvati")
    keys += zk
    d = gui.SettingsDialog(win, eng, "Trading")
    check(d.sw_add_entry.isChecked() and d.cb_zadd_tp.currentData() == 2 and d.cb_be.currentData() == "tp2", "riaprendo si rivedono")
    d.reject()
    eng.settings.update({k: gui_defaults[k] for k in keys})

    # ---------------------------------------------------- 3c) cestino accanto al nome
    VIP, FX, AMICI = CHATS[0][0], CHATS[1][0], CHATS[2][0]
    check(not hasattr(d, "btn_signals") and not hasattr(d, "btn_edit_list") and not hasattr(eng, "tg_signal_chats"),
          "tolta la funzione «solo canali con segnali»")
    d = gui.SettingsDialog(win, eng, "Telegram")
    d.show()
    QTest.qWait(200)

    def r_(cid):
        return next(r for r in d.rows if r.cid == cid)

    def vis():
        return {c: r_(c).isVisible() for c, _ in CHATS}
    check(all(r.trash.isVisible() for r in d.rows) and not d.btn_restore.isVisible(), "cestino su ogni canale")
    row_fx = r_(FX)
    check(row_fx.trash.geometry().left() - row_fx.lbl.geometry().right() < 30, "cestino di fianco al nome",
          (row_fx.lbl.geometry(), row_fx.trash.geometry()))
    for r in d.rows:
        r.switch.setChecked(r.cid == VIP)
    copy_before = eng.settings["tg_channels"]
    ANSWER["q"] = QMessageBox.No             # canale non in Copia: nessuna domanda, si toglie subito
    QTest.mouseClick(r_(FX).trash, Qt.LeftButton)
    ANSWER["q"] = QMessageBox.Yes
    check(vis() == {VIP: True, FX: False, AMICI: True} and eng.settings["removed_chats"] == [FX], "canale tolto", vis())
    check(eng.settings["tg_channels"] == copy_before, "il cestino non tocca la copia degli altri canali", (copy_before, eng.settings["tg_channels"]))
    check(d.btn_restore.isVisible() and "(1)" in d.btn_restore.text(), "«Ripristina tolti (1)»", d.btn_restore.text())
    # canale in Copia: chiede conferma
    r_(AMICI).switch.setChecked(True)
    ANSWER["q"] = QMessageBox.No
    QTest.mouseClick(r_(AMICI).trash, Qt.LeftButton)
    check(r_(AMICI).isVisible() and r_(AMICI).isChecked(), "canale in Copia: con «No» resta")
    ANSWER["q"] = QMessageBox.Yes
    QTest.mouseClick(r_(AMICI).trash, Qt.LeftButton)
    check(not r_(AMICI).isVisible() and not r_(AMICI).isChecked() and
          all(c["id"] != AMICI for c in eng.settings["tg_channels"]), "con «Sì» tolto e spenta la copia")
    d.ed_filter.setText("o")
    check(vis() == {VIP: True, FX: False, AMICI: False}, "la ricerca non fa ricomparire i tolti", vis())
    d.ed_filter.setText("")
    d.reject()
    d = gui.SettingsDialog(win, eng, "Telegram")
    d.show()
    QTest.qWait(200)
    d.load_channels()                     # anche «Aggiorna elenco» non li rimette
    check(vis() == {VIP: True, FX: False, AMICI: False}, "riaprendo restano tolti", vis())
    d.resize(940, 660)
    QTest.qWait(50)
    d.grab().save(str(TMP / "cestino.png"))
    for head, sw in zip(d.col_heads, (r_(VIP).switch,)):
        need = head.fontMetrics().horizontalAdvance(head.text()) + 6
        hc = head.mapTo(d, head.rect().center()).x()
        sc = sw.mapTo(d, sw.rect().center()).x()
        check(need <= head.width() and abs(hc - sc) <= 2, f"intestazione {head.text()} intera e centrata",
              (need, head.width(), hc, sc))
    d.btn_restore.click()
    check(all(vis().values()) and eng.settings["removed_chats"] == [] and not d.btn_restore.isVisible(),
          "«Ripristina» li rimette tutti")
    for r in d.rows:
        r.switch.setChecked(r.cid == AMICI)        # come prima: solo «Gruppo Amici» in Copia
    before = eng.settings.get()
    d.save()
    check({k for k in before if before[k] != eng.settings.get()[k]} == set(), "salvare non cambia niente")

    # ---------------------------------------------------- 3b) cartelle: Base e una per canale, con le impostazioni da incollare
    two = [{"id": VIP, "name": "Segnali VIP & Gold"}, {"id": AMICI, "name": "Gruppo Amici"}]
    keep = eng.settings.get()
    rows0 = list(eng.rules.rows)
    eng.settings.update({"tg_channels": two, "fixed_lot": 0.02, "lot_mode": "fixed", "max_tps": 3, "tp_pick": []})
    d = gui.SettingsDialog(win, eng, "Trading")
    d.show()
    V, G = str(VIP), str(AMICI)
    check(list(d.folder_btns) == [None, V, G] and d.folder_btns[None].isChecked() and not d.folds["mode"]["card"].isHidden(), "tre cartelle, aperta la Base")
    d.sp_trail.setValue(333)                          # modifica nella Base non ancora salvata
    d.folder_btns[V].click()
    check(d.folder == V and d.folder_btns[V].isChecked() and not d.sp_maxpos.isVisible() and not d.sw_dry.isVisible() and d.sp_trail.value() == 333
          and "tutto come per gli altri" in d.lbl_folder.text() and not d.channel_changes(), "cartella del canale: parte dalla Base", (d.lbl_folder.text(), d.channel_changes()))
    d.sp_lot.setValue(0.07)
    d.folder_btns[G].click()
    check(abs(d.sp_lot.value() - 0.02) < 1e-9, "l'altro canale non cambia")
    d.folder_btns[V].click()
    check(abs(d.sp_lot.value() - 0.07) < 1e-9 and d.has_unsaved(), "tornando le modifiche ci sono ancora")
    shot = d.grab()
    shot.save(str(TMP / "cartelle.png"))
    d.save()
    check(set(eng.settings["channel_sets"]) == {V} and eng.settings["fixed_lot"] == 0.02 and eng.settings["trailing_points"] == 333
          and eng.settings_for(VIP)["fixed_lot"] == 0.07 and eng.settings_for(AMICI)["fixed_lot"] == 0.02 and eng.settings_for(VIP)["trailing_points"] == 333,
          "Salva: ognuno le sue, e quello che non tocchi segue la Base", eng.settings["channel_sets"])
    d = gui.SettingsDialog(win, eng, "Trading")
    d.show()
    d.open_folder(V)
    check("0,07" in d.lbl_folder.text() and not d.has_unsaved(), "si vede cosa ha di diverso", d.lbl_folder.text())
    d.sp_take_pct.setValue(44)
    QApplication.clipboard().setText("niente")
    d.pack_paste()
    check("Negli appunti" in d.lbl_pack.text() and d.sp_take_pct.value() == 44, "appunti sbagliati: lo dice e basta")
    QApplication.clipboard().setText('ecco: {"items": [{"set": "fixed_lot", "value": 0.01}, {"set": "tp_pick", "value": [1, 2]}, {"on": "price", "at": {"tp": 1}, "do": "breakeven"}]}')
    ANSWER["q"] = QMessageBox.No
    d.pack_paste()
    check(eng.settings_for(VIP)["fixed_lot"] == 0.07, "col no non cambia niente")
    ANSWER["q"] = QMessageBox.Yes
    d.pack_paste()
    check(eng.settings_for(VIP)["fixed_lot"] == 0.01 and eng.settings_for(VIP)["tp_pick"] == [1, 2] and eng.settings["fixed_lot"] == 0.02 and "Fatto" in d.lbl_pack.text()
          and abs(d.sp_lot.value() - 0.01) < 1e-9 and d.sp_take_pct.value() == 44 and "take_percent" not in eng.settings["channel_sets"][V] and d.has_unsaved(),
          "incollato: vale subito solo lì, e quello che stavi cambiando resta da salvare", (eng.settings["channel_sets"], d.lbl_pack.text()))
    check("Segnali VIP & Gold" in eng.rules.view()[-1]["text"] and "Regole solo sue: 1" in d.lbl_folder.text(), "la regola sta anche in Regole", eng.rules.view())
    d.pack_copy()
    g = QApplication.clipboard().text()
    check("fixed_lot" in g and "999" not in g and "allow_real" not in g and "Segnali VIP & Gold" in g, "Copia per Claude: niente dati del conto")
    d.folder_btns[None].click()
    QApplication.clipboard().setText('{"items": [{"set": "take_percent", "value": 61}]}')
    d.sp_trail.setValue(222)
    d.pack_paste()
    check(eng.settings["take_percent"] == 61 and d.sp_take_pct.value() == 61 and d.sp_trail.value() == 222 and eng.settings["trailing_points"] == 333, "nella Base: vale per tutti")
    d._story_toggle()
    check(list(d._story_btns) == [V, G] and d._story_btns[V].isChecked() and "al massimo" not in d.lbl_story.text() and "Apro 2 operazioni da 0,01: TP1 (4416), TP2 (4422)" in d.lbl_story.text(),
          "«Cosa farebbe»: una cartella per canale, con le sue impostazioni", d.lbl_story.text()[:400])
    d._story_btns[G].click()
    check("da 0,02" in d.lbl_story.text() and d._story_btns[G].isChecked(), "l'altro canale con le sue", d.lbl_story.text()[:400])
    d._story_btns[V].click()
    d.nav.setCurrentRow(0)
    d.resize(940, 1500)
    QTest.qWait(80)
    d.grab().save(str(TMP / "racconto.png"))
    d.nav.setCurrentRow(d.PAGES.index("Trading"))
    d.folder_btns[V].click()
    d.folder_reset()
    d._rules_draw()
    check("da 0,02" in d.lbl_story.text(), "cambi un'impostazione: cambia il racconto", d.lbl_story.text()[:400])
    check(eng.settings["channel_sets"] == {} and abs(d.sp_lot.value() - 0.02) < 1e-9 and not d.channel_changes(), "torna come la Base")
    d._took({"fixed_lot": 0.02})
    check(d.folder == V, "una regola a parole non chiude la cartella")
    d.reject()
    eng.rules.rows[:] = rows0
    eng.rules.save()
    eng.settings.update(keep)

    # ---------------------------------------------------- 4) MetaTrader: installa il ponte
    experts = TMP / "home/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/Program Files/MetaTrader 5/MQL5/Experts"
    experts.mkdir(parents=True)
    common = TMP / "home/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/users/user/AppData/Roaming/MetaQuotes/Terminal/Common/Files"
    common.mkdir(parents=True)
    d = gui.SettingsDialog(win, eng, "MetaTrader")
    d.install_bridge()
    check((experts / "TelegramBridge.mq5").exists(), "installa il ponte")
    check(eng.bridge is not None and "Ponte non attivo" in d.lbl_mt5_state.text(), "MetaTrader trovato, ponte non attivo")
    (eng.bridge.dir / "state.txt").write_text("account|999|0|5000.00|5100.00|EUR|4000.00|Demo\r\ntime|x\r\n")
    QTest.qWait(1300)
    d._refresh_mt5_state()
    check("Collegato" in d.lbl_mt5_state.text() and "999" in d.lbl_mt5_detail.text(), "ponte collegato", (d.lbl_mt5_state.text(), d.lbl_mt5_detail.text(), eng.status_snapshot()["mt5"], eng.bridge.state_age(), eng.state))
    d.reject()

    # ---------------------------------------------------- 5) prova messaggio
    d = gui.SettingsDialog(win, eng, "Prova un messaggio")
    d.test_in.setPlainText("XAUUSD BUY 2350\nSL 2340\nTP1 2355\nTP2 2360")
    d.run_test()
    check("SEGNALE BUY" in d.test_out.text() and "Verrebbe inviato" in d.test_out.text(), "prova un messaggio", d.test_out.text())
    d.test_in.setPlainText("")
    d.run_test()
    check("riquadro è vuoto" in d.test_out.text(), "prova: riquadro vuoto, lo dice", d.test_out.text())
    d.test_in.setPlainText("Close half now")
    d.run_test()
    check("Cosa farebbe:" in d.test_out.text() and "Trade d'esempio" in d.test_out.text(), "prova: un messaggio su un trade aperto", d.test_out.text())
    d.reject()

    # ---------------------------------------------------- 5a) notifiche su Telegram
    tok = "123456789:ABCdefGhIJKlmNoPQRstuVWXyz_0123456"
    sent = []

    def fake_post(token, method, data, timeout=15):
        if method == "getMe":
            return {"ok": token == tok, "result": {"username": "mio_bot"}}
        if method == "getUpdates":
            return {"ok": True, "result": [{"message": {"chat": {"id": 77, "type": "private"}}}]}
        sent.append(data)
        return {"ok": True}
    eng.notifier.post = fake_post
    eng.tg_authorized_saved = eng.tg_authorized
    d = gui.SettingsDialog(win, eng, "Notifiche")
    d.show()
    check(d.stack.currentIndex() == d.PAGES.index("Notifiche") and "Non collegato" in d.lbl_notify_state.text(),
          "pagina Notifiche, non collegato")
    check(not d.btn_n_test.isEnabled(), "riepilogo disattivato finché non è collegato")
    d.ed_bot.setText("sbagliato")
    d.notify_connect()
    check(MSGS and MSGS[-1][0] == "warn" and not eng.settings["notify_enabled"], "codice non valido: avviso")
    d.ed_bot.setText(tok)
    d.notify_connect()
    check(eng.settings["notify_enabled"] and eng.settings["notify_chat_id"] and "attive" in d.lbl_notify_state.text(),
          "bot collegato dalla pagina", (eng.settings["notify_chat_id"], d.lbl_notify_state.text()))
    check(sent and "Notifiche collegate" in sent[-1]["text"], "messaggio di prova")
    d.sw_n_close.setChecked(False)
    d.tm_sum.setTime(QTime(21, 30))
    check(eng.settings["notify_close"] is False and eng.settings["notify_summary_time"] == "21:30",
          "scelte delle notifiche salvate subito")
    d.sw_n_close.setChecked(True)
    before = eng.settings.get()
    d.save()
    check({k for k in before if before[k] != eng.settings.get()[k]} == set(), "salvare non cambia le notifiche")
    d = gui.SettingsDialog(win, eng, "Notifiche")
    ANSWER["q"] = QMessageBox.Yes
    d.notify_disconnect()
    check(not eng.settings["notify_enabled"] and "Non collegato" in d.lbl_notify_state.text(), "«Scollega»")
    d.reject()

    # ---------------------------------------------------- 5b) tutto in un'unica finestra, con «← Indietro»
    tops = lambda: [w for w in QApplication.topLevelWidgets() if w.isVisible()]  # noqa: E731
    n_top = len(tops())
    v = win.open_settings("Trading")
    QTest.qWait(100)
    check(win.pages.currentWidget() is v and v.isVisible() and len(tops()) == n_top,
          "Impostazioni dentro la finestra dell'app, nessuna finestra nuova")
    check(v.btn_back.isVisible() and v.btn_back.text().startswith("←"), "freccia «← Indietro»")
    check(win.open_settings("MetaTrader") is v and v.PAGES[v.nav.currentRow()] == "MetaTrader", "si riapre la stessa pagina")
    v.btn_back.click()
    QTest.qWait(100)
    check(win.pages.currentWidget() is win.home and win.settings_view is None, "«← Indietro» torna alla schermata principale")
    # modifiche non salvate: chiede cosa fare
    old_max = eng.settings["max_open_trades"]
    v = win.open_settings("Trading")
    v.sp_maxpos.setValue(old_max + 3)
    ANSWER["q"] = QMessageBox.Cancel
    v.btn_back.click()
    check(win.pages.currentWidget() is v, "«Annulla»: resta nelle impostazioni")
    ANSWER["q"] = QMessageBox.Discard
    v.btn_back.click()
    QTest.qWait(50)
    check(win.pages.currentWidget() is win.home and eng.settings["max_open_trades"] == old_max, "«Non salvare»: niente cambia")
    v = win.open_settings("Trading")
    v.sp_maxpos.setValue(old_max + 3)
    ANSWER["q"] = QMessageBox.Save
    v.btn_back.click()
    QTest.qWait(50)
    check(win.pages.currentWidget() is win.home and eng.settings["max_open_trades"] == old_max + 3, "«Salva»: salvato e torna indietro")
    v = win.open_settings("Trading")
    v.sp_maxpos.setValue(old_max)
    ANSWER["q"] = QMessageBox.Yes
    v.save()
    QTest.qWait(50)
    check(win.pages.currentWidget() is win.home and eng.settings["max_open_trades"] == old_max, "«Salva» in basso torna indietro")
    v = win.open_settings("Telegram")
    ANSWER["q"] = QMessageBox.Cancel
    v.btn_back.click()
    QTest.qWait(50)
    check(win.pages.currentWidget() is win.home, "senza modifiche torna indietro senza domande")
    ANSWER["q"] = QMessageBox.Yes

    # ---------------------------------------------------- 6) finestra principale
    win.update_status(eng.status_snapshot())
    check("1 canale" in win.lbl_tg.text() and "MetaTrader" in win.lbl_mt5.text(), "stato in alto")
    check("Demo 999" in win.lbl_acc.text(), "conto in alto", win.lbl_acc.text())
    check(win.setup_box.isHidden(), "riquadro configurazione nascosto quando tutto è collegato")
    win.toggle_pause()
    check(eng.settings["paused"] and "pausa" in win.lbl_mode.text().lower(), "pausa")
    win.toggle_pause()
    check(not eng.settings["paused"], "riprendi")
    fake_pos = [{"ticket": 1, "symbol": "XAUUSD", "side": "buy", "volume": 0.01, "price_open": 2000.0, "sl": 1990.0,
                 "tp": 2010.0, "profit": 3.5, "magic": 770077, "comment": "TG#1", "price_current": 2003.5}]
    win.update_status(dict(eng.status_snapshot(), positions=fake_pos))
    card = next(iter(win.cards.values()), None)
    check(len(win.cards) == 1 and win.empty_lbl.isHidden() and card.pl.text().startswith("+3.50") and card.tickets == [1]
          and card.side.text() == "BUY", "una scheda per il segnale aperto", card and card.pl.text())
    tr = card.track.d
    check((tr["sl"], tr["entry"], tr["price"], tr["tps"]) == (1990.0, 2000.0, 2003.5, [2010.0]), "barra: SL, entrata, prezzo, TP", tr)
    sent = []
    keep_btn, win.do_button = win.do_button, lambda *a: sent.append(a)
    ANSWER["q"] = QMessageBox.No
    win._card_action("close", [1])
    check(not sent, "«Chiudi» della scheda chiede conferma")
    ANSWER["q"] = QMessageBox.Yes
    for a in ("close", "close50", "breakeven"):
        win._card_action(a, [1])
    check(sent == [("close", [1], 100), ("close", [1], 50), ("breakeven", [1], 100)], "pulsanti: solo quel segnale", sent)
    win.do_button = keep_btn
    win.update_status(dict(eng.status_snapshot(), positions=[]))
    check(not win.cards and not win.empty_lbl.isHidden(), "operazione chiusa: la scheda sparisce")
    win.update_status(dict(eng.status_snapshot(), positions=fake_pos))
    win.do_button("close", None, 100)
    check("→" in win.log.toPlainText(), "pulsanti operazioni")
    win.show_update({"version": "9.9", "notes": "Novità di prova"})
    check(win.update_box.isVisible() and "9.9" in win.update_lbl.text(), "avviso aggiornamento")

    # screenshot per controllo visivo
    win.update_status(dict(eng.status_snapshot(), positions=fake_pos, today_pl=12.4))
    win.resize(1240, 760)
    QTest.qWait(100)
    win.grab().save(str(TMP / "main.png"))
    for page in gui.SettingsDialog.PAGES:
        d = gui.SettingsDialog(win, eng, page)
        d.resize(940, 660)
        d.show()
        QTest.qWait(100)
        d.grab().save(str(TMP / f"set_{page.split()[0]}.png"))
        if page == "Trading":
            sc = d.stack.currentWidget()
            sc.verticalScrollBar().setValue(sc.verticalScrollBar().maximum() // 2 + 150)
            QTest.qWait(100)
            d.grab().save(str(TMP / "set_Trading_entrata.png"))
        d.reject()
    print(f"TUTTI I {len(PASSED)} TEST DELL'INTERFACCIA SUPERATI")
    print("screenshot:", TMP)
    json.dumps(eng.status_snapshot(), default=str)
    os._exit(0)


if __name__ == "__main__":
    main()
