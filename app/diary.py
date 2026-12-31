"""Diario di Claude (TEMPORANEO: serve a insegnargli come vuoi che si comporti, poi si può togliere).

Per ogni messaggio del canale: cosa ha capito, cosa ha fatto il programma, com'erano le operazioni in quel momento.
Nella pagina Claude si segna «Giusto» o «Sbagliato»: la correzione diventa una regola che Claude riceve da subito.
Le regole possono solo frenare o cambiare un'azione, mai far aprire operazioni che il canale non ha dato.

Per toglierlo: questo file, la parte «diario» di gui.py e le righe con «diary» in engine.py e claude_reader.py.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("diario")

DAYS = 10                    # giorni che si tengono
MAX_RULES = 40
MAX_TEXT = 400
PAST = "past"                # al posto del giorno: i messaggi di prima, riletti per prova

INTRO = """

RULES WRITTEN BY THE OWNER, in Italian. They win over the rules above. Each one comes from a mistake you made on the
quoted message: apply it to similar messages too, looking at the lots, entries and gains of the open positions. They may
only turn an order of the channel into "none" or into another action; they never turn chatter into an order and never
open a trade the channel has not given. If one of them decided your answer, start "why" with "regola N:"."""


WHAT = {"breakeven": "SL a pareggio", "partial": "prendere profitto", "close": "chiudere tutto", "close_worst": "chiudere le entrate peggiori",
        "add_entry": "aggiungere entrate", "move_sl": "spostare lo SL", "move_tp": "spostare il TP", "cancel": "cancellare gli ordini", "levels": "SL e TP"}


def tag(e: dict) -> tuple[str, str]:
    """(tipo, etichetta) di un messaggio: "signal", "order", "update", "vip" o "chat"."""
    k = e.get("kind")
    if k == "signal":
        return "signal", "SEGNALE" if "SL nessuno" not in str(e.get("read")) else "SEGNALE IN ARRIVO"
    if k in WHAT:
        pct = re.search(r"parziale\s+(\d+)%", str(e.get("read") or ""))
        return "order", "ORDINE · " + WHAT[k] + (f" ({pct.group(1)}%)" if pct else "")
    if any(str(x).startswith(("Avrebbe fatto", "regola tua")) and "Si chiude in guadagno" not in str(x) for x in e.get("did") or []):
        return "order", "LA TUA REGOLA"
    if e.get("m") == "vip":
        return "vip", "TRADE SOLO DEL VIP"
    if k == "tp_hit" or e.get("m") == "update":
        return "update", "AGGIORNAMENTO"
    return "chat", "COMMENTO"


def results(e: dict) -> list[str]:
    """Cosa ha fatto (o avrebbe fatto), senza parole da macchina."""
    out = []
    for x in e.get("did") or []:
        x = re.sub(r"\s*#\d+", "", re.sub(r"^Avrebbe fatto:\s*", "", str(x))).strip()
        for a, b in (("Avrebbe aperto", "Apre"), ("Avrebbe chiuso", "Chiude"), ("Avrebbe aspettato", "Aspetta"), ("Avrebbe corretto", "Corregge")):
            x = x.replace(a, b)
        x = re.sub(r"\bXAUUSD\S*\s*", "", x).strip()
        x = x[:1].upper() + x[1:]
        if x and x not in out:
            out.append(x)
    return out


def reason(e: dict) -> str:
    """Il perché di Claude, senza i secondi e senza cosa avrebbe letto il programma."""
    parts = [x for x in str(e.get("why") or "").split(" · ") if not re.fullmatch(r"\d+(?:\.\d+)? s", x) and not x.startswith("il programma avrebbe letto")]
    return " · ".join(parts)


class Diary:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.entries: list[dict] = []
        self.rules: list[dict] = []
        self.past: list[dict] = []              # «Rivedi i messaggi di prima» (replay.py): l'ultima prova
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            self.entries = [e for e in d.get("entries", []) if isinstance(e, dict) and "id" in e]
            self.rules = [r for r in d.get("rules", []) if isinstance(r, dict) and r.get("text")]
            self.past = [e for e in d.get("past", []) if isinstance(e, dict) and "id" in e]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            try:                                   # file rovinato: si mette da parte, non si cancella
                path.replace(path.with_name(path.stem + ".rovinato.json"))
            except OSError:
                pass

    def _save(self):
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"entries": self.entries, "rules": self.rules, "past": self.past},
                                      ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as e:       # il diario non deve mai fermare la copia
            log.warning("diario non salvato: %s", e)

    # ---------------------------------------------------------------- messaggi
    def add(self, **e) -> dict:
        with self.lock:
            now = time.time()
            e = dict(e, id=self._next_id(), t=now, ok=None, note="", text=str(e.get("text") or "")[:1000])
            self.entries = [x for x in self.entries if x.get("t", 0) > now - DAYS * 86400] + [e]
            self._save()
            return e

    def _next_id(self) -> int:
        return max([x["id"] for x in self.entries + self.past] + [int(r.get("entry") or 0) for r in self.rules], default=0) + 1

    # ---------------------------------------------------------------- messaggi di prima
    def past_clear(self):
        with self.lock:
            self.past = []

    def past_add(self, **e) -> dict:
        with self.lock:
            e = dict(e, id=self._next_id(), ok=None, note="", past=True, text=str(e.get("text") or "")[:1000])
            self.past = self.past + [e]
            return e

    def radar(self, eid: int, res: dict) -> bool:
        """Com'è andato il segnale sul grafico (radar.py). True se è cambiato qualcosa. Il file si salva con past_save()."""
        with self.lock:
            e = next((x for x in self.entries + self.past if x["id"] == eid), None)
            if e is None or e.get("radar") == res:
                return False
            e["radar"] = res
            return True

    def past_save(self):
        with self.lock:
            self._save()

    def days(self) -> list[str]:
        """Giorni con messaggi, dal più recente («2026-12-26»)."""
        with self.lock:
            return sorted({self.day(e) for e in self.entries}, reverse=True)

    @staticmethod
    def day(e) -> str:
        return dt.datetime.fromtimestamp(e.get("t", 0)).strftime("%Y-%m-%d")

    def of_day(self, day: str, orders_only: bool = False) -> list[dict]:
        with self.lock:
            if day == PAST:
                return [dict(e) for e in reversed(self.past) if not orders_only or e.get("kind") not in ("none", "ignore", "tp_hit")
                        or any(str(x).startswith("Avrebbe") for x in e.get("did") or [])]
            return [dict(e) for e in reversed(self.entries) if self.day(e) == day
                    and (not orders_only or e.get("kind") not in ("none", "ignore", "tp_hit"))]

    def judge(self, eid: int, ok: bool, note: str = "", teach: bool = True) -> dict | None:
        """«Giusto» o «Sbagliato». Con una nota, la correzione diventa (o aggiorna) la sua regola; ritorna la regola.
        teach=False: resta solo una nota per «Copia per Claude», Claude non la segue."""
        note = " ".join((note or "").split())[:MAX_TEXT]
        with self.lock:
            e = next((x for x in self.entries + self.past if x["id"] == eid), None)
            if e is None:
                return None
            e["ok"], e["note"] = bool(ok), "" if ok else note
            rule = next((r for r in self.rules if r.get("entry") == eid), None)
            if ok or not note or not teach:
                if rule:
                    self.rules.remove(rule)
                    rule = None
            elif rule:
                rule["text"] = note
            else:
                rule = {"text": note, "entry": eid, "about": " ".join(e["text"].split())[:200],
                        "got": str(e.get("read") or "")[:120], "t": time.time()}
                self.rules = (self.rules + [rule])[-MAX_RULES:]
            self._save()
            return rule

    # ---------------------------------------------------------------- regole
    def set_rule(self, i: int, text: str):
        text = " ".join((text or "").split())[:MAX_TEXT]
        with self.lock:
            if 0 <= i < len(self.rules) and self.rules[i]["text"] != text:
                if text:
                    self.rules[i]["text"] = text
                else:
                    del self.rules[i]
                self._save()

    def remove_rule(self, i: int):
        self.set_rule(i, "")

    def rules_text(self) -> str:
        """Le regole da aggiungere alle istruzioni di Claude ("" se non ce ne sono)."""
        with self.lock:
            if not self.rules:
                return ""
            return INTRO + "".join(f"\n{i}. {r['text']}" + (f" [from the message «{r['about']}», you had understood: "
                                                            f"{r['got']}]" if r.get("about") else "")
                                   for i, r in enumerate(self.rules, 1))

    # ---------------------------------------------------------------- «Copia per Claude»
    def export(self, day: str, results: dict | None = None) -> str:
        """La giornata in testo, da incollare nella chat dove si modifica il programma. Mai conto, nome o saldo."""
        out = ["MESSAGGI DI PRIMA riletti da Claude (prova: niente è stato eseguito, operazioni ricostruite)" if day == PAST else
               f"DIARIO DEL COPIATORE · {day}"]
        every = list(reversed(self.of_day(day)))
        items = [e for e in every if e.get("ok") is not None or e.get("kind") not in ("none", "ignore", "tp_hit")
                 or day == PAST and any(str(x).startswith("Avrebbe") for x in e.get("did") or [])]
        for e in items:
            out.append(f"\n[{dt.datetime.fromtimestamp(e['t']):{'%d/%m %H:%M' if day == PAST else '%H:%M'}}] {tag(e)[1]} «{e['text'][:400]}»\n  capito: {e.get('read')}"
                       + (f" ({e['why']})" if e.get("why") else ""))
            if e.get("trades"):
                out.append("  operazioni: " + " | ".join(e["trades"]))
            if e.get("did"):
                out.append("  fatto: " + " | ".join(e["did"]))
            res = (results or {}).get(str(e.get("key")))
            if res:
                out.append("  segnale finito: " + res)
            if e.get("radar"):
                out.append("  sul grafico: " + e["radar"]["text"])
            if e.get("ok") is not None:
                out.append("  VOTO: " + ("giusto" if e["ok"] else "SBAGLIATO" + (f" → {e['note']}" if e.get("note") else "")))
        if len(out) == 1:
            out.append("nessuna istruzione e nessun voto")
        rest = [e for e in every if e not in items and e.get("why")] if day == PAST else []
        if rest:                                              # per capire se manca un segnale: quelli che Claude ha letto e lasciato stare
            out.append("\nLETTI E LASCIATI STARE\n" + "\n".join(f"{dt.datetime.fromtimestamp(e['t']):%d/%m %H:%M} {' '.join(e['text'].split())[:90]}" for e in rest))
        with self.lock:
            if self.rules:
                out.append("\nREGOLE ATTIVE\n" + "\n".join(f"{i}. {r['text']}" for i, r in enumerate(self.rules, 1)))
        return "\n".join(out)
