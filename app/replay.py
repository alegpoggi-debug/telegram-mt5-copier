"""«Rivedi i messaggi di prima» (parte del Diario, TEMPORANEA come lui): prende gli ultimi messaggi del canale e li fa
leggere a Claude come se arrivassero adesso, uno alla volta e in ordine. NON esegue niente e non tocca MetaTrader.

Usa un Claude separato da quello che copia i segnali. Le operazioni aperte in quel momento sono ricostruite dai messaggi
(segnale → pareggio → chiuso): i prezzi di allora non si conoscono, quindi i TP presi sono quelli che dice il canale.
"""
from __future__ import annotations

import logging
import re
import threading
import time

from .channels import HUSTLE, is_hustle
from .claude_reader import RECENT, RECENT_HOURS
from .radar import levels
from .parser import LEVELS_WAIT, complete_signal, describe, find_duplicate, fingerprint, parse_message

log = logging.getLogger(__name__)
QUIET = ("none", "ignore", "tp_hit")
BEFORE = 30                 # messaggi ancora più vecchi, solo per sapere cosa c'era aperto (li legge il programma)
TRADE_LIFE = 6 * 3600       # un segnale senza più notizie dopo 6 ore si considera finito
_TP_DONE = re.compile(r"(?:\btp|take\s*profits?)\s*(\d)\b[^\n]{0,25}?(?:check|hit|done|smash|✅|✔|preso)", re.I)


def tps_of(r: dict, s: dict) -> list:
    """I TP del segnale che le impostazioni copiano."""
    t = [x for x in r.get("tps") or [] if isinstance(x, (int, float))]
    pick = s.get("tp_pick") or []
    if pick:
        return [t[n - 1] for n in pick if 0 < n <= len(t)] or t[-1:]
    return t[:s["max_tps"]] if s.get("max_tps") else t


