"""Demo o Reale: su quale conto si aprono le operazioni (3.76).

Nella Home si sceglie «Demo» o «Reale». Da quel momento:
- il programma apre operazioni SOLO se il conto collegato in MetaTrader è di quel tipo (controllo rifatto subito prima di
  ogni ordine): se in MetaTrader ce n'è un altro, non apre niente e lo dice;
- se serve, chiude MetaTrader e lo riapre su quel conto. Le password le conosce solo MetaTrader («Salva password»): qui si
  ricorda solo il numero dell'ultimo conto demo e reale visti, in un file sul Mac.
Finché non si sceglie niente vale il conto collegato, come prima. Con operazioni del programma aperte non si cambia: sul
conto lasciato nessuno seguirebbe più il canale.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

log = logging.getLogger(__name__)
NAMES = {"demo": "Demo", "real": "Reale"}
WAIT_BACK = 120            # secondi per rivedere MetaTrader collegato dopo il riavvio
SETTLE = 25                # collegato da tanto ma sul conto di prima: il cambio non è riuscito
BY_HAND = "In MetaTrader, nel Navigatore a sinistra sotto «Conti», fai doppio clic sul conto {}."


def kind_of(acc) -> str | None:
    """«demo», «real» o None (MetaTrader non ha ancora detto quale conto è)."""
    if not acc or str(acc.get("login") or "0").strip() in ("", "0"):
        return None
    return "real" if acc.get("trade_mode") == 2 else "demo"          # le gare (contest) non sono soldi veri


class Accounts:
    def __init__(self, engine, path):
        self.engine, self.path = engine, path
        self.busy = ""                     # «demo»/«real» mentre MetaTrader si riavvia
        self.last = None                   # ultimo conto visto (numero e server)
        self.warned = None
        self.sleep = asyncio.sleep
        self.now = time.time
        try:
            self.known = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(self.known, dict):
                self.known = {}
        except (OSError, ValueError):
            self.known = {}

    @property
    def pick(self) -> str:
        p = self.engine.settings.get().get("account_pick")
        return p if p in NAMES else ""

    # ------------------------------------------------------------ ogni secondo
    def observe(self, acc) -> bool:
        """Ricorda i conti visti. True se il conto è cambiato rispetto a prima."""
        kind = kind_of(acc)
        if kind is None:
            return False
        me = (str(acc["login"]), acc.get("server") or "")
        if (self.known.get(kind) or {}).get("login") != me[0]:
            self.known[kind] = {"login": me[0], "server": me[1]}
            try:
                self.path.write_text(json.dumps(self.known), encoding="utf-8")
            except OSError as e:
                log.warning("conti: %s", e)
        changed = self.last is not None and self.last != me
        self.last = me
        if not self.busy:
            wrong = bool(self.pick) and kind != self.pick
            if wrong and self.warned != me:
                self.engine.ui.on_log(f"⚠ In MetaTrader è collegato il conto {NAMES[kind]}, ma hai scelto {NAMES[self.pick]}: "
                                      "non apro niente finché non coincidono.", "warn")
            self.warned = me if wrong else None
        return changed

    def block(self, acc) -> str | None:
        """Perché adesso non si può aprire (None = si può)."""
        if self.busy:
            return f"sto passando al conto {NAMES[self.busy]}"
        if not self.pick:
            return None
        kind = kind_of(acc)
        if kind is None:
            return "MetaTrader non dice ancora quale conto è collegato"
        if kind != self.pick:
            return f"hai scelto il conto {NAMES[self.pick]}, ma in MetaTrader è collegato quello {NAMES[kind]}"
        return None

    # ------------------------------------------------------------ il pulsante
    async def switch(self, kind: str) -> tuple[bool, str]:
        """(scelta accettata, cosa dire). Il riavvio di MetaTrader continua in sottofondo."""
        eng = self.engine
        if kind not in NAMES:
            return False, "conto sconosciuto"
        if self.busy:
            return False, f"Sto già passando al conto {NAMES[self.busy]}: aspetta che finisca."
        self.busy = kind                                    # da qui nessuna nuova apertura
        started = False
        try:
            live = eng.mt5_connected()
            if live:
                await self.sleep(2.5)                       # un ordine già partito fa in tempo a comparire
                eng.state = eng.bridge.read_state() or eng.state
            now = kind_of((eng.state or {}).get("account")) if live else None
            if now is not None and now != kind:
                n = len(eng.my_positions()) + len(eng.my_orders())
                if n:
                    return False, (f"Sul conto {NAMES[now]} hai {n} operazion{'e aperta' if n == 1 else 'i aperte'} del "
                                   "programma. Se cambio adesso, nessuno segue più il canale su quelle. Chiudile o "
                                   "aspetta che finiscano, poi cambia conto.")
            eng.settings.update({"account_pick": kind, **({"allow_real": True} if kind == "real" else {})})
            name = NAMES[kind]
            if now == kind:
                return True, f"Fatto: apro operazioni solo sul conto {name}, che è già collegato."
            if not live:
                return True, (f"Scelto il conto {name}. MetaTrader adesso non è collegato: quando torna apro solo se il "
                              "conto è quello giusto.")
            hand = BY_HAND.format(name)
            login = (self.known.get(kind) or {}).get("login")
            if not login:
                return True, (f"Scelto il conto {name}, ma non l'ho ancora mai visto. {hand} Se non c'è: File → «Accedi al "
                              "conto di trading», con «Salva password» spuntato. La prossima volta provo da solo. Intanto "
                              "non apro niente.")
            app = await asyncio.to_thread(eng.keeper.app) if eng.keeper.enabled else None
            if app is None:
                return True, f"Scelto il conto {name}. {hand} Finché non è collegato non apro niente."
            started = True
            self.task = asyncio.ensure_future(self._restart(kind, login, app))
            return True, (f"Chiudo MetaTrader e lo riapro sul conto {name}: può volerci un minuto o due. Intanto non apro "
                          "niente.")
        finally:
            if not started:
                self.busy = ""

    async def _restart(self, kind, login, app):
        eng, name = self.engine, NAMES[kind]
        hand = BY_HAND.format(name) + " Finché non è collegato non apro niente."
        ok, msg = False, ""
        try:
            eng.ui.on_log(f"Passo al conto {name}: chiudo e riapro MetaTrader…", "info")
            if not await asyncio.to_thread(eng.keeper.ops["close_gently"], app):
                msg = "MetaTrader non si è chiuso (non l'ho forzato). " + hand
            elif not await asyncio.to_thread(eng.keeper.ops["open_login"], app, login):
                msg = "Non sono riuscito a riaprire MetaTrader: aprilo tu. " + hand
            else:
                ok = await self._wait(kind)
                msg = f"✔ Conto {name} collegato: da adesso apro solo lì." if ok else \
                    f"MetaTrader non è passato da solo al conto {name}. " + hand
        except Exception as e:      # noqa: BLE001
            log.exception("cambio conto")
            msg = f"Cambio conto non riuscito ({type(e).__name__}). " + hand
        finally:
            self.busy = ""
            eng.keeper.down_since = None                    # il guardiano di MetaTrader riparte da qui
        eng.ui.on_log(msg, "ok" if ok else "warn")

    async def _wait(self, kind) -> bool:
        """Aspetta il ponte sul conto giusto. Lo stato scritto prima della chiusura non conta (diventa vecchio)."""
        eng, t0, since = self.engine, self.now(), None
        while self.now() - t0 < WAIT_BACK:
            await self.sleep(1)
            if self.now() - t0 < 6 or not eng.mt5_connected():
                since = None
                continue
            since = since or self.now()
            if kind_of((eng.bridge.read_state() or {}).get("account")) == kind:
                return True
            if self.now() - since > SETTLE:
                return False
        return False
