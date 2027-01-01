"""L'app per iPhone: grafico dell'oro, messaggi di Mo e Claude in un posto solo.

Il telefono è schermo e telecomando, il lavoro resta sul Mac. Questo file è il servizio che gli risponde: spento finché non lo
accendi (Impostazioni → iPhone), sempre cifrato, e solo per il telefono collegato con il QR (che contiene una chiave segreta e
l'impronta del certificato). Gira in thread suoi: la copia dei segnali non lo aspetta mai.
"""
from __future__ import annotations

import asyncio
import base64
import collections
import contextvars
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import socket
import ssl
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import DATA_DIR, ROOT

log = logging.getLogger(__name__)
PORT = 47815
WEB = ROOT / "app" / "iphone_web"
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/app.css": ("app.css", "text/css; charset=utf-8"), "/charts.js": ("charts.js", "text/javascript; charset=utf-8"),
         "/inter.ttf": ("../fonts/Inter.ttf", "font/ttf"), "/sora.ttf": ("../fonts/Sora.ttf", "font/ttf")}
TFS = {"M1": 4, "M5": 6, "M15": 14, "H1": 45, "H4": 160, "D1": 600}      # periodo → giorni da chiedere a MetaTrader
BARS = 600
# vero mentre si risponde al telefono: quello che il bot direbbe su Telegram finisce solo nell'app
HERE: contextvars.ContextVar = contextvars.ContextVar("iphone", default=False)


def addresses() -> list[str]:
    """Dove il telefono può trovare questo Mac: nome in rete, Wi-Fi di casa, rete privata (Tailscale)."""
    out = []
    try:
        name = subprocess.run(["/usr/sbin/scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=3).stdout.strip()
        if re.fullmatch(r"[\w-]+", name):
            out.append(name + ".local")
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))             # non manda niente: chiede solo quale indirizzo userebbe
            out.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        txt = subprocess.run(["/sbin/ifconfig"], capture_output=True, text=True, timeout=3).stdout
        out += re.findall(r"\binet (\d+\.\d+\.\d+\.\d+)", txt)
    except (OSError, subprocess.SubprocessError):
        pass
    return [a for a in dict.fromkeys(out) if not a.startswith(("127.", "169.254.", "0."))][:8]


class Keys:
    """Certificato e chiave segreta, creati sul Mac la prima volta. Non lasciano mai il Mac se non dentro il QR."""

    def __init__(self, folder: Path):
        self.dir = folder
        self.cert, self.key, self.tok = folder / "cert.pem", folder / "key.pem", folder / "token"

    def ensure(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        if not (self.cert.exists() and self.key.exists()):
            conf = self.dir / "cert.conf"
            conf.write_text("[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=v3\n[dn]\nCN=Telegram MT5 Copier\n"
                            "[v3]\nsubjectAltName=DNS:telegram-mt5-copier.local\nextendedKeyUsage=serverAuth\n", encoding="utf-8")
            old = os.umask(0o077)
            try:
                r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-sha256", "-nodes", "-days", "3650", "-config",
                                    str(conf), "-keyout", str(self.key), "-out", str(self.cert)], capture_output=True, text=True, timeout=60)
            finally:
                os.umask(old)
            if r.returncode or not self.cert.exists():
                self.cert.unlink(missing_ok=True)
                raise RuntimeError("non riesco a creare il certificato: " + (r.stderr.strip().splitlines() or ["?"])[-1][:200])
        if not self.tok.exists() or len(self.token()) < 32:
            self.renew()

    def renew(self):
        """Chiave nuova: i telefoni collegati prima non entrano più."""
        tmp = self.tok.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32))
        os.replace(tmp, self.tok)

    def token(self) -> str:
        return self.tok.read_text(encoding="utf-8").strip()

    def fingerprint(self) -> str:
        return hashlib.sha256(ssl.PEM_cert_to_DER_cert(self.cert.read_text())).hexdigest()


