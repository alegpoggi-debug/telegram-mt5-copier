"""«Claude gestisce il rischio» (SPERIMENTALE, 3.81). Chi usa il programma dice quanto del conto può perdere al massimo in un
trade e, se vuole, com'è fatto; Claude decide per ogni segnale quali TP seguire, con che lotti e quando mettere il
pareggio, e quanto chiudere quando il canale dice solo «prendete profitto».

Claude propone, il programma controlla: il tetto lo fanno rispettare i conti qui sotto, non la parola di Claude. Il saldo
non esce mai dal Mac: a Claude arrivano solo percentuali del conto.

Per toglierlo: questo file, la scheda «sperimentale» di gui.py, le chiavi claude_risk* e le righe con «risk.» in engine.py.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time

log = logging.getLogger("risk")

EVERY = 10 * 60              # ogni quanto si rileggono valore del punto e ultimi risultati
RULES = """

RISK MANAGER (only when the prompt has a RISK block). You also manage the owner's money, like a careful professional who knows
him. Amounts are % of his account. Add these keys to the JSON:
- with "open" and "levels": "plan": {"legs": [{"tp": 1, "lots": 0.02}, ...], "be": 1|2|3|"channel", "why": "max 15 words in Italian"}
  "legs": one position for each target you follow (tp = its number in the message, 1 = nearest), lots in steps of 0.01.
  "be": the target at which the program moves all stops to entry by itself, or "channel" = only when the channel says so.
- with "close_part" when the message gives no amount: "take": the % of the open lots you would close now (10-90).
How to decide:
- The loss at the stop = sum of lots x distance between entry and stop. It must stay within the limit: that is a ceiling, not a
  goal. Use most of it only for a clean setup at a good price; clearly less when the stop is wide, targets are near compared with the stop,
  the price is at the bad end of the zone, other trades are open, the day or the last trades are going badly, or the message
  itself says high risk / low lots. Never raise the risk to recover losses.
- Choose the targets from what the trade offers and from the owner: near targets are hit more often, far ones pay more. With room
  for only one or two positions prefer targets that are realistic; with more room spread them and put more lots on the near ones.