class Tape:
    """Le operazioni del canale ricostruite dai messaggi."""

    def __init__(self, s: dict):
        self.s, self.trades, self.waiting, self.recent = s, [], None, []

    def context(self, now: float, reply: str | None) -> dict:
        self.trades = [t for t in self.trades if now - t["t"] < TRADE_LIFE]
        if self.waiting and now - self.waiting["t"] > LEVELS_WAIT:
            self.waiting = None
        ctx = {"trades": [{"side": t["side"], "symbol": t["symbol"], "entry": t["entry"], "sl": t["sl"], "tps": t["tps"],
                           "positions": max(1, len(tps_of(t, self.s)) - t["seen"]), "pending": 0,
                           "age": int((now - t["t"]) / 60), "tp_seen": t["seen"],
                           "took": None if t["took"] is None else int((now - t["took"]) / 60)}
                          for t in reversed(self.trades[-4:])],
               "recent": [{"ago": int((now - j["t"]) / 60), "text": j["text"], "kind": j["kind"], "done": j["done"]}
                          for j in self.recent if now - j["t"] < RECENT_HOURS * 3600][-RECENT:]}
        if self.waiting:
            ctx["waiting"] = {"text": self.waiting["text"], "ago": int(now - self.waiting["t"])}
        if reply:
            ctx["reply"] = reply
        return ctx

    def describe(self) -> list[str]:
        def num(x):
            return f"{x:g}" if isinstance(x, (int, float)) else "?"
        return [f"{str(t['side']).upper()} da {num(t['entry'])}, SL {num(t['sl'])}"
                + (f", TP{t['seen']} preso" if t["seen"] else "") for t in reversed(self.trades[-4:])]

    def apply(self, r: dict, text: str, now: float) -> str:
        """Aggiorna le operazioni ricostruite e dice cosa avrebbe fatto il programma con le impostazioni di adesso."""
        did, done = self._apply(r, text, now)
        self.recent = (self.recent + [{"t": now, "text": text, "kind": r["kind"], "done": done}])[-RECENT:]
        return did

    def _open(self, r, now):
        tps = [x for x in r.get("tps") or [] if isinstance(x, (int, float))]
        self.waiting = None
        self.trades.append({"t": now, "side": r.get("side"), "symbol": r.get("symbol") or "XAUUSD", "entry": r.get("entry"),
                            "entry2": r.get("entry2"),
                            "sl": r.get("sl"), "tps": tps, "seen": 0, "took": None})
        mine = ", ".join(f"{x:g}" for x in tps_of(r, self.s)) or "nessuno"
        return f"Avrebbe aperto {str(r.get('side')).upper()} con SL {r['sl']:g} e TP {mine}", True

    def _apply(self, r, text, now) -> tuple[str, bool]:
        s, k = self.s, r["kind"]
        last = self.trades[-1] if self.trades else None
        m = _TP_DONE.search(text)
        if last and m:
            last["seen"] = max(last["seen"], min(len(last["tps"]), int(m.group(1))))
        if k == "signal":
            if r.get("sl") is None:
                self.waiting = {"t": now, "text": text, "r": r}
                return "Avrebbe aspettato SL e TP nel messaggio dopo", False
            if last and s.get("ignore_duplicates", True) and r.get("rep") == "mistake" and find_duplicate(
                    fingerprint(r), [fingerprint(dict(t, kind="signal", order_type="market")) for t in self.trades]) is not None:
                return "Niente: è lo stesso segnale ancora aperto, sembra mandato due volte per errore", False
            if last and r.get("rep") == "fix" and r.get("side") == last["side"] and (
                    r["sl"] == last["sl"] or r.get("entry") == last["entry"]):
                last.update(sl=r["sl"], tps=list(r.get("tps") or last["tps"]))
                return "Avrebbe corretto SL e TP del trade aperto, senza aprirne un altro", True
            return self._open(r, now)
        if self.waiting and k in ("levels", "move_sl"):
            full, why = complete_signal(self.waiting["r"], r)
            if not why:
                return self._open(full, now)
        if k in ("none", "ignore"):
            return "Niente", False
        if last is None:
            return "Niente: in quel momento non c'erano operazioni aperte", False
        out, acted = [], False

        def be():
            if not s.get("follow_breakeven"):
                out.append("pareggio no: nelle impostazioni non hai scelto «Quando lo dice il canale»")
                return False
            last["sl"] = last["entry"] or last["sl"]
            out.append("SL a pareggio")
            return True

        def add():
            if s.get("follow_add_entry"):
                out.append("un'entrata in più, se il prezzo era migliore della prima")
                return True
            out.append("entrata in più no: è spenta")
            return False
        if k == "close":
            if s.get("follow_close", True):
                self.trades = []
                return "Avrebbe chiuso tutto", True
            return "Niente: «chiudete» del canale è spento", False
        if k == "breakeven":
            acted = be()
        elif k in ("move_sl", "levels"):
            lv = r.get("new_sl") if k == "move_sl" else r.get("sl")
            if not s.get("follow_move_sl", True):
                out.append("nuovo SL no: è spento")
            elif lv is not None:
                last["sl"], acted = lv, True
                out.append(f"SL spostato a {lv:g}")
            else:
                out.append("SL spostato")
            if r.get("also_add"):
                acted = add() or acted
        elif k == "move_tp":
            acted = bool(s.get("follow_move_tp", True))
            out.append(f"TP spostato a {r['new_tp']:g}" if acted and r.get("new_tp") else "nuovo TP no: è spento")
        elif k in ("partial", "close_worst"):
            on = s.get("follow_partial" if k == "partial" else "follow_close_worst")
            if not on:
                out.append("chiudere una parte no: è spento" if k == "partial" else "chiudere le peggiori no: è spento")
            elif k == "partial" and not r.get("percent") and last["took"] is not None and now - last["took"] < 60 * s.get("take_again_min", 10):
                out.append(f"niente: profitto già preso da meno di {s.get('take_again_min', 10)} minuti")
            else:
                last["took"], acted = now, True
                out.append((f"chiuso il {r['percent']:g}%" if r.get("percent") else
                            f"chiuso il {s.get('take_percent', 30)}% (o {s.get('take_levels', 1)} livelli, se le entrate erano a "
                            "prezzi diversi)")
                           if k == "partial" else "chiuse le entrate peggiori, se a prezzi diversi")
            if r.get("also_breakeven"):
                acted = be() or acted
            elif r.get("also_new_sl") is not None and s.get("follow_move_sl", True):
                last["sl"], acted = r["also_new_sl"], True
                out.append(f"SL spostato a {r['also_new_sl']:g}")
        elif k == "add_entry":
            acted = add()
        elif k == "cancel":
            out.append("ordini in attesa cancellati" if s.get("follow_cancel", True) else "cancellare no: è spento")
        elif k == "tp_hit":
            act = s.get("tp_hit_action", "nothing")
            if act in ("partial", "partial_be"):
                out.append(f"chiuso il {s.get('tp_hit_partial_percent', 50):g}%")
                last["took"], acted = now, True
            if act in ("breakeven", "partial_be") and s.get("follow_breakeven"):
                acted = be() or acted
            if not out:
                return "Niente", False
        text = "; ".join(out)
        return ("Avrebbe fatto: " if acted else "Niente: ") + text, acted


