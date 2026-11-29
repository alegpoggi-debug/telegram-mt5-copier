"""Assistente su Telegram: il bot delle notifiche risponde quando gli scrivi.

Capisce richieste scritte normalmente in italiano: resoconti (oggi, ieri, settimana, mese), operazioni aperte,
foto del grafico di un'operazione, conto, stato del programma, storico. Può anche chiudere operazioni,
metterle a pareggio e mettere in pausa la copia, ma sempre e solo dopo una conferma con un pulsante.
Risponde soltanto alla chat collegata nelle Impostazioni: nessun altro può usarlo.
Nessun servizio esterno oltre a Telegram: tutto gira nel programma.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import html
import json
import logging
import random
import re
import time
import unicodedata
import urllib.request
import uuid

from .notifier import API, money, num, price, quote

log = logging.getLogger(__name__)
CONFIRM_TTL = 180           # secondi di validità di un pulsante di conferma

MENU = {"keyboard": [["📊 Oggi", "📅 Settimana", "🗓 Mese"],
                     ["📂 Aperte", "📈 Ultima operazione", "💰 Conto"],
                     ["⏸ Pausa", "▶️ Riprendi", "❓ Aiuto"]],
        "resize_keyboard": True, "is_persistent": True}

HELP = ("Puoi scrivermi normalmente, per esempio:\n"
        "• «com'è andata oggi?» · «resoconto della settimana»\n"
        "• «operazioni aperte» · «quanto ho sul conto?»\n"
        "• «fammi vedere l'ultima operazione» · «grafico dell'oro»\n"
        "• «ultime operazioni chiuse» · «tutto ok?»\n"
        "• «chiudi tutto» · «chiudi metà oro» · «metti a pareggio» · «pausa» · «riprendi»\n\n"
        "Prima di chiudere o mettere in pausa ti chiedo sempre conferma con un pulsante.")


def _post_photo(token: str, chat_id: str, png: bytes, caption: str, markup: dict | None = None,
                timeout: float = 40) -> dict:
    """Manda un'immagine (multipart/form-data, senza librerie esterne)."""
    b = uuid.uuid4().hex
    parts = []
    fields = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"}
    if markup:
        fields["reply_markup"] = json.dumps(markup)
    for k, v in fields.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="grafico.png"\r\n'
                 f'Content-Type: image/png\r\n\r\n'.encode() + png + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    req = urllib.request.Request(f"{API}/bot{token}/sendPhoto", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


# ============================================================================ capire la richiesta
def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", (text or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace("'", " ").replace("’", " ")
    return re.sub(r"[^\w%#.]+", " ", t).strip()


def _has(t: str, pattern: str) -> bool:
    return re.search(pattern, t) is not None


def understand(text: str) -> str:
    """Che cosa vuole l'utente. Ritorna il nome dell'azione."""
    t = norm(text)
    if not t:
        return "help"
    if _has(t, r"\b(chiudi|chiudere|chiudile|chiudila|chiudilo|chiudimele|chiudimi|close)\b"):
        return "close"
    if _has(t, r"\b(metti|porta|portale|portala|sposta|fai|mettile|mettila)\b.*\b(pareggio|break ?even|be)\b") \
            or _has(t, r"^(a )?(pareggio|break ?even)\b"):
        return "breakeven"
    if _has(t, r"\b(pausa|fermati|ferma|sospendi|stoppa)\b") or _has(t, r"\bstop\b(?! ?loss)"):
        return "pause"
    if _has(t, r"\b(riprendi|riparti|riattiva|ricomincia|continua|sblocca)\b"):
        return "resume"
    if _has(t, r"\b(foto|grafico|grafici|immagine|screenshot|screen|chart|candele)\b") \
            or _has(t, r"\b(ultim[ao]|quell[ao]) (operazione|trade|posizione)\b") \
            or (_has(t, r"\b(vedere|mostra\w*|vedi)\b") and _has(t, r"#?\d{4,}")):
        return "chart"
    if _has(t, r"\b(saldo|conto|equity|margine|capitale|soldi|patrimonio)\b"):
        return "account"
    if _has(t, r"\b(storico|ultime|chiuse|chiusi|chiusa|chiuso)\b") and not _has(t, r"\b(oggi|ieri|settiman\w*|mese|anno)\b"):
        return "history"
    if _has(t, r"\b(aperte|aperta|aperti|in corso|posizioni|pendenti|ordini|attive)\b") and not _has(t, r"\bho aperto\b"):
        return "positions"
    if _has(t, r"\b(resoconto|riepilogo|report|bilancio|risultat\w*|guadagn\w*|profitt\w*|pers[oaie]|vint[oaie]|"
               r"andando|andata|andato|andate|quanto|statistic\w*|oggi|ieri|settiman\w*|mese|anno|giorni|ho fatto)\b"):
        return "report"
    if _has(t, r"\b(stato|funzion\w*|acces[oa]|attivo|collegat\w*|online|ci sei|tutto ok|tutto bene)\b"):
        return "status"
    if _has(t, r"\b(ciao|salve|buongiorno|buonasera|hey|ehi|start|menu|aiuto|help|comandi|sai fare|cosa fai)\b"):
        return "help"
    if _has(t, r"\b(grazie|grz|perfetto|ottimo|top|bravo|gentile)\b"):
        return "thanks"
    return "unknown"


def period(text: str) -> tuple[str, int, int]:
    """(etichetta, giorni da oggi all'inizio, giorni da oggi alla fine). Oggi = (…, 0, -1)."""
    t = norm(text)
    m = re.search(r"\bultim[ie] (\d{1,3}) giorni\b", t)
    if m:
        n = max(1, int(m.group(1)))
        return f"degli ultimi {n} giorni", n - 1, -1
    if _has(t, r"\bieri\b"):
        return "di ieri", 1, 0
    if _has(t, r"\bsettiman\w*\b"):
        return "della settimana (ultimi 7 giorni)", 6, -1
    if _has(t, r"\bmese\b|\bmensile\b|\b30 giorni\b"):
        return "del mese (ultimi 30 giorni)", 29, -1
    if _has(t, r"\banno\b"):
        return "dell'anno (ultimi 365 giorni)", 364, -1
    return "di oggi", 0, -1


def _base(sym: str) -> str:
    return re.sub(r"[^a-z]", "", sym.lower().split(".")[0])


def match_symbols(text: str, symbols) -> set:
    """Simboli nominati nel messaggio (es. «oro», «gold», «xau», «eurusd»)."""
    words = set(norm(text).split())
    out = set()
    for s in symbols:
        b = _base(s)
        names = {b}
        if b.startswith("xau") or b.startswith("gold"):
            names |= {"oro", "gold", "xau", "xauusd"}
        if b.startswith("xag"):
            names |= {"argento", "silver", "xag"}
        if len(b) >= 6:
            names.add(b[:6])
        if words & names:
            out.add(s)
    return out


def tickets_in(text: str) -> list[int]:
    return [int(x) for x in re.findall(r"#?\b(\d{4,})\b", norm(text))]


def _when(t: int) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%d/%m %H:%M") if t else "–"


# ============================================================================ assistente
class Assistant:
    def __init__(self, engine):
        self.engine = engine
        self.renderer = None            # disegna il grafico come immagine (lo collega la finestra dell'app)
        self.post_photo = _post_photo   # sostituibile nei test
        self.pending: dict[str, dict] = {}
        self.offset = None
        self._token = None
        self.started = time.time()

    @property
    def n(self):
        return self.engine.notifier

    def active(self, s=None) -> bool:
        s = s or self.engine.settings.get()
        return self.n.ready(s) and bool(s.get("notify_chat", True))

    # ------------------------------------------------------------ ascolto dei messaggi
    async def run(self):
        """Aspetta i messaggi che scrivi al bot (attesa lunga di Telegram: niente consumo inutile)."""
        while True:
            try:
                got = await self.poll()
            except Exception:       # noqa: BLE001 - l'assistente non deve mai fermare il programma
                log.exception("assistente")
                got = None
            if got is None:
                await asyncio.sleep(5)

    async def poll(self, wait: int = 25):
        """Un giro di ascolto. Ritorna il numero di messaggi gestiti, None se non attivo o in errore."""
        s = self.engine.settings.get()
        if not self.active(s):
            return None
        token = s["notify_bot_token"]
        if token != self._token:
            self._token, self.offset = token, None
        data = {"timeout": wait, "allowed_updates": json.dumps(["message", "callback_query"])}
        if self.offset is not None:
            data["offset"] = self.offset
        try:
            res = await asyncio.to_thread(self.n.post, token, "getUpdates", data, wait + 10)
        except Exception as e:      # noqa: BLE001 - rete assente: si riprova
            log.info("assistente: %s", e)
            return None
        if not res.get("ok"):
            return None
        done = 0
        for u in res.get("result", []):
            self.offset = u["update_id"] + 1
            try:
                await self.handle(u, s)
                done += 1
            except Exception:       # noqa: BLE001
                log.exception("assistente: messaggio")
        return done

    async def handle(self, u: dict, s: dict):
        mine = str(s.get("notify_chat_id", ""))
        if "callback_query" in u:
            q = u["callback_query"]
            chat = str(((q.get("message") or {}).get("chat") or {}).get("id", ""))
            if chat != mine:
                return
            await self._api("answerCallbackQuery", {"callback_query_id": q["id"]})
            await self.on_button(q.get("data", ""), (q.get("message") or {}).get("message_id"))
            return
        m = u.get("message") or {}
        if str((m.get("chat") or {}).get("id", "")) != mine:
            return                  # bot privato: risponde solo a te
        if m.get("date") and m["date"] < self.started - 120:
            return                  # messaggi vecchi (scritti mentre il programma era chiuso)
        text = m.get("text") or ""
        await self.on_text(text)

    # ------------------------------------------------------------ invio
    async def _api(self, method: str, data: dict) -> dict:
        s = self.engine.settings.get()
        try:
            return await asyncio.to_thread(self.n.post, s["notify_bot_token"], method, data)
        except Exception as e:      # noqa: BLE001
            log.warning("assistente %s: %s", method, e)
            return {}

    async def say(self, text: str, markup: dict | None = None) -> dict:
        s = self.engine.settings.get()
        data = {"chat_id": s["notify_chat_id"], "text": text[:4000], "parse_mode": "HTML",
                "disable_web_page_preview": "true"}
        if markup:
            data["reply_markup"] = json.dumps(markup)
        return await self._api("sendMessage", data)

    async def typing(self, action="typing"):
        s = self.engine.settings.get()
        await self._api("sendChatAction", {"chat_id": s["notify_chat_id"], "action": action})

    async def edit(self, message_id, text: str):
        s = self.engine.settings.get()
        if message_id is None:
            await self.say(text)
            return
        await self._api("editMessageText", {"chat_id": s["notify_chat_id"], "message_id": message_id,
                                            "text": text[:4000], "parse_mode": "HTML"})

    # ------------------------------------------------------------ dati
    def _ccy(self) -> str:
        return ((self.engine.state or {}).get("account") or {}).get("currency", "EUR")

    def _mt5(self) -> str | None:
        eng = self.engine
        if eng.bridge is None or not eng.mt5_connected():
            return ("⚠️ MetaTrader non è collegato in questo momento, quindi non riesco a leggere i dati. "
                    "Controlla che sia aperto con TelegramBridge sul grafico e Algo Trading acceso.")
        return None

    def _channel(self, pos: int, comment: str = "") -> str:
        db = self.engine.db
        k = db.key_for(pos, comment)
        sig = db.get(k) if k else None
        return (sig or {}).get("channel", "")

    def _signal(self, pos: int, comment: str = "") -> dict:
        db = self.engine.db
        k = db.key_for(pos, comment)
        return (db.get(k) if k else None) or {}

    async def _deals(self, days: int):
        from .chart import fetch, parse_deals
        text, err, now = await fetch(self.engine.bridge, {"action": "HISTORY", "days": max(1, days)})
        if err:
            raise RuntimeError(err)
        return parse_deals(text or ""), now

    def _ours(self, deals):
        magic = int(self.engine.settings["magic"])
        mine = {d["pos"] for d in deals if d["entry"] == 0 and (d["magic"] == magic or d["comment"].startswith("TG#"))}
        return [d for d in deals if d["pos"] in mine]

    # ------------------------------------------------------------ risposte
    async def on_text(self, text: str):
        what = understand(text)
        handler = getattr(self, f"do_{what}")
        await handler(text)

    async def do_help(self, _text):
        await self.say("👋 <b>Ciao! Sono l'assistente del tuo Copier.</b>\n" + HELP, MENU)

    async def do_thanks(self, _text):
        await self.say(random.choice(["Figurati! 😊", "Di nulla, sono qui 👌", "Quando vuoi! 🙌"]))

    async def do_unknown(self, _text):
        await self.say("🤔 Non sono sicuro di aver capito.\n\n" + HELP, MENU)

    async def do_status(self, _text):
        st = self.engine.status_snapshot()
        ok = "✅"
        lines = ["🩺 <b>Stato del programma</b>",
                 f"{ok if st['telegram'] else '⚠️'} Telegram: " + (
                     f"in ascolto su {len(st['channels'])} {'canale' if len(st['channels']) == 1 else 'canali'}"
                     if st["telegram"] else "non collegato"),
                 f"{ok if st['mt5'] else '⚠️'} MetaTrader: {'collegato' if st['mt5'] else 'non collegato'}",
                 ("⏸ Copia dei segnali in <b>pausa</b>" if st["paused"] else "▶️ Copia dei segnali attiva"),
                 ("🧪 Modalità prova: legge i segnali ma non apre ordini" if st["dry_run"] else "💼 Modalità reale")]
        lines.append(f"📂 Operazioni aperte: {len(st['positions'])} · ordini in attesa: {len(st['orders'])}")
        if st["telegram"] and st["mt5"] and not st["paused"]:
            lines.append("\nTutto a posto 👌")
        await self.say("\n".join(lines))

    async def do_account(self, _text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        st = self.engine.status_snapshot()
        acc = st["account"] or {}
        ccy = acc.get("currency", "EUR")
        kind = {0: "Demo", 1: "Gara", 2: "Reale"}.get(acc.get("trade_mode"), "")
        floating = sum(float(p.get("profit") or 0) for p in st["positions"])
        lines = [f"💰 <b>Conto {kind} {html.escape(str(acc.get('login', '')))}</b>",
                 f"Patrimonio (equity): <b>{num(acc.get('equity', 0))} {ccy}</b>",
                 f"Saldo: {num(acc.get('balance', 0))} {ccy}",
                 f"Margine libero: {num(acc.get('free_margin', 0))} {ccy}"]
        if st["today_pl"] is not None:
            lines.append(f"Oggi: <b>{money(st['today_pl'], ccy)}</b>")
        lines.append(f"Operazioni aperte: {len(st['positions'])}"
                     + (f" · in corso {money(floating, ccy)}" if st["positions"] else ""))
        await self.say("\n".join(lines))

    async def do_report(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        label, back, fwd = period(text)
        deals, now = await self._deals(back + 2)
        deals = self._ours(deals)
        midnight = (now // 86400 * 86400) if now else int(time.time()) // 86400 * 86400
        start = midnight - back * 86400
        end = midnight + 86400 if fwd == -1 else midnight - fwd * 86400
        open_now = {p["ticket"] for p in self.engine.my_positions()}
        by_pos: dict = {}
        for d in deals:
            by_pos.setdefault(d["pos"], []).append(d)
        opened = sum(1 for ds in by_pos.values() if any(x["entry"] == 0 and start <= x["time"] < end for x in ds))
        closed = []
        for pos, ds in by_pos.items():
            exits = [x for x in ds if x["entry"] in (1, 2, 3)]
            if pos in open_now or not exits or not (start <= exits[-1]["time"] < end):
                continue
            first = min((x for x in ds if x["entry"] == 0), key=lambda x: x["time"], default=ds[0])
            closed.append({"pos": pos, "profit": sum(x["profit"] for x in ds), "symbol": first["symbol"],
                           "side": "BUY" if first["type"] == 0 else "SELL", "channel": self._channel(pos, first["comment"]),
                           "time": exits[-1]["time"]})
        ccy = self._ccy()
        tot = sum(c["profit"] for c in closed)
        wins = [c for c in closed if c["profit"] > 0.005]
        losses = [c for c in closed if c["profit"] < -0.005]
        lines = [f"📊 <b>Resoconto {label}</b>"]
        if not closed and not opened:
            lines.append("Nessuna operazione in questo periodo.")
        else:
            lines.append(f"Operazioni aperte: {opened} · chiuse: {len(closed)}")
            if closed:
                rate = round(100 * len(wins) / len(closed))
                lines.append(f"Vinte {len(wins)} · perse {len(losses)}"
                             + (f" · pareggi {len(closed) - len(wins) - len(losses)}"
                                if len(closed) > len(wins) + len(losses) else "") + f" ({rate}% vinte)")
                lines.append(f"<b>Risultato delle chiuse: {money(tot, ccy)}</b>")
                best = max(closed, key=lambda c: c["profit"])
                worst = min(closed, key=lambda c: c["profit"])
                if len(closed) > 1:
                    lines.append(f"Migliore: {best['side']} {html.escape(best['symbol'])} {money(best['profit'], ccy)}"
                                 f" · peggiore: {worst['side']} {html.escape(worst['symbol'])} {money(worst['profit'], ccy)}")
                chans: dict = {}
                for c in closed:
                    chans[c["channel"] or "?"] = chans.get(c["channel"] or "?", 0) + c["profit"]
                if len(chans) > 1:
                    lines.append("")
                    lines.append("<i>Per canale:</i>")
                    for name, v in sorted(chans.items(), key=lambda kv: -kv[1]):
                        lines.append(f"• {html.escape(name)}: {money(v, ccy)}")
        st = self.engine.status_snapshot()
        if back == 0 and fwd == -1 and st["today_pl"] is not None:
            lines.append(f"Guadagno della giornata (conto): <b>{money(st['today_pl'], ccy)}</b>")
        if fwd == -1 and st["positions"]:
            floating = sum(float(p.get("profit") or 0) for p in st["positions"])
            lines.append(f"Ancora aperte: {len(st['positions'])} · in corso {money(floating, ccy)}")
        if closed:
            lines.append("")
            if tot > 0.005:
                lines.append(random.choice(["Bel risultato 💪", "Ottimo lavoro, si va avanti così 🚀",
                                            "Periodo positivo 👌"]))
            elif tot < -0.005:
                lines.append(random.choice(["Periodo in perdita: capita, conta la costanza nel tempo 🧘",
                                            "Non è andata bene questa volta. Nel Radar puoi controllare il canale 🔎"]))
            else:
                lines.append("Siamo in pari ⚖️")
        await self.say("\n".join(lines))

    async def do_history(self, _text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        deals, _now = await self._deals(14)
        deals = self._ours(deals)
        open_now = {p["ticket"] for p in self.engine.my_positions()}
        by_pos: dict = {}
        for d in deals:
            by_pos.setdefault(d["pos"], []).append(d)
        rows = []
        for pos, ds in by_pos.items():
            exits = [x for x in ds if x["entry"] in (1, 2, 3)]
            ins = [x for x in ds if x["entry"] == 0]
            if pos in open_now or not exits or not ins:
                continue
            tag = exits[-1].get("comment", "").lower()
            why = " (TP)" if tag.startswith("[tp") else (" (SL)" if tag.startswith("[sl") else "")
            rows.append((exits[-1]["time"], pos, ins[0], sum(x["profit"] for x in ds), why))
        rows.sort(reverse=True)
        if not rows:
            await self.say("Nessuna operazione chiusa negli ultimi 14 giorni.")
            return
        ccy = self._ccy()
        lines = ["🧾 <b>Ultime operazioni chiuse</b>"]
        for t, pos, d0, profit, why in rows[:10]:
            icon = "✅" if profit > 0.005 else ("⚪️" if abs(profit) <= 0.005 else "❌")
            ch = self._channel(pos, d0["comment"])
            lines.append(f"{icon} {'BUY' if d0['type'] == 0 else 'SELL'} {html.escape(d0['symbol'])} "
                         f"<b>{money(profit, ccy)}</b>{why} · {_when(t)}" + (f" · {html.escape(ch)}" if ch else ""))
        kb = [[{"text": f"📈 #{pos}", "callback_data": f"g:{pos}"} for _t, pos, *_r in rows[i:i + 3]]
              for i in range(0, min(len(rows), 6), 3)]
        await self.say("\n".join(lines), {"inline_keyboard": kb})

    async def do_positions(self, _text, intro: str = ""):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        pos = self.engine.my_positions()
        orders = self.engine.my_orders()
        ccy = self._ccy()
        if not pos and not orders:
            await self.say((intro + "\n" if intro else "") + "Non ci sono operazioni aperte in questo momento 😌")
            return
        lines = [intro] if intro else []
        if pos:
            floating = sum(float(p.get("profit") or 0) for p in pos)
            lines.append(f"📂 <b>Operazioni aperte ({len(pos)})</b> · in corso <b>{money(floating, ccy)}</b>")
        kb = []
        for p in pos[:10]:
            sig = self._signal(p["ticket"], p.get("comment", ""))
            lines.append(f"\n{'🟢' if p['side'] == 'buy' else '🔴'} <b>{p['side'].upper()} {html.escape(p['symbol'])}</b> "
                         f"{num(p['volume'])} · #{p['ticket']}\n"
                         f"Aperta a {price(p['price_open'])} · SL {price(p.get('sl'))} · TP {price(p.get('tp'))}\n"
                         f"Ora: <b>{money(float(p.get('profit') or 0), ccy)}</b>"
                         + (f" · {html.escape(sig['channel'])}" if sig.get("channel") else ""))
            kb.append([{"text": f"📈 #{p['ticket']}", "callback_data": f"g:{p['ticket']}"},
                       {"text": "⚖️ Pareggio", "callback_data": f"b:{p['ticket']}"},
                       {"text": "½ Chiudi metà", "callback_data": f"h:{p['ticket']}"},
                       {"text": "✖️ Chiudi", "callback_data": f"c:{p['ticket']}"}])
        if orders:
            lines.append(f"\n⏳ <b>Ordini in attesa ({len(orders)})</b>")
            for o in orders[:10]:
                lines.append(f"• {html.escape(o['type'])} {html.escape(o['symbol'])} {num(o['volume'])} a {price(o['price'])}")
        if len(pos) > 1:
            kb.append([{"text": "⚖️ Tutte a pareggio", "callback_data": "b:all"},
                       {"text": "✖️ Chiudi tutto", "callback_data": "c:all"}])
        await self.say("\n".join(lines), {"inline_keyboard": kb} if kb else None)

    # ------------------------------------------------------------ foto del grafico
    async def do_chart(self, text):
        nums = tickets_in(text)
        await self.send_chart(nums[0] if nums else None, text)

    async def send_chart(self, ticket: int | None, text: str = ""):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        if self.renderer is None:
            await self.say("Le foto del grafico si possono fare solo con la finestra del programma aperta.")
            return
        from .chart import auto_timeframe, build_trades, fetch, parse_deals, parse_rates, rates_range
        await self.typing("upload_photo")
        eng = self.engine
        txt, err, now = await fetch(eng.bridge, {"action": "HISTORY", "days": 30})
        if err:
            await self.say(f"Non riesco a leggere lo storico da MetaTrader: {html.escape(err)}")
            return
        trades = build_trades(parse_deals(txt or ""), int(eng.settings["magic"]), eng.my_positions(), eng.my_orders())
        if not trades:
            await self.say("Non trovo operazioni del programma negli ultimi 30 giorni.")
            return
        tr = None
        if ticket is not None:
            tr = next((t for t in trades if t.key == ticket), None)
            if tr is None:
                await self.say(f"Non trovo l'operazione #{ticket} negli ultimi 30 giorni.")
                return
        else:
            syms = match_symbols(text, {t.symbol for t in trades})
            pool = [t for t in trades if t.symbol in syms] if syms else trades
            pool = [t for t in pool if not t.is_order] or pool
            # l'ultima aperta (la più recente come entrata), altrimenti l'ultima chiusa
            tr = max(pool, key=lambda t: (t.entry_time or 0, t.exit_time or 0))
        tf = "M15" if tr.entry_time is None else auto_timeframe(max((tr.exit_time or now or tr.entry_time) - tr.entry_time, 60) * 2)
        start, stop = rates_range(tr, tf, now or int(time.time()))
        rtxt, err, _now = await fetch(eng.bridge, {"action": "RATES", "symbol": tr.symbol, "tf": tf,
                                                   "from": max(0, start), "to": stop})
        bars = parse_rates(rtxt or "") if not err else []
        if not bars:
            await self.say(f"Non riesco ad avere le candele di {html.escape(tr.symbol)}"
                           + (f": {html.escape(err)}" if err else "."))
            return
        try:
            png = await asyncio.wait_for(asyncio.wrap_future(self.renderer(bars, tr, tf)), 30)
        except Exception as e:      # noqa: BLE001
            log.warning("foto del grafico: %s", e)
            await self.say("Non sono riuscito a disegnare il grafico, riprova tra poco.")
            return
        ccy = self._ccy()
        sig = self._signal(tr.key)
        buy = tr.side == "buy"
        head = f"{'🟢' if buy else '🔴'} <b>{tr.side.upper()} {html.escape(tr.symbol)}</b>"
        if tr.is_order:
            lines = [head + f" · ordine in attesa a {price(tr.entry_price)}"]
        else:
            lines = [head + f" · {num(tr.volume)} lotti · #{tr.key}",
                     f"Entrata {price(tr.entry_price)} ({_when(tr.entry_time)})"
                     + (f" → uscita {price(tr.exit_price)} ({_when(tr.exit_time)})" if tr.exit_time else " · ancora aperta")]
        if tr.sl or tr.tp:
            lines.append(f"SL {price(tr.sl)} · TP {price(tr.tp)}")
        if not tr.is_order:
            lines.append(f"Risultato: <b>{money(tr.profit, ccy)}</b>{' (in corso)' if tr.is_open else ''}")
        if sig.get("channel"):
            lines.append(f"Canale: {html.escape(sig['channel'])}")
        lines.append(f"<i>Candele {tf}</i>")
        markup = None
        if tr.is_open and not tr.is_order:
            markup = {"inline_keyboard": [[{"text": "🔄 Aggiorna", "callback_data": f"g:{tr.key}"},
                                           {"text": "⚖️ Pareggio", "callback_data": f"b:{tr.key}"},
                                           {"text": "✖️ Chiudi", "callback_data": f"c:{tr.key}"}]]}
        s = eng.settings.get()
        try:
            res = await asyncio.to_thread(self.post_photo, s["notify_bot_token"], s["notify_chat_id"], png,
                                          "\n".join(lines)[:1000], markup)
            if not res.get("ok"):
                raise RuntimeError(res.get("description", "errore"))
        except Exception as e:      # noqa: BLE001
            log.warning("invio foto: %s", e)
            await self.say("Non sono riuscito a mandare la foto del grafico, riprova tra poco.")

    # ------------------------------------------------------------ azioni (sempre con conferma)
    def _pick(self, text: str) -> list[int] | None:
        """Posizioni nominate: ticket, simbolo, «tutto» (None = tutte). [] = non chiaro."""
        pos = self.engine.my_positions()
        t = norm(text)
        nums = [n for n in tickets_in(text) if n in {p["ticket"] for p in pos}]
        if nums:
            return nums
        syms = match_symbols(text, {p["symbol"] for p in pos})
        if syms:
            sel = [p for p in pos if p["symbol"] in syms]
            if _has(t, r"\b(buy|acquist\w*|long)\b"):
                sel = [p for p in sel if p["side"] == "buy"] or sel
            elif _has(t, r"\b(sell|vendit\w*|short)\b"):
                sel = [p for p in sel if p["side"] == "sell"] or sel
            return [p["ticket"] for p in sel]
        if _has(t, r"\b(tutt[oaie]|ogni|all)\b"):
            return None
        if len(pos) == 1:
            return [pos[0]["ticket"]]
        return []

    def _describe(self, tickets) -> str:
        pos = {p["ticket"]: p for p in self.engine.my_positions()}
        ccy = self._ccy()
        out = []
        for t in tickets:
            p = pos.get(t)
            if p:
                out.append(f"{p['side'].upper()} {html.escape(p['symbol'])} {num(p['volume'])} (#{t}, ora "
                           f"{money(float(p.get('profit') or 0), ccy)})")
        return ", ".join(out)

    async def ask(self, action: str, tickets, question: str):
        nonce = uuid.uuid4().hex[:10]
        now = time.time()
        self.pending = {k: v for k, v in self.pending.items() if now - v["t"] < CONFIRM_TTL}
        self.pending[nonce] = {"action": action, "tickets": tickets, "t": now, "what": question}
        yes = {"close": "✅ Sì, chiudi", "half": "✅ Sì, chiudi metà", "breakeven": "✅ Sì, a pareggio",
               "pause": "✅ Sì, metti in pausa", "resume": "✅ Sì, riprendi"}[action]
        await self.say(f"❓ {question}", {"inline_keyboard": [[{"text": yes, "callback_data": f"y:{nonce}"},
                                                               {"text": "Annulla", "callback_data": f"n:{nonce}"}]]})

    async def do_close(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        half = _has(norm(text), r"\b(meta|mezza|50 ?%|50 per ?cento|parziale)\b")
        await self.ask_close(self._pick(text), half)

    async def ask_close(self, tickets, half=False):
        pos = self.engine.my_positions()
        if not pos and not self.engine.my_orders():
            await self.say("Non c'è niente di aperto da chiudere 😌")
            return
        if tickets == []:
            await self.do_positions("", intro="Quale vuoi chiudere? Scegli qui sotto 👇")
            return
        if tickets is None:
            if half:
                await self.ask("half", [p["ticket"] for p in pos],
                               f"Chiudo <b>metà</b> di tutte le operazioni aperte ({len(pos)})?")
            else:
                n_ord = len(self.engine.my_orders())
                await self.ask("close", None, f"Chiudo <b>TUTTE</b> le operazioni aperte ({len(pos)})"
                               + (f" e cancello gli ordini in attesa ({n_ord})" if n_ord else "") + "?")
            return
        await self.ask("half" if half else "close", tickets,
                       f"Chiudo {'<b>metà</b> di ' if half else ''}{self._describe(tickets)}?")

    async def do_breakeven(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.ask_breakeven(self._pick(text))

    async def ask_breakeven(self, tickets):
        pos = self.engine.my_positions()
        if not pos:
            await self.say("Non ci sono operazioni aperte da mettere a pareggio.")
            return
        if tickets == []:
            await self.do_positions("", intro="Quale vuoi mettere a pareggio? Scegli qui sotto 👇")
            return
        if tickets is None:
            await self.ask("breakeven", None, f"Metto a pareggio tutte le operazioni aperte ({len(pos)})?")
            return
        await self.ask("breakeven", tickets, f"Metto a pareggio {self._describe(tickets)}?")

    async def do_pause(self, _text):
        if self.engine.settings["paused"]:
            await self.say("La copia dei segnali è già in pausa ⏸\nScrivimi «riprendi» quando vuoi ripartire.")
            return
        await self.ask("pause", None, "Metto in <b>pausa</b> la copia dei segnali? I nuovi segnali verranno ignorati; "
                                      "le operazioni già aperte continuano a essere gestite.")

    async def do_resume(self, _text):
        if not self.engine.settings["paused"]:
            await self.say("La copia dei segnali è già attiva ▶️")
            return
        await self.ask("resume", None, "Riprendo la copia dei segnali?")

    async def on_button(self, data: str, message_id):
        kind, _, arg = data.partition(":")
        if kind == "g":
            await self.send_chart(int(arg) if arg.isdigit() else None)
        elif kind in ("c", "h", "b"):
            why = self._mt5()
            if why:
                await self.say(why)
                return
            tickets = None if arg == "all" else [int(arg)]
            if tickets and tickets[0] not in {p["ticket"] for p in self.engine.my_positions()}:
                await self.say(f"L'operazione #{arg} non è più aperta.")
                return
            if kind == "b":
                await self.ask_breakeven(tickets)
            else:
                await self.ask_close(tickets, half=(kind == "h"))
        elif kind == "p":
            await self.do_positions("")
        elif kind in ("y", "n"):
            job = self.pending.pop(arg, None)
            if job is None or time.time() - job["t"] > CONFIRM_TTL:
                await self.edit(message_id, "⌛️ Richiesta scaduta: chiedimelo di nuovo.")
                return
            if kind == "n":
                await self.edit(message_id, "👌 Annullato, non ho fatto niente.")
                return
            await self.execute(job, message_id)

    async def execute(self, job: dict, message_id):
        eng = self.engine
        action, tickets = job["action"], job["tickets"]
        if action in ("pause", "resume"):
            eng.settings.update({"paused": action == "pause"})
            eng.ui.on_log("Da Telegram: " + ("copia in pausa" if action == "pause" else "copia ripresa"), "warn")
            eng.ui.on_status(eng.status_snapshot())
            await self.edit(message_id, "⏸ Fatto: copia dei segnali in pausa. Scrivimi «riprendi» per ripartire."
                            if action == "pause" else "▶️ Fatto: la copia dei segnali è di nuovo attiva.")
            return
        why = self._mt5()
        if why:
            await self.edit(message_id, why)
            return
        if action == "close":
            res = await eng.button("close", tickets, 100)
        elif action == "half":
            res = await eng.button("close", tickets, 50)
        else:
            res = await eng.button("breakeven", tickets)
        name = {"close": "chiusura", "half": "chiusura di metà", "breakeven": "pareggio"}[action]
        eng.ui.on_log(f"Da Telegram: {name}", "trade")
        for r in res:
            eng.ui.on_log(f"→ {r}", "trade")
        lines = []
        for r in res:
            if r.startswith("OK "):
                lines.append("✅ " + html.escape(r[3:]))
            elif r.startswith("[PROVA"):
                lines.append("🧪 " + html.escape(r) + " (modalità prova: non inviato a MetaTrader)")
            else:
                lines.append("⚠️ " + html.escape(r))
        await self.edit(message_id, "<b>Fatto</b>\n" + "\n".join(lines or ["nessuna operazione"]))