class Feed:
    """Quello che l'app mostra oltre ai messaggi di Mo (che stanno nel diario): la chat con Claude («io», «claude»), le novità («news») e le
    domande dei pulsanti («act»). Ogni modifica ha un numero, il telefono chiede solo il nuovo. Chat e novità restano anche se il programma riparte."""

    KEEP = 3 * 86400

    def __init__(self, file: Path | None = None):
        self.lock = threading.Lock()
        self.boot = uuid.uuid4().hex[:8]
        self.items: collections.OrderedDict = collections.OrderedDict()
        self.photos: collections.OrderedDict = collections.OrderedDict()
        self.seq = 0
        self.n = 0
        self.file = file
        self._load()

    def _load(self):
        try:
            rows = json.loads(self.file.read_text(encoding="utf-8")) if self.file else []
            rows = [(x["who"], str(x["text"]), float(x["t"])) for x in rows if x["who"] in ("io", "claude", "news")]
        except (OSError, ValueError, TypeError, KeyError):
            rows = []
        for who, text, t in rows:
            if time.time() - t < self.KEEP:
                self._put(who, text, t)

    def _save(self):
        if self.file is None:
            return
        rows = [{"who": x["who"], "text": x["text"], "t": x["t"]} for x in self.items.values() if x["who"] != "act" and not x["photo"]][-150:]
        try:
            tmp = self.file.with_suffix(".tmp")
            tmp.touch(0o600)
            tmp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.file)
        except OSError as e:
            log.info("chat dell'app non salvata: %s", e)

    def _put(self, who, text, t=None, buttons=None, ref=None, photo=None) -> str:
        self.seq, self.n = self.seq + 1, self.n + 1
        i = f"f{self.n}"
        if photo:
            self.photos[i] = photo
            while len(self.photos) > 12:
                self.photos.popitem(last=False)
        self.items[i] = {"id": i, "seq": self.seq, "who": who, "t": t or time.time(), "text": text,
                         "buttons": buttons or [], "ref": ref, "photo": bool(photo)}
        while len(self.items) > 300:
            self.items.popitem(last=False)
        return i

    def add(self, who: str, text: str, t: float | None = None, buttons=None, ref=None, photo: bytes | None = None) -> str:
        with self.lock:
            i = self._put(who, text, t, buttons, ref, photo)
            self._save()
            return i

    def edit(self, ref, text: str, buttons=None) -> bool:
        """ref: l'id nell'app, oppure quello del messaggio di Telegram da cui è nato."""
        with self.lock:
            it = self.items.get(ref) if isinstance(ref, str) else next((x for x in reversed(self.items.values()) if x["ref"] == ref), None)
            if it is None:
                return False
            self.seq += 1
            it.update(text=text, buttons=buttons or [], seq=self.seq)
            self._save()
            return True

    def since(self, seq: int) -> list[dict]:
        with self.lock:
            return [{k: v for k, v in x.items() if k != "ref"} for x in self.items.values() if x["seq"] > seq]

    def allows(self, item: str, data: str) -> bool:
        """Si può premere solo un pulsante che c'è davvero."""
        with self.lock:
            it = self.items.get(item)
            return bool(it) and any(b.get("data") == data for row in it["buttons"] for b in row)

    def who(self, item: str) -> str:
        with self.lock:
            return (self.items.get(item) or {}).get("who", "")


def buttons_of(markup) -> list:
    """I pulsanti di Telegram come li usa l'app."""
    if isinstance(markup, str):
        try:
            markup = json.loads(markup)
        except ValueError:
            return []
    rows = (markup or {}).get("inline_keyboard") if isinstance(markup, dict) else markup
    out = [[{"text": str(b.get("text", "")), "data": b["callback_data"]} for b in row if b.get("callback_data")] for row in rows or []]
    return [r for r in out if r]