class Replay:
    def __init__(self, engine):
        self.engine = engine
        self.running = False
        self.done, self.total, self.error = 0, 0, ""
        self._stop = threading.Event()
        self.make = None                       # sostituibile nelle prove
        self.claude = None

    def start(self, n: int) -> str:
        """Parte in sottofondo. Ritorna "" oppure perché non può."""
        eng = self.engine
        if self.running:
            return "Sto già rivedendo i messaggi."
        if not eng.channels or eng.tg is None or not eng.tg_authorized:
            return "Prima collega Telegram e scegli il canale (Impostazioni → Telegram)."
        self.running, self.done, self.total, self.error = True, 0, int(n), ""
        self._stop.clear()
        threading.Thread(target=self._run, args=(int(n),), daemon=True).start()
        return ""

    def stop(self):
        self._stop.set()

    def close(self):
        """L'app si chiude: anche il Claude della prova."""
        self._stop.set()
        if self.claude is not None:
            self.claude.close()

    async def _fetch(self, n: int) -> list[dict]:
        """Gli ultimi n + BEFORE messaggi con testo, dal più vecchio."""
        out = []
        for cid in list(self.engine.channels):
            got = 0
            async for m in self.engine.tg.iter_messages(cid, limit=(n + BEFORE) * 5):
                text = (getattr(m, "message", None) or "").strip()
                d = getattr(m, "date", None)
                if text and d is not None:
                    out.append({"cid": cid, "id": m.id, "t": d.timestamp(), "text": text,
                                "reply": getattr(m, "reply_to_msg_id", None)})
                    got += 1
                    if got >= n + BEFORE:
                        break
        out.sort(key=lambda x: (x["t"], x["id"]))
        return out[-(n + BEFORE):]

    def _run(self, n: int):
        from .claude_reader import ClaudeReader
        eng, claude = self.engine, None
        try:
            msgs = eng.call(self._fetch(n), timeout=90)
            if not msgs:
                self.error = "Nel canale non ho trovato messaggi con testo."
                return
            old, new = msgs[:-n], msgs[-n:]
            self.total = len(new)
            s = dict(eng.settings.get(), claude_mode="on", claude_timeout=40)
            symbols = eng.broker_symbols()
            tapes = {}
            texts = {(m["cid"], m["id"]): m["text"] for m in msgs}
            for m in old:                                     # solo per sapere cosa c'era aperto
                tape = tapes.setdefault(m["cid"], Tape(s))
                tape.context(m["t"], None)
                tape.apply(parse_message(m["text"], s, symbols), m["text"], m["t"])
            claude = self.make() if self.make else ClaudeReader()
            claude.find, claude.rules = eng.claude.find, eng.claude.rules
            if not self.make:
                claude.make = eng.claude.make
            self.claude = claude
            eng.diary.past_clear()
            missed = 0
            for m in new:
                if self._stop.is_set():
                    break
                tape = tapes.setdefault(m["cid"], Tape(s))
                ctx = tape.context(m["t"], texts.get((m["cid"], m["reply"])))
                if is_hustle(eng.channels.get(m["cid"])):
                    ctx["style"] = HUSTLE
                trades = tape.describe()
                r, note = claude.read(m["text"], s, ctx, parse_message(m["text"], s, symbols))
                if note.endswith("ha letto il programma") and not note.startswith("risposta"):
                    missed += 1                               # non ha risposto: non si spaccia la lettura del programma
                    if missed >= 2 or claude.pause_until > time.time():
                        self.error = note.split(": ha letto")[0] + ". Mi sono fermato."
                        break
                    tape.apply(r, m["text"], m["t"])
                    eng.diary.past_add(t=m["t"], text=m["text"], kind="none", read="Claude non ha risposto a questo messaggio",
                                       why="", did=[], trades=trades)
                else:
                    missed = 0
                    did = tape.apply(r, m["text"], m["t"])
                    eng.diary.past_add(t=m["t"], text=m["text"], kind=r["kind"], read=describe(r), why=note, did=[did],
                                       trades=trades, sig=levels(dict(tape.trades[-1], order_type=r.get("order_type")))
                                       if tape.trades and tape.trades[-1]["t"] == m["t"] else None)
                self.done += 1
        except Exception as e:      # noqa: BLE001 - una prova non deve mai disturbare la copia
            log.exception("rivedi messaggi")
            self.error = f"Non ci sono riuscito ({type(e).__name__}: {e})"[:200]
        finally:
            if claude is not None:
                claude.close()
            self.claude = None
            eng.diary.past_save()
            self.running = False
