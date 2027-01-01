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
import re
import time
import urllib.parse
import urllib.request

from .channels import who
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


def _post_video(token: str, chat_id: str, path, caption: str, timeout: float = 120) -> dict:
    """Manda un video mp4 (multipart/form-data, senza librerie esterne)."""
    import uuid
    from pathlib import Path
    b = uuid.uuid4().hex
    fields = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML", "supports_streaming": "true",
              "width": "720", "height": "1280"}
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="video"; filename="giornata.mp4"\r\n'
                 f'Content-Type: video/mp4\r\n\r\n'.encode() + Path(path).read_bytes() + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    req = urllib.request.Request(f"{API}/bot{token}/sendVideo", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


class Notifier:
    def __init__(self, engine):
        self.engine = engine
        self.post = _post               # sostituibile nei test
        self.post_video = _post_video   # sostituibile nei test
        self._warned = False
        self._offset = 7200.0           # ora del broker - ora del Mac (l'ultima buona, a mercato aperto)
        self._summary_try = 0.0
        self._prev: dict | None = None  # posizioni del giro precedente (per sapere quali si sono chiuse)

    # ------------------------------------------------------------ invio
    def ready(self, s=None) -> bool:
        """C'è un posto dove scrivere: il bot su Telegram o l'app per iPhone."""
        return self.telegram(s) or self.engine.iphone.on

    def telegram(self, s=None) -> bool:
        s = s or self.engine.settings.get()
        return bool(s.get("notify_enabled") and s.get("notify_bot_token") and s.get("notify_chat_id"))

    async def send(self, text: str, s=None, buttons: list | None = None, short: str | None = None) -> bool:
        """Una novità, detta una volta sola: se stai usando l'app la vedi lì (short: solo i fatti) e su Telegram non arriva."""
        s = s or self.engine.settings.get()
        phone = self.engine.iphone
        try:
            seen = phone.news(short or text, buttons)
            if seen and (not self.telegram(s) or await phone.read(seen)):
                return True
        except Exception:       # noqa: BLE001 - l'app non deve mai fermare le notifiche
            log.exception("app iPhone")
        if not self.telegram(s):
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
        if self.engine.buddy.on(s):                    # lo racconta Claude; questa notifica resta di riserva
            legs = "; ".join(f"{num(float(r.get('volume') or o.get('volume') or 0))} lotti con TP {price(o.get('tp'))}" for o, r in opened)
            why = (sig.get("plan") or {}).get("why")
            fact = (f"{'Messo un ordine in attesa' if pending else 'Aperto un trade'} {side} {o0['symbol']} come ha chiesto {who(sig.get('channel'))}: {legs}; prezzo "
                    f"{price(float(r0.get('price') or o0.get('price') or 0))}, SL {price(o0.get('sl'))}"
                    + (f"; lotti e TP scelti per tenere basso il rischio: {why}" if why else "")
                    + (f"; {len(orders) - len(opened)} posizioni non aperte (rifiutate da MetaTrader)" if len(orders) > len(opened) else "")
                    + f". Messaggio di {who(sig.get('channel'))}: «{' '.join(str(sig.get('text') or '').split())[:300]}»")
            line = "\n".join([lines[0]] + lines[2:4])       # senza il testo di Mo: ce l'hai già nel suo canale
            self.engine.buddy.event(fact, line, "\n".join(lines), buttons)
            return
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
        tell = self.ready(s) and s.get("notify_close", True)
        watch = s.get("streak_alert", True)             # conto degli SL di fila per canale (anche senza notifiche)
        if not (tell or watch):
            return
        deals, server_now = await self._deals(1)
        offset = round((server_now - time.time()) / 900) * 900 if server_now else 0.0   # ora del broker - ora del Mac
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
            if watch:
                try:
                    await eng.streak.on_closed(p, why, profit, k, sig or {}, deals, close_px, offset)
                except Exception as e:      # noqa: BLE001 - l'avviso non deve mai fermare le notifiche
                    log.warning("serie SL: %s", e)
            if not tell:
                continue
            icon = "✅" if profit > 0.005 else ("⚪️" if abs(profit) <= 0.005 else "❌")
            lines = [f"{icon} <b>Chiusa {'BUY' if buy else 'SELL'} {html.escape(p['symbol'])} "
                     f"{'' if exact else 'circa '}{money(profit, ccy)}</b>" + (f" ({why})" if why else ""),
                     f"Canale: {html.escape((sig or {}).get('channel', '?'))}",
                     f"Lotti: {num(p.get('volume') or 0)} · aperta a {price(p['price_open'])} → chiusa a {price(close_px)}"]
            if eng.day and acc:
                lines.append(f"Oggi: {money(acc['equity'] - eng.day['start_equity'], ccy)}")
            buttons = [[{"text": "📈 Grafico", "callback_data": f"g:{p['ticket']}"}]]
            if eng.buddy.on(s):
                # il motivo si dice solo se è sicuro: scritto da MetaTrader, o chiusa proprio su quel prezzo
                goal = p.get("tp") if why == "TP" else p.get("sl")
                sure = p["ticket"] not in eng._closed_here and (tag.startswith(("[tp", "[sl")) or bool(
                    goal and close_px and abs(close_px - goal) <= 0.15 * abs(goal - p["price_open"]) + 1e-9))
                how = {"TP": "ha preso il TP", "SL": "ha preso lo Stop Loss", "pareggio": "uscita a pareggio"}[why] if sure and why \
                    else "chiusa prima del TP e dello SL"
                if not sure:
                    lines[0] = re.sub(r" \((?:TP|SL|pareggio)\)$", "", lines[0])
                eng.buddy.event(f"Chiusa {'BUY' if buy else 'SELL'} {p['symbol']}, {num(p.get('volume') or 0)} lotti da "
                                f"{price(p['price_open'])} a {price(close_px)}: {how}; risultato {{R}} "
                                f"({'guadagno' if profit > 0.005 else 'perdita' if profit < -0.005 else 'in pari'}). "
                                f"Posizioni ancora aperte in tutto: {len(now)}",
                                "\n".join([lines[0], lines[2]]), "\n".join(lines), buttons, result=profit, ccy=ccy)
                continue
            await self.send("\n".join(lines), s, buttons)

    async def _deals(self, days: int) -> tuple[list[dict], int]:
        """Transazioni degli ultimi giorni dal ponte (con profitto reale, commissioni e swap) e ora del broker."""
        from .chart import fetch, parse_deals
        try:
            text, err, now = await fetch(self.engine.bridge, {"action": "HISTORY", "days": days})
            return (parse_deals(text or "") if not err else []), now
        except Exception:       # noqa: BLE001
            return [], 0

    def _day_start(self, server_now) -> float:
        """Inizio di oggi (la mezzanotte del Mac) nell'ora del broker. Nel fine settimana l'ora del broker resta ferma
        all'ultimo prezzo di venerdì: senza questo sabato e domenica il riepilogo ripeteva i trade di venerdì."""
        if not server_now:
            return 0
        off = round((server_now - time.time()) / 900) * 900
        if -5 * 3600 <= off <= 14 * 3600:
            self._offset = off
        return time.mktime(dt.date.today().timetuple()) + self._offset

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
        start = self._day_start(server_now)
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
        if acc and eng.day:
            say = await eng.buddy.words([f"È il momento del riepilogo della giornata: operazioni aperte oggi {opened}, chiuse {len(results)}, "
                                         f"vinte {sum(1 for r in results if r > 0)}, perse {sum(1 for r in results if r < 0)}, ancora aperte "
                                         f"{len(pos)}. Guadagno della giornata {{OGGI}}"])
            if say:
                lines = [html.escape(say, False), ""] + lines
        return await self.send("\n".join(lines), s)

    # ------------------------------------------------------------ video della giornata
    async def day_data(self) -> dict:
        """I numeri della giornata per il video (stessi calcoli del riepilogo scritto)."""
        eng = self.engine
        s = eng.settings.get()
        magic = int(s["magic"])
        all_deals, server_now = await self._deals(2)
        deals = [d for d in all_deals if d["magic"] == magic or d["comment"].startswith("TG#")]
        start = self._day_start(server_now)
        deals = [d for d in deals if d["time"] >= start or d["entry"] == 0]
        ours = {d["pos"] for d in deals if d["entry"] == 0}
        by_pos: dict = {}
        for d in deals:
            if d["pos"] in ours or d["entry"] != 0:
                by_pos.setdefault(d["pos"], []).append(d)
        open_now = {p["ticket"] for p in eng.my_positions()}
        trades = []
        for pos, ds in by_pos.items():
            outs = [x for x in ds if x["entry"] in (1, 2, 3) and x["time"] >= start]
            if pos in open_now or not outs:
                continue
            ins = [x for x in ds if x["entry"] == 0]
            first = ins[0] if ins else ds[0]
            k = eng.db.key_for(pos, first.get("comment", ""))
            sig = eng.db.get(k) if k else {}
            trades.append({"side": "buy" if first["type"] == 0 else "sell", "symbol": first["symbol"],
                           "channel": (sig or {}).get("channel") or "manuale", "profit": sum(x["profit"] for x in ds),
                           "t": max(x["time"] for x in outs)})
        trades.sort(key=lambda x: x["t"])
        curve, cum, chans = [0.0], 0.0, {}
        for tr in trades:
            cum += tr["profit"]
            curve.append(round(cum, 2))
            chans[tr["channel"]] = chans.get(tr["channel"], 0.0) + tr["profit"]
        acc = (eng.state or {}).get("account") or {}
        profit = (acc["equity"] - eng.day["start_equity"]) if (acc and eng.day) else cum
        today = dt.date.today()
        days = ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"]
        months = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre",
                  "ottobre", "novembre", "dicembre"]
        best = max(chans.items(), key=lambda x: x[1]) if chans else None
        return {"date_label": f"{days[today.weekday()]} {today.day} {months[today.month - 1]}",
                "profit": round(profit, 2), "currency": acc.get("currency", "EUR"), "closed": len(trades),
                "wins": len([x for x in trades if x["profit"] > 0]), "losses": len([x for x in trades if x["profit"] < 0]),
                "open": len(open_now), "equity": acc.get("equity"), "curve": curve,
                "trades": list(reversed(trades)), "best_channel": best if best and best[1] > 0 else None}

    async def send_video(self, path, caption: str, s=None) -> bool:
        s = s or self.engine.settings.get()
        if not self.telegram(s):
            return False
        try:
            res = await asyncio.to_thread(self.post_video, s["notify_bot_token"], s["notify_chat_id"], path, caption)
            if not res.get("ok"):
                raise RuntimeError(res.get("description", "errore"))
            return True
        except Exception as e:      # noqa: BLE001
            log.warning("video non inviato: %s", e)
            return False

    async def video_summary(self, force=False) -> bool:
        """Riepilogo come video. Se il video non si può fare, manda quello scritto (non resti mai senza)."""
        from . import video as V
        eng = self.engine
        s = eng.settings.get()
        if not self.ready(s) or not (force or s.get("notify_summary", True)):
            return False
        try:
            if not V.installed():
                eng.ui.on_log("Video della giornata: installo il componente video (una volta sola)…", "info")
                err = await asyncio.to_thread(V.install)
                if err:
                    raise RuntimeError(f"componente video non installato: {err}")
            data = await self.day_data()
            path = DATA_DIR / "video_giornata.mp4"
            await asyncio.to_thread(V.render, data, path)
            ccy = data["currency"]
            cap = (f"🎬 <b>La tua giornata</b> · {html.escape(data['date_label'])}\n"
                   f"{money(data['profit'], ccy)} · {data['closed']} chiuse ({data['wins']} vinte, "
                   f"{data['losses']} perse)")
            if await self.send_video(path, cap, s):
                eng.ui.on_log("Video della giornata inviato su Telegram", "ok")
                return True
            raise RuntimeError("invio non riuscito")
        except Exception as e:      # noqa: BLE001
            log.warning("video della giornata: %s", e)
            eng.ui.on_log(f"Video della giornata non riuscito ({e}): ti mando il riepilogo scritto.", "warn")
            return await self.summary(force=force)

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
        if s.get("notify_summary_format") == "video":
            # il video si prepara in sottofondo (qualche secondo): intanto la copia continua senza fermarsi
            state["summary_date"] = now.date().isoformat()
            STATE.write_text(json.dumps(state))
            self._video_task = asyncio.ensure_future(self.video_summary())
            return
        if time.time() - self._summary_try < 60:          # Telegram non raggiungibile: si riprova ogni minuto
            return
        self._summary_try = time.time()
        if await self.summary():
            state["summary_date"] = now.date().isoformat()
            STATE.write_text(json.dumps(state))
