"""L'app per iPhone con dati finti (prove e fotografie): python -m tests.phone_demo [secondi]. Stampa il link del QR."""
import asyncio
import os
import random
import sys
import time

from tests import test_buddy as T
from tests import test_fixes as F
from tests.test_fixes import CID

SIGNAL = "Gold buy now 4419 - 4416\n\nSL: 4413\n\nTP: 4422\nTP: 4424\nTP: 4430"


RULE = ('{"items": [{"on": "signal", "if": {"says": {"meaning": "dice che il trade è rischioso", "words": ["high risk", "risky"]}}, "do": "lots", '
        '"percent": 50}], "remove": [], "say": ""}')


class Demo:
    """Claude finto per le fotografie."""

    def __init__(self, exe, model, system):
        self.asked = 0

    def alive(self):
        return True

    def close(self):
        pass

    def ask(self, text, timeout):
        time.sleep(1)
        if "HE WRITES:" in text:
            return RULE
        if text.rstrip().endswith("metti metà lotto"):       # detto in chat: è una regola
            return '{"say": "", "ask": null, "order": null, "cancel": [], "rule": "se Mo scrive high risk metti metà lotto"}'
        if "UPDATE" in text:
            return '{"say": "Siamo dentro capo: tre posizioni piccole, ognuna col suo TP e tutte protette dallo SL. Ora lasciamolo lavorare 🤞"}'
        return ('{"say": "Capo, l\'oro sta tirando il fiato dopo la salita di stamattina.\\n\\nPer il nostro buy guarderei la zona 4425: se la '
                'passa, il primo TP è a un passo. Sotto, lo SL ci protegge.", "ask": null, "order": null, "cancel": []}')


async def demo(phone_port=0):
    L = await F.Lab().start()
    T.candles(L.ea, 4418.5, drift=0.03, seed=11)
    L.ea.quotes, L.mid = True, 500
    e = L.eng
    await L.reset(4418.5)
    e.settings.update({"iphone": True, "claude_mode": "watch", "buddy": True, "fixed_lot": 0.02})
    e.setups.create("Prudente", {"fixed_lot": 0.01, "tp_pick": [1]})
    e.setups.create("Giorno di notizie", {"follow_partial": False})
    e.claude.find = lambda: "/finto"
    e.claude.pause_until = time.time() + 1e6
    e.buddy.make = Demo
    e.iphone.port = phone_port
    e.tg_authorized = True
    e.tg = type("Tg", (), {"is_connected": lambda self: True})()
    now = time.time()
    e.past = {CID: [{"id": i + 1, "t": now - 5400 + i * 900, "text": t} for i, t in enumerate((
        "Good morning traders ☀️ Gold is holding well, I'm watching 4416 for a buy",
        "Price is coming to our zone, be ready 👀", "No rush. We wait for confirmation"))]}
    if not await asyncio.to_thread(e.iphone.start):
        raise SystemExit("servizio non partito: " + e.iphone.error)
    return L


def note(self, fmt, *a):
    """Cosa chiede il telefono (senza ripetere le letture di ogni secondo)."""
    if "/api/live" not in str(a) or not SEEN:
        SEEN.append(1) if "/api/live" in str(a) else None
        print("RICHIESTA", str(a[0]).split("?")[0], a[1:2], flush=True)


SEEN: list = []


async def main():
    from app import iphone
    iphone.Handler.log_message = note
    L = await demo(int(os.environ.get("PHONE_PORT", "0")))
    e = L.eng
    ph = e.iphone
    ph.live(0, "")
    print("LINK", ph.link(), flush=True)
    print("PORT", ph.port, flush=True)
    end = time.time() + float(sys.argv[1] if len(sys.argv) > 1 else 60)
    wait = float(os.environ.get("SIGNAL_AFTER", "3"))
    start, sent = time.time(), False
    px = 4418.5
    while time.time() < end:
        await asyncio.sleep(0.5)
        px += random.gauss(0.03, 0.12)
        L.ea.price["XAUUSD.m"] = round(px, 2)
        for p in L.ea.positions.values():
            p["profit"] = round((px - p["price"]) * p["volume"] * 100, 2)
        await L.refresh()
        if not sent and time.time() - start > wait:
            sent = True
            await L.send(SIGNAL)
            print("SEGNALE", flush=True)
            if os.environ.get("STORIA"):               # qualche messaggio in più, per la pagina «Mo»
                await L.send("Nice reaction from our zone, well done everyone 🔥")
                await L.send("Set breakeven now team, risk free 🙏")
                await L.send("Move SL to 4414")

if __name__ == "__main__":
    asyncio.run(main())
    os._exit(0)