- Obey what the owner says about himself, unless it breaks the limit.
- If one 0.01 position fits in the limit, open at least that one: whether to trade is not your choice here. If not even that
  fits, give "legs": []."""


def mode(s: dict) -> str:
    m = s.get("claude_risk", "off")
    if s.get("claude_mode", "on") != "on" or s.get("reverse"):
        return "off"
    return m if m in ("on", "watch") else "off"


def with_plan(s: dict, sig: dict | None) -> dict:
    """Le impostazioni di un trade gestito da Claude: valgono le scelte del suo piano finché è aperto."""
    plan = (sig or {}).get("plan")
    if not plan:
        return s
    be = plan.get("be")
    return dict(s, multi_tp_mode="split", tp_pick=[], max_tps=0, _pick=plan["tps"], be_on_tp1=isinstance(be, int),
                be_tp_n=be if isinstance(be, int) else 1, be_after_points=0, follow_breakeven=be == "channel",
                scale_in=False)


def choices(s: dict, sig: dict | None) -> str | None:
    """Le scelte da dire a Claude quando TP e pareggio li decide lui: quelle del piano del trade aperto."""
    if mode(s) != "on" and not (sig or {}).get("plan"):
        return None
    from .claude_reader import owner_choices
    now = owner_choices(with_plan(s, sig)).split("; ", 1)[1] if (sig or {}).get("plan") else \
        owner_choices(s).split("; ", 2)[2]
    return ("for the open trade: " if (sig or {}).get("plan") else "") + now + \
        "; targets, lots and breakeven of new trades: you decide them with \"plan\""


class RiskBrain:
    def __init__(self, engine):
        self.eng = engine
        self.unit: dict[str, float] = {}       # simbolo → soldi persi da 1 lotto se il prezzo si muove di 1,0
        self.last: list[float] = []            # ultimi trade chiusi, soldi, dal più vecchio
        self.at = -1e9
        self.task = None

    # ---------------------------------------------------------------- dati
    def equity(self) -> float:
        a = (self.eng.state or {}).get("account") or {}
        try:
            return max(0.0, min(float(a["equity"]), float(a.get("balance") or a["equity"])))
        except (KeyError, TypeError, ValueError):
            return 0.0

    def tick(self):
        """Ogni tanto, in sottofondo: così quando arriva un segnale i numeri sono già pronti."""
        if mode(self.eng.settings.get()) == "off" or time.monotonic() - self.at < EVERY or self.eng.bridge is None:
            return
        if self.task is None or self.task.done():
            self.at = time.monotonic() - (0 if self.unit else EVERY - 30)      # finché mancano i dati riprova presto
            self.task = asyncio.ensure_future(self.refresh())

    async def refresh(self):
        try:
            await self._unit(self.eng.resolve_symbol("XAUUSD") or "XAUUSD", fresh=True)
            deals, _now = await self.eng.assistant._deals(7)
            tot: dict = {}
            for d in self.eng.assistant._ours(deals):
                k = self.eng.db.key_for(d["pos"], d.get("comment", ""))
                if k is not None:
                    tot[k] = tot.get(k, 0.0) + d["profit"]
            alive = {self.eng.db.key_for(p["ticket"], p.get("comment", "")) for p in self.eng.my_positions()}
            self.last = [round(tot[k], 2) for k in sorted(tot) if k not in alive][-8:]
        except Exception as e:      # noqa: BLE001 - senza questi dati si decide lo stesso
            log.warning("dati per il rischio: %s", e)

    async def _unit(self, sym: str, fresh=False) -> float | None:
        if fresh or sym not in self.unit:
            v = await self.eng.assistant._value_per_price(sym)
            if v:
                self.unit[sym] = v
        return self.unit.get(sym)

    def risk_of(self, key=None) -> float:
        """Soldi a rischio adesso (fino agli SL) nelle posizioni e negli ordini: di un segnale, o di tutti."""
        tot = 0.0
        for it in self.eng.my_positions() + self.eng.my_orders():
            if key is not None and self.eng.db.key_for(it["ticket"], it.get("comment", "")) != key:
                continue
            entry, sl = it.get("price_open") or it.get("price"), it.get("sl")
            if not entry or not sl:
                continue
            buy = "buy" in str(it.get("side") or it.get("type") or "").lower()
            tot += max(0.0, (entry - sl) if buy else (sl - entry)) * it["volume"] * self.unit.get(it["symbol"], 0.0)
        return tot

    # ---------------------------------------------------------------- cosa sa Claude
    def context(self, s: dict) -> str | None:
        try:
            return self._context(s)
        except Exception:      # noqa: BLE001 - il messaggio si legge lo stesso
            log.exception("dati del rischio per Claude")
            return None

    def _context(self, s: dict) -> str | None:
        if mode(s) == "off":
            return None
        eq, unit = self.equity(), self.unit.get(self.eng.resolve_symbol("XAUUSD") or "XAUUSD")
        if not eq or not unit:
            return None
        rows = [f"limit for one trade, all its positions together: {s['claude_risk_pct']:g}% of the account",
                f"0.01 lots lose {unit / 100 / eq * 100:.3g}% of the account for each 1.0 the price moves against",
                f"at most {s['max_lot_per_trade']:g} lots per position, {max(0, s['max_open_trades'] - len(self.eng.my_positions() + self.eng.my_orders()))} "
                f"positions still free", f"already at risk in open trades: {self.risk_of() / eq * 100:.2g}%"]
        day = self.eng.day or {}
        if day.get("start_equity"):
            rows.append(f"today: {(float(self.eng.state['account']['equity']) / day['start_equity'] - 1) * 100:+.2g}%")
        if self.last:
            rows.append("last closed trades, oldest first: " + ", ".join(f"{x / eq * 100:+.2g}%" for x in self.last))
        seen = [(len(g.get("tps") or []), int(g["tp_seen"])) for g in list(self.eng.db.data["signals"].values())[-40:]
                if g.get("tickets") and g.get("tp_seen") is not None]
        if len(seen) >= 8:
            rows.append(f"targets touched while a position was still open, last {len(seen)} signals: " + ", ".join(
                f"TP{n} {sum(1 for t, x in seen if x >= n) * 100 // len(seen)}%" for n in (1, 2, 3)))
        about = " ".join(str(s.get("claude_risk_about") or "").split())[:300]
        if about:
            rows.append(f"the owner says about himself: «{about}»")
        return "\n".join("- " + x for x in rows)

    def hint(self, pct: float) -> str:
        """Per la finestra: quanto sono quei soldi e quanti lotti ci stanno, con uno Stop Loss tipico di Mo (6 dollari)."""
        eq, unit = self.equity(), next(iter(self.unit.values()), None)
        if not eq:
            return "Collega MetaTrader per vedere quanto sono in soldi."
        cur = ((self.eng.state or {}).get("account") or {}).get("currency") or ""
        money = eq * pct / 100
        out = f"Sul tuo conto sono circa {money:,.2f} {cur}.".replace(",", " ").replace(".", ",", 1) if money >= 0.01 else ""
        unit = unit or 100.0                                   # oro: 1 lotto = 100 once
        n = int(money / (6 * unit / 100) + 1e-6)
        return out + (f" Con uno SL a 6 dollari ci stanno {n / 100:.2f} lotti in tutto.".replace(".", ",", 1) if n else
                      f" Attenzione: con uno SL a 6 dollari anche 0,01 lotti rischiano di più ({6 * unit / eq:.1f}%), quindi quei "
                      "trade non si aprirebbero.")

    # ---------------------------------------------------------------- dal piano agli ordini
    def _legs(self, plan, n_tps: int, s) -> tuple[list[tuple[int, int]], object, str]:
        """Il piano di Claude ripulito: [(numero del TP, centesimi di lotto)], pareggio, motivo. Legs vuote = inutilizzabile."""
        plan = plan if isinstance(plan, dict) else {}
        out: dict[int, int] = {}
        for x in plan.get("legs") if isinstance(plan.get("legs"), list) else []:
            try:
                n, c = int(x["tp"]), int(float(x["lots"]) * 100 + 1e-6)
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if 1 <= n <= n_tps and c >= 1:
                out[n] = min(c, int(s["max_lot_per_trade"] * 100 + 1e-6))
        be = plan.get("be")
        be = be if be == "channel" or (isinstance(be, int) and not isinstance(be, bool) and 1 <= be <= 3) else 1
        why = " ".join(str(plan.get("why") or "").split())[:140]
        return sorted((n, c) for n, c in out.items() if c), be, why

    async def apply(self, r: dict, s: dict, key: int) -> tuple[dict, list[str], str | None]:
        """Prima di aprire: (impostazioni con le scelte di Claude, righe per il registro, motivo per NON aprire)."""
        m = mode(s)
        if m == "off":
            return s, [], None
        sig = self.eng.db.get(key) or {}
        sym = self.eng.resolve_symbol(r.get("symbol") or "XAUUSD") or "XAUUSD"
        eq, unit = self.equity(), await self._unit(sym)
        if not eq or not unit:
            why = "gestione del rischio di Claude: non so quanto vale il punto o quanto c'è sul conto"
            return s, [why], None if m == "watch" or s["dry_run"] else why
        q = await self.eng._quote(sym) if self.eng.bridge is not None else None
        dist = self.distance(r, s, q)
        if not dist:
            why = "gestione del rischio di Claude: senza Stop Loss non posso calcolare quanto rischi"
            return s, [why], None if m == "watch" else why
        limit = eq * float(s["claude_risk_pct"]) / 100
        fit = int(limit / (dist * unit / 100) + 1e-6)                # centesimi di lotto che ci stanno
        if fit < 1:
            why = (f"0,01 lotti con questo Stop Loss rischiano il {dist * unit / eq:.1f}% del conto, più del "
                   f"{s['claude_risk_pct']:g}% che hai scelto")
            return s, ["gestione del rischio di Claude: " + why], None if m == "watch" else why
        n_tps = max(1, len(r.get("tps") or r.get("tp_pips") or []))
        legs, be, why = self._legs(r.get("plan"), n_tps, s)
        who = "Claude"
        if not legs:                                                 # nessun piano: uno prudente, metà del tetto, dal TP1
            who, be, why = "programma", 1, "Claude non ha dato un piano: metà del rischio, dai TP vicini"
            legs = [(i + 1, 1) for i in range(min(n_tps, 3, max(1, fit // 2)))]
        free = s["max_open_trades"] - len(self.eng.my_positions() + self.eng.my_orders())
        legs = self.cut(legs[:free] if free > 0 and not s["dry_run"] else legs, fit)
        tot = sum(c for _n, c in legs)
        text = (f"piano di {who}: " + ", ".join(f"TP{n} {c / 100:g} lotti" for n, c in legs)
                + f" · rischio {tot * dist * unit / eq:.1f}% del conto (tetto {s['claude_risk_pct']:g}%) · pareggio "
                + (f"al TP{be}" if isinstance(be, int) else "quando lo dice il canale") + (f" · {why}" if why else ""))
        if m == "watch":
            return s, ["Claude, solo a guardare: " + text], None
        plan = {"tps": [n for n, _c in legs], "be": be, "pct": round(float(s["claude_risk_pct"]), 3), "why": why}
        if sig:
            sig["plan"] = plan
            self.eng.db.save()
        return dict(with_plan(s, {"plan": plan}), lot_mode="fixed", lot_split="", _lots=[c / 100 for _n, c in legs]), [text], None

    @staticmethod
    def distance(r, s, q=None) -> float:
        """Quanto prezzo c'è tra l'entrata peggiore possibile e lo SL, spread compreso. 0 = non si sa."""
        buy, pt = r.get("side") == "buy", q[2] if q else 0.01
        extra = float(s.get("sl_adjust_points") or 0) * pt + (max(0.0, q[1] - q[0]) if q else 0.0)
        if r.get("sl") is None:
            pts = r["sl_pips"] * 10 if r.get("sl_pips") else s["default_sl_points"] if s["no_sl_mode"] == "default" else 0
            return max(0.0, pts * pt + extra) if pts else 0.0
        ref = [x for x in (r.get("entry"), r.get("entry2")) if x]
        if r.get("order_type", "market") == "market" and q:
            px = q[1] if buy else q[0]
            if ref and s.get("zone_wait"):              # fuori dalla zona non entra: aspetta che il prezzo ci torni
                far = float(s.get("zone_margin_points") or 0) * pt
                px = min(px, max(ref) + far) if buy else max(px, min(ref) - far)
            ref.append(px)
        if not ref:
            return 0.0
        return max(0.0, (max(ref) - r["sl"] if buy else r["sl"] - min(ref)) + extra)

    @staticmethod
    def cut(legs, fit: int) -> list[tuple[int, int]]:
        """Riduce i lotti finché stanno nel tetto: in proporzione, e se non basta si tolgono i TP più lontani."""
        tot = sum(c for _n, c in legs)
        if tot <= fit:
            return list(legs)
        out = [[n, max(1, c * fit // tot)] for n, c in legs]
        while sum(c for _n, c in out) > fit:
            big = max(out, key=lambda x: (x[1], x[0]))
            if big[1] > 1:
                big[1] -= 1
            else:
                out.pop()
        return [(n, c) for n, c in out]

    async def trim(self, orders: list[dict], key, s) -> tuple[list[dict], str | None]:
        """Ultimo controllo prima dell'invio, anche per le entrate aggiunte dopo: con quello che è già aperto il trade non
        supera mai il tetto. I lotti si riducono, mai il contrario."""
        plan = (self.eng.db.get(key) or {}).get("plan") if key else None
        if not plan or not orders:
            return orders, None
        sym = orders[0]["symbol"]
        eq, unit = self.equity(), await self._unit(sym)
        if not eq or not unit:
            return [], "non riesco a calcolare il rischio"
        q = await self.eng._quote(sym) if self.eng.bridge is not None else None
        left = eq * plan["pct"] / 100 - self.risk_of(key)
        out = []
        for o in orders:
            buy = o["side"] == "BUY"
            entry = (q[1] if buy else q[0]) if q and o["otype"] == "MARKET" else o["price"] or o["entry_ref"]
            pt = q[2] if q else 0.01
            d = ((entry - o["sl"]) if buy else (o["sl"] - entry)) if o["sl"] and entry else o["sl_points"] * pt
            d += float(o.get("sl_adj") or 0) * pt + (q[1] - q[0] if q else 0.0)
            if d <= 0:
                continue
            want = o["volume"] or (o.get("risk_money") or 0) / (d * unit)
            c = min(int(want * 100 + 1e-6), int(math.floor(left / (d * unit / 100) + 1e-6)))
            if c < 1:
                continue
            left -= c * d * unit / 100
            out.append(dict(o, volume=c / 100, risk_money=0.0))
        return out, None if out else f"supererebbe il {plan['pct']:g}% del conto che hai scelto per ogni trade"