def plain(did: list) -> list[str]:
    """Cosa ha fatto il programma, in parole semplici: le posizioni uguali stanno in una riga sola."""
    from .buddy import _clean
    from .notifier import price
    out: collections.OrderedDict = collections.OrderedDict()
    for x in did:
        x = " ".join(_clean(str(x)).split())
        test, bad = x.startswith("[PROVA"), re.match(r"(RIFIUTATO|ERRORE|NON eseguito)", x)
        why = x.rsplit(": ", 1)[1] if bad and ": " in x else ""
        body = re.sub(r"^(OK|APERTO|RIFIUTATO|ERRORE|NON eseguito:?|\[PROVA[^\]]*\])\s*", "", x)
        m = re.match(r"modifica \S+ SL (\S+) TP ([^\s:]+)", body)
        o = re.match(r"(BUY|SELL) (\S+) \S+ (.*?), SL ([^,]+), TP ([^\s:]+)(?:.*?lotti ([\d.]+), prezzo ([\d.]+))?", body)
        c = re.match(r"chiusura (\S+)% ", body)
        if m:
            what = " e ".join(f"{n} a {price(float(v))}" for n, v in (("SL", m.group(1)), ("TP", m.group(2))) if re.fullmatch(r"[\d.]+", v))
            what = ("Non spostato: " if bad else "Spostato ") + what
        elif o:
            what = f"{'Non aperto' if bad else 'Aperto'} {o.group(1)}" + (
                f" {o.group(6).replace('.', ',')} lotti a {price(float(o.group(7)))}" if o.group(7) else "") + f", TP {o.group(5)}"
        elif c:
            what = ("Posizione non chiusa" if bad else "Posizione chiusa") if c.group(1) == "100" else \
                f"{'Non chiuso' if bad else 'Chiuso'} il {c.group(1)}% della posizione"
        else:
            what, why = body[:1].upper() + body[1:], ""
        why = re.sub(r"\s*\(codice \w+\)", "", why)
        what += (f" ({why})" if why else "") + (" (prova, niente ordini veri)" if test else "")
        if what:
            out[what] = out.get(what, 0) + 1
    return [k if n == 1 else f"Chiuse {n} posizioni" if k == "Posizione chiusa" else f"{k} · {n} posizioni" for k, n in out.items()]


def card(e: dict) -> dict:
    """Un messaggio del diario come lo mostra l'app: esito in una parola e cosa ha fatto, senza numeri delle posizioni."""
    from .claude_reader import outcome
    how = outcome(e.get("did"))
    quiet = e.get("kind") in ("none", "ignore", "tp_hit")
    state, word = {"opened": ("ok", "Aperto"), "done": ("ok", "Fatto"), "ignored as a repeat": ("off", "Doppione"),
                   "waiting for SL and TP": ("wait", "Aspetto SL e TP")}.get(how) or (
        ("no", "Non fatto") if how.startswith("NOT") else ("off", "Commento") if quiet else ("off", "Niente da fare"))
    read = re.sub(r"^(Gestione|Livelli|Info):\s*", "", str(e.get("read") or ""))
    read = re.sub(r"^SEGNALE (\w+) (\w+) \S+ —", lambda m: f"Segnale {m.group(1)}{'' if m.group(2) == 'MARKET' else ' ' + m.group(2)}:", read)
    if quiet and e.get("kind") != "tp_hit":
        read = "non è un'istruzione, solo un commento"
    why = "" if "ha letto il programma" in str(e.get("why")) else re.sub(r"^\d+[.,]\d+ s( · )?", "", str(e.get("why") or "")).split(" · il programma")[0]
    return {"id": e["id"], "t": e["t"], "text": e.get("text", ""), "edited": bool(e.get("edited")), "read": read[:1].upper() + read[1:], "why": why,
            "did": plain(e.get("did") or []), "state": state, "word": word, "key": e.get("key") if not quiet else None, "chan": e.get("chan") or "Mo",
            "who": "programma" if "ha letto il programma" in str(e.get("why")) or not e.get("why") else "Claude"}


