"""Notifiche su Telegram con un bot dell'utente: operazioni aperte e chiuse, riepilogo della giornata.

I messaggi partono da un bot (creato gratis con @BotFather) verso l'account dell'utente, così il telefono suona.
Non usa servizi esterni oltre a Telegram stesso.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import html
import json
import logging
import urllib.parse
import urllib.request

from .config import DATA_DIR

log = logging.getLogger(__name__)
API = "https://api.telegram.org"
STATE = DATA_DIR / "notifiche.json"


def _post(token: str, method: str, data: dict, timeout: float = 15) -> dict:
    """Chiamata all'API dei bot di Telegram (in un thread: non blocca il programma)."""
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(f"{API}/bot{token}/{method}", data=body)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def money(v: float, ccy: str = "EUR") -> str:
    sym = {"EUR": "€", "USD": "$", "GBP": "£"}.get(ccy, ccy)
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'+' if v >= 0 else '−'}{s} {sym}"


def num(v, digits=2) -> str:
    return f"{v:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def price(v) -> str:
    if not v:
        return "–"
    d = 2 if abs(v) >= 100 else 5
    return num(v, d)


def quote(text: str, max_lines: int = 8) -> str:
    lines = [ln for ln in (text or "").strip().splitlines() if ln.strip()][:max_lines]
    return "<blockquote>" + html.escape("\n".join(lines)) + "</blockquote>" if lines else ""


class Notifier:
    def __init__(self, engine):
        self.engine = engine
        self.post = _post               # sostituibile nei test
        self._warned = False
        self._prev: dict | None = None  # posizioni del giro precedente (per sapere quali si sono chiuse)

    # ------------------------------------------------------------ invio
    def ready(self, s=None) -> bool:
        s = s or self.engine.settings.get()
        return bool(s.get("notify_enabled") and s.get("notify_bot_token") and s.get("notify_chat_id"))

    async def send(self, text: str, s=None, buttons: list | None = None) -> bool:
        s = s or self.engine.settings.get()
        if not self.ready(s):
            return False
        data = {"chat_id": s["notify_chat_id"], "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}
        if buttons and s.get("notify_chat", True):     # pulsanti dell'assistente (grafico, pareggio, chiudi)
            data["reply_markup"] = json.dumps({"inline_keyboard": buttons})
        try:
            res = await asyncio.to_thread(self.post, s["notify_bot_token"], "sendMessage", data)
            ok = bool(res.get("ok"))
            if not ok:
                raise RuntimeError(res.get("description", "errore"))
            self._warned = False
            return True
        except Exception as e:      # noqa: BLE001 - una notifica non deve mai fermare il programma
            log.warning("notifica non inviata: %s", e)
            if not self._warned:
                self._warned = True
                self.engine.ui.on_log(f"Notifica Telegram non inviata: {e}", "warn")
            return False

    # ------------------------------------------------------------ collegamento del bot
    async def connect(self, token: str) -> str:
        """Verifica il codice del bot, apre la chat con l'utente e manda un messaggio di prova.
        Ritorna il nome del bot; solleva un errore con una spiegazione se qualcosa non va."""
        token = token.strip()
        try:
            me = await asyncio.to_thread(self.post, token, "getMe", {})
        except Exception as e:      # noqa: BLE001
            raise RuntimeError(f"codice del bot non valido o Telegram non raggiungibile ({e})") from e
        if not me.get("ok"):
            raise RuntimeError("codice del bot non valido: copialo di nuovo da @BotFather")
        username = me["result"].get("username", "")
        chat_id = None
        eng = self.engine
        if eng.tg is not None and eng.tg_authorized:
            # il tuo account scrive «/start» al bot: da quel momento il bot ti può scrivere
            try:
                await eng.tg.send_message(username, "/start")
                chat_id = (await eng.tg.get_me()).id
            except Exception as e:      # noqa: BLE001
                log.warning("avvio del bot dall'account: %s", e)
        if chat_id is None:
            upd = await asyncio.to_thread(self.post, token, "getUpdates", {})
            for u in reversed(upd.get("result", [])):
                m = u.get("message") or {}
                if m.get("chat", {}).get("type") == "private":
                    chat_id = m["chat"]["id"]
                    break
        if chat_id is None:
            raise RuntimeError(f"apri il bot @{username} su Telegram, premi «Avvia» e poi di nuovo «Collega»")
        eng.settings.update({"notify_bot_token": token, "notify_chat_id": str(chat_id), "notify_enabled": True})
        await self.send("✅ <b>Notifiche collegate</b>\nDa adesso ti scrivo qui quando apro o chiudo un'operazione, "
                        "e ogni sera il riepilogo della giornata.")
        return username

    # ------------------------------------------------------------ messaggi
    async def on_open(self, key, orders: list, results: list, s):
        """Operazione aperta: un messaggio per segnale, con il testo del canale."""
        if not (self.ready(s) and s.get("notify_open", True)):
            return
        opened = [(o, r) for o, r in zip(orders, results) if r and r.get("ok") == "1"]
        if not opened:
            return
        sig = self.engine.db.get(key) or {}
        o0, r0 = opened[0]
        side = o0["side"]
        lots = sum(float(r.get("volume") or o.get("volume") or 0) for o, r in opened)
        tps = [price(o["tp"]) for o, _r in opened if o.get("tp")]
        pending = o0["otype"] != "MARKET"
        title = f"{'🟢' if side == 'BUY' else '🔴'} <b>{'Ordine' if pending else 'Aperta'} {side}" \
                f"{' ' + o0['otype'] if pending else ''} {html.escape(o0['symbol'])}</b>"
        lines = [title,
                 f"Canale: {html.escape(sig.get('channel', '?'))}",
                 f"Lotti: {num(lots)} ({len(opened)} {'posizione' if len(opened) == 1 else 'posizioni'})",
                 f"Prezzo: {price(float(r0.get('price') or o0.get('price') or 0))} · SL {price(o0.get('sl'))}"
                 + (f" · TP {' / '.join(tps)}" if tps else "")]
        acc = (self.engine.state or {}).get("account") or {}
        if self.engine.day and acc:
            lines.append(f"Oggi finora: {money(acc['equity'] - self.engine.day['start_equity'], acc.get('currency', 'EUR'))}")
        if sig.get("text"):
            lines += ["", "<i>Messaggio del canale:</i>", quote(sig["text"])]
        t0 = int(r0.get("ticket") or 0)
        buttons = None
        if t0:
            buttons = [[{"text": "📈 Grafico", "callback_data": f"g:{t0}"}]]
            if not pending:
                buttons[0] += ([{"text": "⚖️ Pareggio", "callback_data": f"b:{t0}"},
                                {"text": "✖️ Chiudi", "callback_data": f"c:{t0}"}] if len(opened) == 1 else
                               [{"text": "📂 Gestisci", "callback_data": "p:list"}])
        await self.send("\n".join(lines), s, buttons)

    async def check_closed(self):
        """Confronta le posizioni con il giro precedente: quelle sparite sono state chiuse."""
        eng = self.engine
        now = {p["ticket"]: dict(p) for p in eng.my_positions()}
        prev, self._prev = self._prev, now
        if prev is None:
            return
        gone = [p for t, p in prev.items() if t not in now]
        if not gone:
            return
        s = eng.settings.get()
        if not (self.ready(s) and s.get("notify_close", True)):
            return
        deals, _now = await self._deals(1)
        acc = (eng.state or {}).get("account") or {}
        ccy = acc.get("currency", "EUR")
        for p in gone:
            ds = [d for d in deals if d["pos"] == p["ticket"]]
            exits = [d for d in ds if d["entry"] in (1, 2, 3)]
            if ds and exits:
                profit, exact = sum(d["profit"] for d in ds), True
                close_px = exits[-1]["price"]
            else:
                profit, exact = float(p.get("profit") or 0.0), False
                close_px = p.get("price_current")
            buy = p.get("side", "").startswith("buy")
            why = ""
            tag = (exits[-1].get("comment", "") if exits else "").lower()
            moved = bool(p.get("sl")) and ((p["sl"] >= p["price_open"]) if buy else (p["sl"] <= p["price_open"]))
            if tag.startswith("[tp"):                    # MetaTrader scrive il motivo nella chiusura
                why = "TP"
            elif tag.startswith("[sl"):
                why = "pareggio" if moved else "SL"
            elif close_px and p.get("tp") and abs(close_px - p["tp"]) <= abs(close_px - (p.get("sl") or 0)):
                why = "TP"
            elif close_px and p.get("sl") and abs(close_px - p["sl"]) <= abs(close_px - p["price_open"]):
                moved = (p["sl"] >= p["price_open"]) if buy else (p["sl"] <= p["price_open"])
                why = "pareggio" if moved else "SL"     # SL spostato a pareggio (o oltre) oppure SL vero
            k = eng.db.key_for(p["ticket"], p.get("comment", ""))
            sig = eng.db.get(k) if k else {}
            icon = "✅" if profit > 0.005 else ("⚪️" if abs(profit) <= 0.005 else "❌")
            lines = [f"{icon} <b>Chiusa {'BUY' if buy else 'SELL'} {html.escape(p['symbol'])} "
                     f"{'' if exact else 'circa '}{money(profit, ccy)}</b>" + (f" ({why})" if why else ""),
                     f"Canale: {html.escape((sig or {}).get('channel', '?'))}",
                     f"Lotti: {num(p.get('volume') or 0)} · aperta a {price(p['price_open'])} → chiusa a {price(close_px)}"]
            if eng.day and acc:
                lines.append(f"Oggi: {money(acc['equity'] - eng.day['start_equity'], ccy)}")
            await self.send("\n".join(lines), s, [[{"text": "📈 Grafico", "callback_data": f"g:{p['ticket']}"}]])

    async def _deals(self, days: int) -> tuple[list[dict], int]:
        """Transazioni degli ultimi giorni dal ponte (con profitto reale, commissioni e swap) e ora del broker."""
        from .chart import fetch, parse_deals
        try:
            text, err, now = await fetch(self.engine.bridge, {"action": "HISTORY", "days": days})
            return (parse_deals(text or "") if not err else []), now
        except Exception:       # noqa: BLE001
            return [], 0

    async def summary(self, force=False) -> bool:
        """Riepilogo della giornata: aperte, chiuse, vinte/perse, guadagno, conto, operazioni ancora aperte."""
        eng = self.engine
        s = eng.settings.get()
        if not self.ready(s) or not (force or s.get("notify_summary", True)):
            return False
        magic = int(s["magic"])
        all_deals, server_now = await self._deals(2)
        deals = [d for d in all_deals if d["magic"] == magic or d["comment"].startswith("TG#")]
        today = dt.date.today()
        start = (server_now // 86400 * 86400) if server_now else 0     # mezzanotte del broker
        deals = [d for d in deals if d["time"] >= start or d["entry"] == 0]
        ours = {d["pos"] for d in deals if d["entry"] == 0}
        opened = len({d["pos"] for d in deals if d["entry"] == 0 and d["time"] >= start})
        by_pos: dict = {}
        for d in deals:
            if d["pos"] in ours or d["entry"] != 0:
                by_pos.setdefault(d["pos"], []).append(d)
        open_now = {p["ticket"] for p in eng.my_positions()}
        closed = {pos: ds for pos, ds in by_pos.items() if pos not in open_now
                  and any(x["entry"] in (1, 2, 3) and x["time"] >= start for x in ds)}
        results = [sum(x["profit"] for x in ds) for ds in closed.values()]
        acc = (eng.state or {}).get("account") or {}
        ccy = acc.get("currency", "EUR")
        lines = [f"📊 <b>Riepilogo di oggi</b> ({today.strftime('%d/%m')})",
                 f"Operazioni aperte oggi: {opened}",
                 f"Chiuse: {len(results)} ({sum(1 for r in results if r > 0)} vinte, "
                 f"{sum(1 for r in results if r < 0)} perse) · {money(sum(results), ccy)}"]
        if acc and eng.day:
            lines.append(f"<b>Guadagno della giornata: {money(acc['equity'] - eng.day['start_equity'], ccy)}</b>")
            lines.append(f"Conto: {num(acc['equity'])} {ccy}")
        pos = eng.my_positions()
        if pos:
            lines += ["", f"<b>Operazioni ancora aperte ({len(pos)}):</b>"]
            for p in pos:
                k = eng.db.key_for(p["ticket"], p.get("comment", ""))
                sig = eng.db.get(k) if k else {}
                lines.append(f"• {p['side'].upper()} {html.escape(p['symbol'])} {num(p['volume'])} · aperta a "
                             f"{price(p['price_open'])} · {money(float(p.get('profit') or 0), ccy)}")
                if sig and sig.get("text"):
                    lines.append(quote(sig["text"], 4))
        else:
            lines += ["", "Nessuna operazione aperta."]
        return await self.send("\n".join(lines), s)

    async def tick(self):
        """Ogni secondo: operazioni chiuse e riepilogo all'ora scelta (una volta al giorno)."""
        await self.check_closed()
        s = self.engine.settings.get()
        if not (self.ready(s) and s.get("notify_summary", True)):
            return
        now = dt.datetime.now()
        if now.strftime("%H:%M") < s.get("notify_summary_time", "22:00"):
            return
        try:
            state = json.loads(STATE.read_text())
        except (OSError, ValueError):
            state = {}
        if state.get("summary_date") == now.date().isoformat():
            return
        if await self.summary():
            state["summary_date"] = now.date().isoformat()
            STATE.write_text(json.dumps(state))