class Phone:
    def __init__(self, engine):
        self.eng = engine
        self.keys = Keys(DATA_DIR / "iphone")
        self.feed = Feed(DATA_DIR / "iphone" / "chat.json")
        self.server = None
        self.error = ""
        self.port = PORT
        self.seen = 0.0                  # ultima volta che il telefono si è fatto vivo
        self.typing = 0
        self.got = (0, 0.0)              # (ultima novità arrivata sul telefono che hai in mano, quando)
        self._quote: tuple = (None, 0.0)
        self._ask = None                 # un messaggio alla volta
        self._lock = threading.Lock()
        self._one = threading.Lock()
        self._bars: dict = {}
        self._res: tuple = ({}, 0.0)
        self.web = hashlib.sha256(b"".join((WEB / n).read_bytes() for n in ("app.js", "app.css", "index.html"))).hexdigest()[:8] if WEB.exists() else ""

    # ---------------------------------------------------------------- acceso / spento
    @property
    def on(self) -> bool:
        return self.server is not None

    def start(self) -> bool:
        with self._lock:
            if self.server is not None:
                return True
            try:
                self.keys.ensure()
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                ctx.load_cert_chain(str(self.keys.cert), str(self.keys.key))
                srv = Server(("0.0.0.0", self.port), Handler)
                srv.phone, srv.tls, srv.token = self, ctx, self.keys.token()
            except Exception as e:      # noqa: BLE001 - senza app il programma lavora come sempre
                log.exception("app iPhone")
                self.error = ("la porta è già usata da un altro programma" if isinstance(e, OSError) and e.errno in (48, 98) else str(e))[:200]
                return False
            self.port = srv.server_address[1]
            self.error, self.server = "", srv
            threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True, name="iphone").start()
            return True

    def stop(self):
        with self._lock:
            srv, self.server = self.server, None
        if srv is not None:
            srv.shutdown()
            srv.server_close()

    def renew(self):
        """Scollega i telefoni: serve inquadrare di nuovo il QR."""
        self.keys.ensure()
        self.keys.renew()
        self.seen = 0.0
        if self.server is not None:
            self.server.token = self.keys.token()

    def link(self) -> str:
        """Quello che c'è nel QR: dove sta il Mac, la chiave e l'impronta del certificato."""
        d = {"h": addresses(), "p": self.port, "t": self.keys.token(), "f": self.keys.fingerprint()}
        return "copier://pair?d=" + base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).decode().rstrip("=")

    # ---------------------------------------------------------------- cosa succede sul Mac → chat dell'app
    def news(self, text: str, buttons=None) -> str:
        """È successa una cosa (aperto, chiuso, pareggio…): una riga nella pagina Trade."""
        if not self.on:
            return ""
        text = re.sub(r"\n*(?:<i>Messaggio del canale:</i>\s*)?<blockquote[\s\S]*?</blockquote>", "", text).strip()      # quello che ha scritto Mo sta nella pagina Mo
        return self.feed.add("news", text, buttons=buttons_of(buttons))

    async def read(self, item: str) -> bool:
        """L'hai già vista nell'app? Solo se la stai usando adesso: allora su Telegram non te la riscrive."""
        it = self.feed.items.get(item)
        if it is None or time.time() - self.got[1] > 4:
            return False
        end = time.monotonic() + 4
        while time.monotonic() < end:
            if self.got[0] >= it["seq"]:
                return True
            await asyncio.sleep(0.1)
        return False

    def told(self, text: str, markup=None, ref=None):
        """Una risposta del bot su Telegram: la stessa chat si vede nell'app."""
        if self.on:
            self.feed.add("claude", text, buttons=buttons_of(markup), ref=ref)

    def wrote(self, text: str):
        """Il capo ha scritto al bot su Telegram: si vede anche nell'app."""
        if self.on and text.strip():
            self.feed.add("io", html.escape(text.strip()[:1500], False))

    def bot(self, method: str, data: dict) -> dict | None:
        """Le risposte del bot mentre si parla dall'app. None = non è roba dell'app, vada su Telegram."""
        if not HERE.get():
            return None
        if method == "sendMessage":
            i = self.feed.add("act" if HERE.get() == "act" else "claude", data.get("text", ""), buttons=buttons_of(data.get("reply_markup")))
            return {"ok": True, "result": {"message_id": i}}
        if method == "editMessageText":
            self.feed.edit(data.get("message_id"), data.get("text", ""), buttons_of(data.get("reply_markup")))
        return {"ok": True, "result": {}}

    def after_bot(self, method: str, data: dict, res: dict):
        """Una cosa detta su Telegram: la stessa conversazione si vede anche nell'app."""
        if not self.on or not (res or {}).get("ok"):
            return
        if method == "sendMessage":
            self.told(data.get("text", ""), data.get("reply_markup"), ("tg", (res.get("result") or {}).get("message_id")))
        elif method == "editMessageText":
            self.feed.edit(("tg", data.get("message_id")), data.get("text", ""), buttons_of(data.get("reply_markup")))

    def photo(self, png: bytes, caption: str) -> dict:
        return {"ok": True, "result": {"message_id": self.feed.add("claude", caption or "", photo=png)}}

    # ---------------------------------------------------------------- quello che chiede il telefono (thread del servizio)
    def live(self, since: int, boot: str, me: bool = False) -> dict:
        """me: l'app è davanti a te e l'hai toccata da poco."""
        self.seen = time.time()
        if me and boot == self.feed.boot:
            self.got = (since, self.seen)
        eng = self.eng
        st = eng.status_snapshot()
        acc = st["account"] or {}
        gold = eng.resolve_symbol("XAUUSD") if st["mt5"] else None
        rows = [{"ticket": p["ticket"], "side": p["side"], "lots": p["volume"], "open": p["price_open"], "sl": p.get("sl") or 0,
                 "tp": p.get("tp") or 0, "profit": p["profit"], "gold": p["symbol"] == gold, "symbol": p["symbol"],
                 "now": p.get("price_current") or 0} for p in st["positions"]] if st["mt5"] else []
        orders = [{"ticket": o["ticket"], "type": o["type"], "lots": o["volume"], "price": o["price"], "sl": o.get("sl") or 0,
                   "tp": o.get("tp") or 0, "gold": o["symbol"] == gold} for o in st["orders"]] if st["mt5"] else []
        return {"web": self.web, "boot": self.feed.boot, "seq": self.feed.seq, "feed": self.feed.since(since if boot == self.feed.boot else 0),
                "typing": self.typing > 0, "quote": self.quote(gold), "mt5": st["mt5"], "telegram": st["telegram"],
                "claude": eng.buddy.on(), "read": len(eng.diary.entries) and eng.diary.entries[-1]["id"], "paused": st["paused"], "dry": st["dry_run"],
                "account": {"real": acc.get("trade_mode") == 2, "equity": acc.get("equity"), "ccy": acc.get("currency", "EUR"),
                            "today": st["today_pl"]} if acc and st["mt5"] else None,
                "positions": rows, "orders": orders}

    def quote(self, sym) -> dict | None:
        """Prezzo dell'oro di adesso (al massimo una lettura ogni 0,8 secondi, anche con due telefoni)."""
        if not sym:
            return None
        old, at = self._quote
        if time.monotonic() - at < 0.8:
            return old
        self._quote = (old, time.monotonic())
        try:
            q = self.eng.call(self.eng._quote(sym), 6)
        except Exception as e:      # noqa: BLE001
            log.info("prezzo per l'app: %s", e)
            q = None
        out = {"bid": q[0], "ask": q[1]} if q and q[0] else None
        self._quote = (out, time.monotonic())
        return out

    def candles(self, tf: str) -> dict:
        from .chart import fetch, parse_rates
        eng = self.eng
        if tf not in TFS:
            return {"error": "periodo sconosciuto"}
        sym = eng.resolve_symbol("XAUUSD") if eng.mt5_connected() else None
        if not sym:
            return {"error": "MetaTrader non è collegato"}
        with self._one:                      # un grafico alla volta: MetaTrader deve restare libero per gli ordini
            old = self._bars.get(tf)
            if old and old[0] == sym and time.monotonic() - old[1] < 5:
                return old[2]
            out = self._read(sym, tf, fetch, parse_rates)
            if "error" not in out:
                self._bars[tf] = (sym, time.monotonic(), out)
            return out

    def _read(self, sym: str, tf: str, fetch, parse_rates) -> dict:
        eng = self.eng
        try:
            text, err, now = eng.call(fetch(eng.bridge, {"action": "RATES", "symbol": sym, "tf": tf,
                                                         "from": int(time.time() - TFS[tf] * 86400), "to": 0}), 45)
        except Exception as e:      # noqa: BLE001
            log.info("grafico per l'app: %s", e)
            return {"error": "MetaTrader non risponde: riprovo tra poco"}
        if err:
            return {"error": err}
        off = eng.buddy.gold.offset(now) if tf != "D1" else 0          # le giornaliere restano sul loro giorno
        zone = time.localtime().tm_gmtoff if tf != "D1" else 0
        return {"tf": tf, "bars": [[b[0] - off + zone, b[1], b[2], b[3], b[4]] for b in parse_rates(text or "")[-BARS:]],
                "shift": zone}

    def read_days(self, day: str, every: bool) -> dict:
        """I messaggi di Mo di un giorno, dal più recente: cosa ha capito Claude e cosa ha fatto il programma."""
        dy = self.eng.diary
        days = dy.days()
        day = day if day in days else days[0] if days else ""
        rows = dy.of_day(day, not every) if day else []
        return {"days": days[:14], "day": day, "items": [card(e) for e in rows[:150]]}

    def results(self) -> dict:
        """Com'è finito ogni trade. MetaTrader si disturba al massimo ogni 20 secondi, e mai insieme a un grafico."""
        with self._one:
            if time.monotonic() - self._res[1] > 20 and self.eng.mt5_connected():
                try:
                    self._res = (self.eng.call(self.eng.diary_results(12), 20), time.monotonic())
                except Exception as e:      # noqa: BLE001
                    log.info("risultati per l'app: %s", e)
                    self._res = (self._res[0], time.monotonic())
            return self._res[0]

    def do(self, make, turn: bool = False, who: str = "chat") -> bool:
        """Esegue nel motore una cosa chiesta dal telefono, senza far aspettare il telefono: la risposta arriva nella chat."""
        loop = self.eng.loop
        if loop is None or not loop.is_running():
            return False

        async def job():
            HERE.set(who)
            self._ask = self._ask or asyncio.Lock()
            self.typing += 1
            try:
                if turn:                              # le domande a Claude una alla volta; un «sì, chiudi» non aspetta
                    async with self._ask:
                        await make()
                else:
                    await make()
            except Exception:       # noqa: BLE001
                log.exception("app iPhone")
                self.feed.add("act" if who == "act" else "claude", "😵 Ops, qualcosa è andato storto. Riprova tra un attimo.")
            finally:
                self.typing -= 1
        asyncio.run_coroutine_threadsafe(job(), loop)
        return True

    def post(self, path: str, d: dict) -> dict:
        self.seen = time.time()
        a = self.eng.assistant
        if path == "/api/say":
            text = " ".join(str(d.get("text") or "").split())[:1500]
            if not text:
                return {"ok": False}
            self.feed.add("io", html.escape(text, False))
            return {"ok": self.do(lambda: a.hear(text), turn=True)}
        if path == "/api/press":
            item, data = str(d.get("id") or ""), str(d.get("data") or "")
            if not self.feed.allows(item, data):
                return {"ok": False, "error": "Questo pulsante non vale più"}
            return {"ok": self.do(lambda: a.on_button(data, item), who="act" if self.feed.who(item) in ("act", "news") else "chat")}
        if path == "/api/ask":                       # i pulsanti dell'app: fanno solo la domanda, si esegue dopo il «sì»
            kind, t = str(d.get("do") or ""), d.get("ticket")
            if kind in ("pause", "resume"):
                return {"ok": self.do(lambda: a.do_pause("") if kind == "pause" else a.do_resume(""), who="act")}
            if kind not in ("c", "h", "b") or not (t is None or isinstance(t, int) and not isinstance(t, bool)):
                return {"ok": False}
            return {"ok": self.do(lambda: a.on_button(f"{kind}:{'all' if t is None else t}", None), who="act")}
        return {"ok": False}


# ============================================================================ servizio web
class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    phone: Phone
    tls: ssl.SSLContext
    token = ""

    def __init__(self, *a):
        self.slots = threading.BoundedSemaphore(32)
        self.bad: dict = {}
        super().__init__(*a)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(10)
            conn = self.tls.wrap_socket(request, server_side=True)       # qui e non in ascolto: chi è lento non blocca gli altri
            conn.settimeout(40)
            super().process_request_thread(conn, client_address)
        except (OSError, ValueError):
            self.shutdown_request(request)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        log.info("app iPhone: collegamento interrotto", exc_info=True)

    # chi sbaglia chiave dieci volte aspetta un minuto
    def blocked(self, ip: str) -> bool:
        n, t = self.bad.get(ip, (0, 0.0))
        return n >= 10 and time.monotonic() - t < 60

    def wrong(self, ip: str):
        n, t = self.bad.get(ip, (0, 0.0))
        if len(self.bad) > 500:
            self.bad.clear()
        self.bad[ip] = (1 if time.monotonic() - t > 60 else n + 1, time.monotonic())

    def cookie(self) -> str:
        return hmac.new(self.token.encode(), b"pagina", hashlib.sha256).hexdigest()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "copier", ""

    def log_message(self, *a):
        pass

    def _allowed(self) -> bool:
        srv, ip = self.server, self.client_address[0]
        if srv.blocked(ip):
            return False
        head = self.headers.get("Authorization", "")
        m = re.search(r"(?:^|;\s*)s=([0-9a-f]{64})(?:;|$)", self.headers.get("Cookie", ""))
        ok = hmac.compare_digest(head.encode("utf-8", "replace"), f"Bearer {srv.token}".encode()) or (
            m is not None and hmac.compare_digest(m.group(1), srv.cookie()))
        if not ok:
            srv.wrong(ip)
        return ok

    def _out(self, code: int, body: bytes, kind="application/json; charset=utf-8", cookie=False, cache=False):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=86400" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                                    "img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'")
        if cookie:
            self.send_header("Set-Cookie", f"s={self.server.cookie()}; Path=/; Secure; HttpOnly; SameSite=Strict")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, d, code=200):
        self._out(code, json.dumps(d, ensure_ascii=False).encode())

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if not self._allowed():
            self.close_connection = True
            self._json({"error": "chiave non valida"}, 401)
            return
        ph = self.server.phone
        try:
            q = dict(x.split("=", 1) for x in query.split("&") if "=" in x)
            if path in FILES:
                name, kind = FILES[path]
                self._out(200, (WEB / name).read_bytes(), kind, cookie=path == "/", cache=path.endswith(".ttf"))
            elif path == "/ping":
                self._json({"ok": True, "hosts": addresses()})
            elif path == "/api/live":
                since = q.get("since", "0")
                self._json(ph.live(int(since) if since.isdigit() else 0, q.get("boot", ""), q.get("me") == "1"))
            elif path == "/api/mo":
                self._json(ph.read_days(q.get("day", ""), q.get("all") == "1"))
            elif path == "/api/results":
                self._json(ph.results())
            elif path == "/api/candles":
                self._json(ph.candles(q.get("tf", "M5")))
            elif path.startswith("/photo/") and path[7:] in ph.feed.photos:
                self._out(200, ph.feed.photos[path[7:]], "image/png", cache=True)
            else:
                self._json({"error": "non c'è"}, 404)
        except (BrokenPipeError, ConnectionError, ssl.SSLError, TimeoutError):
            self.close_connection = True
        except Exception:       # noqa: BLE001
            log.exception("app iPhone")
            self._json({"error": "errore sul Mac"}, 500)

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        # l'intestazione X-App non la può mettere un altro sito: niente comandi arrivati da pagine estranee
        if not self._allowed() or self.headers.get("X-App") != "1" or not size.isdigit() or int(size) > 10000:
            self.close_connection = True
            self._json({"ok": False}, 401)
            return
        try:
            d = json.loads(self.rfile.read(int(size)) or b"{}")
            self._json(self.server.phone.post(self.path, d if isinstance(d, dict) else {}))
        except ValueError:
            self._json({"ok": False}, 400)
        except (BrokenPipeError, ConnectionError, ssl.SSLError, TimeoutError):
            self.close_connection = True
        except Exception:       # noqa: BLE001
            log.exception("app iPhone")
            self._json({"ok": False}, 500)
